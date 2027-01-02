"""Automatic warnings for spam and mass pings."""
import re
import time
from collections import defaultdict, deque

import discord
from discord.ext import commands

import config as c
import util
from util import embed


class AutoMod(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.recent = defaultdict(lambda: deque(maxlen=25))   # user id -> (time, text, message)
        self.warned = {}                                      # user id -> time of last automatic warning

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
        if (not isinstance(author, discord.Member) or author.bot or message.webhook_id
                or message.guild != self.bot.home or message.channel.id == c.HONEYPOT_CHANNEL or util.is_staff(author)):
            return
        now = time.monotonic()
        hit = self.check(message, now)
        if not hit:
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
                                       "last hour. You may want to use `/timeout`.", c.RED, Member=util.who(author)))

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        self.recent.pop(member.id, None)
        self.warned.pop(member.id, None)


async def setup(bot):
    await bot.add_cog(AutoMod(bot))
