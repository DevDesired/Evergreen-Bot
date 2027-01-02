"""What the bot acts on by itself: spam, mass pings, slurs, scam links and invites to other servers.

It deletes the message and gives a warning, never more than that. Anything that needs judgment goes to cogs/reports.py.
"""
import asyncio
import logging
import re
import time
from collections import defaultdict, deque

import aiohttp
import discord
from discord.ext import commands, tasks

import config as c
import rules
import util
from util import embed

log = logging.getLogger("evergreen.automod")
SLUR_RULE = "Evergreen Mesh: slurs"
SPAM = "Article III, Section 4 (Spam and Disruption)"


class AutoMod(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.recent = defaultdict(lambda: deque(maxlen=25))   # user id -> (time, text, message)
        self.warned = {}                                      # user id -> time of last automatic warning
        self.scams = set()                                    # known scam sites
        self.invites = {}                                     # invite code -> server id, or None if it does not work

    def cog_unload(self):
        self.scam_list.cancel()

    @commands.Cog.listener()
    async def on_home_ready(self, guild):
        if not self.scam_list.is_running():
            self.scam_list.start()
        await self.slur_filter(guild)

    @tasks.loop(hours=24)
    async def scam_list(self):
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as web:
                async with web.get(c.SCAM_LIST) as res:
                    res.raise_for_status()
                    found = {str(x).lower() for x in await res.json(content_type=None) if "." in str(x)}
            if len(found) > 1000:
                self.scams = found
        except (aiohttp.ClientError, asyncio.TimeoutError, TypeError, ValueError) as err:
            log.warning("Could not get the scam site list, keeping the old one: %s", err)

    async def slur_filter(self, guild):
        """Turn on Discord's own slur filter. Discord keeps the word list up to date and blocks messages before anyone sees them."""
        try:
            for rule in await guild.fetch_automod_rules():
                if rule.trigger.type == discord.AutoModRuleTriggerType.keyword_preset:
                    if not rule.enabled:
                        log.warning("CHECK: The AutoMod rule '%s' is turned off in Server Settings", rule.name)
                    elif not rule.trigger.presets.slurs:
                        log.warning("CHECK: The AutoMod rule '%s' does not have slurs turned on in Server Settings", rule.name)
                    return
            await guild.create_automod_rule(
                name=SLUR_RULE, event_type=discord.AutoModRuleEventType.message_send,
                trigger=discord.AutoModTrigger(type=discord.AutoModRuleTriggerType.keyword_preset, presets=discord.AutoModPresets(slurs=True)),
                actions=[discord.AutoModRuleAction(custom_message="That word is not allowed here. See our by-laws, Article III, Section 1.")],
                enabled=True, reason="By-laws: no hate speech")
            log.info("Turned on Discord's slur filter")
        except discord.Forbidden:
            log.warning("CHECK: I need the Manage Server permission to turn on the slur filter")
        except discord.HTTPException as err:
            log.warning("CHECK: I could not turn on the slur filter: %s", err)

    @commands.Cog.listener()
    async def on_automod_action(self, action):
        """Discord blocked a slur. Give the warning that goes with it."""
        if (action.guild_id != getattr(self.bot.home, "id", None) or action.action.type != discord.AutoModRuleActionType.block_message
                or action.rule_trigger_type != discord.AutoModRuleTriggerType.keyword_preset):
            return
        member, channel = action.member, action.channel
        if member is None or channel is None or util.is_staff(member):
            return
        await self.punish(member, channel, "Using a slur. See the by-laws, Article III, Section 1 (Respect).", action.content, blocked=True)

    async def bad_link(self, message):
        """Returns (reason, is it a scam) if the message has a link that is never allowed, or None."""
        site = rules.scam_link(message.content, self.scams)
        if site:
            return f"Posting a known scam link. See the by-laws, Article IV, Section 4 (Immediate Enforcement).", True
        if c.PROMO_CHANNEL_NAME in str(message.channel):
            return None
        for code in dict.fromkeys(rules.INVITE.findall(message.content)):
            server = await self.invite_server(code)
            if server and server != self.bot.home.id and server not in c.ALLOWED_SERVERS:
                return "Inviting people to another server without asking staff first. See the by-laws, Article III, Section 5 (Self-Promotion).", False
        return None

    async def invite_server(self, code):
        if code not in self.invites:
            try:
                invite = await self.bot.fetch_invite(code, with_counts=False)
                self.invites[code] = invite.guild.id if invite.guild else None
            except discord.NotFound:
                self.invites[code] = None       # a dead invite does no harm
            except discord.HTTPException:
                return None
            if len(self.invites) > 500:
                self.invites.pop(next(iter(self.invites)))
        return self.invites[code]

    async def punish(self, author, channel, reason, text, blocked=False):
        """Warn someone automatically, once per burst."""
        now, last = time.monotonic(), self.warned.get(author.id)
        self.warned[author.id] = now
        if last is not None and now - last < c.AUTO_WARN_COOLDOWN:
            return      # still the same burst: delete it, but do not stack warnings
        mod = self.bot.get_cog("Moderation")
        told = await mod.tell(author, "warn", reason)
        sample = util.cut(discord.utils.escape_markdown(text or ""), 600) or "(no text)"
        await mod.record("warn", author, self.bot.user, reason, auto=True, told=told, extra={"Channel": channel.mention, "Message": sample})
        if not blocked:
            short = reason.split(" See the by-laws")[0].rstrip(".")
            try:
                await channel.send(
                    content=author.mention, embed=embed("Automatic warning", f"{author.mention}, {short[0].lower()}{short[1:]} is not allowed here.",
                                                        c.AMBER), delete_after=15, allowed_mentions=discord.AllowedMentions(users=[author]))
            except discord.HTTPException:
                pass
        count = self.bot.store.recent_auto_warnings(author.id, 3600)
        if count >= c.ALERT_AFTER:
            await self.bot.alert(embed("Someone keeps breaking the rules", f"{author.mention} has had {count} automatic warnings in the "
                                       "last hour. You may want to use `/timeout`.", c.RED, Member=util.who(author)), ping=True)

    async def links(self, message):
        """Remove links that are never allowed. Returns True if it did."""
        hit = await self.bad_link(message)
        if not hit:
            return False
        reason, scam = hit
        self.bot.hidden.add(message.id)
        try:
            await message.delete()
        except discord.HTTPException:
            self.bot.hidden.discard(message.id)
        await self.punish(message.author, message.channel, reason, message.content)
        if scam:
            await self.bot.alert(embed("🚨 Scam link removed", f"{message.author.mention} posted a known scam link in {message.channel.mention}. "
                                       "Their account may be hacked. Use `/timeout` to stop it posting while you check.", c.RED,
                                       Member=util.who(message.author), Message=f"`{util.cut(message.content, 500).replace('`', '')}`"), ping=True)
        return True

    def watched(self, message):
        author = message.author
        return (isinstance(author, discord.Member) and not author.bot and not message.webhook_id and message.guild == self.bot.home
                and message.channel.id != c.HONEYPOT_CHANNEL)

    @commands.Cog.listener()
    async def on_message_edit(self, before, after):
        """Editing a message must not be a way around the rules."""
        if before.content == after.content or not self.watched(after) or after.id in self.bot.hidden:
            return
        if not util.is_staff(after.author) and await self.links(after):
            return
        reports = self.bot.get_cog("Reports")
        if reports:
            await reports.inspect(after)

    def check(self, message, now):
        """Returns (reason, messages to delete) or None."""
        seen = self.recent[message.author.id]
        text = re.sub(r"\s+", " ", message.content.strip().lower())
        seen.append((now, text, message))

        pings = {u.id for u in message.mentions if not u.bot} | {r.id for r in message.role_mentions}
        pings.discard(message.author.id)
        if message.reference and message.reference.resolved:
            # Replying to someone pings them by itself, so it does not count
            pings.discard(getattr(getattr(message.reference.resolved, "author", None), "id", None))
        if re.search(r"@(everyone|here)\b", re.sub(r"`[^`]*`", "", message.content)):
            return "Trying to ping everyone", [message]
        if len(pings) >= c.MASS_PING_COUNT:
            return f"Mass ping ({len(pings)} people or roles in one message)", [message]

        same = [m for t, x, m in seen if x and x == text and now - t <= c.REPEAT_SECONDS]
        if len(same) >= c.REPEAT_MESSAGES:
            return "Spam (sending the same message over and over)", same
        fast = [m for t, _, m in seen if now - t <= c.SPAM_SECONDS]
        if len(fast) >= c.SPAM_MESSAGES:
            return f"Spam ({len(fast)} messages in {c.SPAM_SECONDS} seconds)", fast
        return None

    @commands.Cog.listener()
    async def on_message(self, message):
        author = message.author
        if not self.watched(message):
            return
        reports = self.bot.get_cog("Reports")
        if util.is_staff(author):
            return await reports.inspect(message)       # staff can be part of an argument too
        now = time.monotonic()
        hit = self.check(message, now)
        if not hit:
            if not await self.links(message) and message.channel.id != c.SUGGESTION_CHANNEL:
                await reports.inspect(message)
            return
        reason, messages = hit
        kept = {m.id for m in messages}
        self.recent[author.id] = deque((x for x in self.recent[author.id] if x[2].id not in kept), maxlen=25)

        self.bot.hidden.update(kept)
        for m in messages:
            try:
                await m.delete()
            except discord.HTTPException:
                self.bot.hidden.discard(m.id)

        last = self.warned.get(author.id)
        self.warned[author.id] = now
        if last is not None and now - last < c.AUTO_WARN_COOLDOWN:
            return      # still the same burst: delete it, but do not stack warnings

        mod = self.bot.get_cog("Moderation")
        told = await mod.tell(author, "warn", reason)
        sample = util.cut(discord.utils.escape_markdown(messages[-1].content), 600) or "(no text)"
        await mod.record("warn", author, self.bot.user, reason, auto=True, told=told,
                         extra={"Channel": message.channel.mention, "Message": sample})
        try:
            await message.channel.send(
                content=author.mention, embed=embed("Automatic warning", f"{author.mention}, {reason[0].lower()}{reason[1:]}. "
                "Please slow down.", c.AMBER), delete_after=15,
                allowed_mentions=discord.AllowedMentions(users=[author]))
        except discord.HTTPException:
            pass

        count = self.bot.store.recent_auto_warnings(author.id, 3600)
        if count >= c.ALERT_AFTER:
            await self.bot.alert(embed("Someone keeps spamming", f"{author.mention} has had {count} automatic warnings in the "
                                       "last hour. You may want to use `/timeout`.", c.RED, Member=util.who(author)), ping=True)

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        self.recent.pop(member.id, None)
        self.warned.pop(member.id, None)


async def setup(bot):
    await bot.add_cog(AutoMod(bot))
