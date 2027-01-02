"""Asks mods to look at things that need a person to judge: possible rule breaking, and arguments heating up.

Nothing here punishes anyone by itself. The buttons on each report do what the matching command does.
"""
import time
from collections import defaultdict, deque

import discord
from discord.ext import commands

import config as c
import rules
import util
from util import cut, embed, reply, who

ARGUMENT = "argument"


class ActForm(discord.ui.Modal):
    def __init__(self, cog, kind, card, row):
        super().__init__(title="Warn this member" if kind == "warn" else "Time out this member", timeout=1800)
        self.cog, self.kind, self.card, self.row = cog, kind, card, row
        rule = rules.BY_KEY[row["rule"]]
        self.length = None
        if kind == "timeout":
            self.length = discord.ui.TextInput(label="How long? Like 10m, 2h or 1d", default="10m", max_length=20)
            self.add_item(self.length)
        self.reason = discord.ui.TextInput(label="Reason (they will see this)", style=discord.TextStyle.paragraph, max_length=400,
                                           default=f"{rule.name.removeprefix('Possible ').capitalize()}. See the by-laws, {rule.section}.")
        self.add_item(self.reason)

    async def on_submit(self, i):
        await self.cog.act(i, self.kind, self.card, self.row, self.reason.value.strip(), self.length.value if self.length else "")

    async def on_error(self, i, error):
        await self.cog.bot.tree.on_error(i, error)


class Base(discord.ui.View):
    def __init__(self, cog):
        super().__init__(timeout=None)
        self.cog = cog

    async def on_error(self, i, error, item):
        await self.cog.bot.tree.on_error(i, error)

    async def row(self, i):
        if not util.is_staff(i.user):
            await reply(i, embed("Could not do that", "Only staff can use these buttons.", c.RED))
            return None
        row = self.cog.bot.store.report_on(i.message.id)
        if row is None or row["status"] != "open":
            await reply(i, embed("Nothing to do", "Someone already took care of this one.", c.GRAY))
            return None
        return row


class ReportButtons(Base):
    @discord.ui.button(label="Warn", emoji="⚠️", style=discord.ButtonStyle.primary, custom_id="report:warn")
    async def warn(self, i, button):
        row = await self.row(i)
        if row:
            await i.response.send_modal(ActForm(self.cog, "warn", i.message, row))

    @discord.ui.button(label="Timeout", emoji="⏳", style=discord.ButtonStyle.primary, custom_id="report:timeout")
    async def timeout_(self, i, button):
        row = await self.row(i)
        if row:
            await i.response.send_modal(ActForm(self.cog, "timeout", i.message, row))

    @discord.ui.button(label="Delete message", emoji="🗑️", style=discord.ButtonStyle.danger, custom_id="report:delete")
    async def delete(self, i, button):
        row = await self.row(i)
        if row:
            await self.cog.delete(i, row)

    @discord.ui.button(label="Dismiss", style=discord.ButtonStyle.secondary, custom_id="report:dismiss")
    async def dismiss(self, i, button):
        if await self.row(i):
            await self.cog.close(i.message, "Dismissed", i.user, c.GRAY)
            await reply(i, embed("Dismissed", "Nobody was told."))


class ArgumentButtons(Base):
    def __init__(self, cog, slowed=False):
        super().__init__(cog)
        if slowed:
            self.remove_item(self.slow)

    @discord.ui.button(label="Turn on slow mode", emoji="🐢", style=discord.ButtonStyle.danger, custom_id="argument:slow")
    async def slow(self, i, button):
        row = await self.row(i)
        if row:
            await self.cog.slow_down(i, row)

    @discord.ui.button(label="Resolved", emoji="✅", style=discord.ButtonStyle.success, custom_id="argument:resolved")
    async def resolved(self, i, button):
        row = await self.row(i)
        if row:
            await self.cog.settle(i, row, "Resolved", c.GREEN)

    @discord.ui.button(label="False alarm", style=discord.ButtonStyle.secondary, custom_id="argument:dismiss")
    async def dismiss(self, i, button):
        row = await self.row(i)
        if row:
            await self.cog.settle(i, row, "False alarm", c.GRAY)


class Reports(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.told = {}                                          # (user id, rule) -> when mods were last told
        self.heat = defaultdict(lambda: deque(maxlen=40))       # channel id -> (time, points, message)
        self.arguing = {}                                       # channel id -> (when it was last heated, points since, alerts sent)
        bot.add_view(ReportButtons(self))
        bot.add_view(ArgumentButtons(self))

    # ---- finding things

    def private(self, channel):
        return getattr(channel, "category_id", None) in (c.TICKET_CATEGORY, c.DM_CATEGORY) or channel.id in (
            c.HONEYPOT_CHANNEL, c.MOD_LOG_CHANNEL, c.MOD_BOT_CHANNEL, c.TRANSCRIPT_CHANNEL)

    async def inspect(self, m):
        """Called by automod for every message it did not remove."""
        if self.private(m.channel) or not m.content:
            return
        now = time.monotonic()
        heated = await self.argument(m, now)
        if util.is_staff(m.author):
            return
        found = rules.look(m.content)
        if not found:
            return
        rule, words = found
        if rule.key == "ads" and c.PROMO_CHANNEL_NAME in str(m.channel):
            return
        if rule.key == "respect" and heated:
            return      # the argument report already covers it
        last = self.told.get((m.author.id, rule.key))
        if last is not None and now - last < c.REPORT_COOLDOWN * 60:
            return
        self.told[(m.author.id, rule.key)] = now
        past = len(self.bot.store.cases_for(m.author.id))
        e = embed(f"{'🚨' if rule.urgent else '👀'} {rule.name}", cut(m.content, 1500), c.RED if rule.urgent else c.AMBER, From=who(m.author),
                  Where=f"{m.channel.mention}\n[Jump to it]({m.jump_url})", Caught_by=f"`{cut(words, 60)}`".replace("``", "`"),
                  By_laws=rule.section, On_record=f"{past} past cases, see /history" if past else "Nothing")
        e.set_thumbnail(url=m.author.display_avatar.url)
        e.set_footer(text="The bot only matches words, so please read it first. Nothing has been done yet.", icon_url=c.LOGO)
        card = await self.bot.alert(e, ping=True, view=ReportButtons(self))
        if card:
            self.bot.store.add_report(card.id, rule.key, m.author.id, m.channel.id, m.id)

    async def argument(self, m, now):
        """Keep score of how heated a channel is, and tell mods. Returns True while an argument is going on there."""
        channel = m.channel.id
        aimed = bool(m.reference) or any(u.id != m.author.id for u in m.mentions)
        points = rules.heat(m.content, aimed)
        recent = self.heat[channel]
        recent.append((now, points, m))
        while recent and now - recent[0][0] > c.ARGUMENT_MINUTES * 60:
            recent.popleft()
        last, since, alerts = self.arguing.get(channel, (None, 0, 0))
        active = last is not None and now - last < c.ARGUMENT_QUIET * 60
        if not points:
            return active
        by_person = defaultdict(int)
        for _, n, old in recent:
            by_person[old.author.id] += n
        angry = [p for p, n in by_person.items() if n >= 2]
        if not active:
            if len(angry) < 2 or sum(by_person[p] for p in angry) < c.ARGUMENT_POINTS:
                return False
            self.arguing[channel] = (now, 0, 1)
            await self.argument_alert(m, angry, "🔥 An argument may be starting")
            return True
        since += points
        if alerts == 1 and since >= c.ARGUMENT_POINTS * 2 and len(angry) >= 2:
            self.arguing[channel] = (now, 0, 2)
            await self.argument_alert(m, angry, "🔥🔥 This argument is still going")
        else:
            self.arguing[channel] = (now, since, alerts)
        return True

    async def argument_alert(self, m, angry, title):
        lines = []
        for _, _, old in list(self.heat[m.channel.id])[-8:]:
            text = discord.utils.escape_markdown(cut(" ".join(old.content.split()), 160))
            lines.append(f"**{discord.utils.escape_markdown(old.author.display_name)}:** {text}")
        e = embed(title, "\n".join(lines), c.RED, Where=f"{m.channel.mention}\n[Jump to it]({m.jump_url})",
                  Between=" ".join(f"<@{p}>" for p in angry[:10]), By_laws="Article III, Section 1 (Respect)")
        e.set_footer(text="The bot goes by wording and pace, so it may just be friendly banter.", icon_url=c.LOGO)
        card = await self.bot.alert(e, ping=True, view=ArgumentButtons(self))
        if card:
            self.bot.store.add_report(card.id, ARGUMENT, angry[0], m.channel.id, m.id)

    # ---- what the buttons do

    async def close(self, card, outcome, staff, color):
        self.bot.store.close_report(card.id, outcome)
        e = card.embeds[0]
        e.color = color
        e.add_field(name="Outcome", value=f"{outcome} by {staff.mention}", inline=False)
        try:
            await card.edit(embed=e, view=None)
        except discord.HTTPException:
            pass

    async def slow_down(self, i, row):
        """Slow the channel while staff review. The report stays open until someone marks it resolved."""
        await i.response.defer(ephemeral=True, thinking=True)
        channel = self.bot.get_channel(row["channel_id"])
        if channel is None or not hasattr(channel, "slowmode_delay"):
            return await reply(i, embed("Could not do that", "That channel does not support slow mode.", c.RED))
        key = f"argument_slow:{i.message.id}"
        if self.bot.store.get(key) is not None:
            return await reply(i, embed("Nothing to do", "Slow mode is already on for this one.", c.GRAY))
        before = channel.slowmode_delay or 0
        seconds = max(before, c.ARGUMENT_SLOW_SECONDS)
        try:
            await channel.edit(slowmode_delay=seconds, reason=f"{i.user}: argument in the channel")
        except discord.HTTPException:
            return await reply(i, embed("Could not do that", "I need Manage Channels there to turn on slow mode.", c.RED))
        self.bot.store.set(key, [before, seconds])
        wait = util.say_duration(seconds)
        try:
            await channel.send(embed=embed("🐢 Slow mode is on", f"Let's all take a breather and keep it friendly. You can send one message every {wait} "
                                           "for now while staff take a look.", c.AMBER))
        except discord.HTTPException:
            pass
        e = i.message.embeds[0]
        e.color = c.BLUE
        e.add_field(name="Being reviewed", value=f"{i.user.mention} turned on slow mode ({wait}). Press **Resolved** when it has calmed down, "
                    "and the channel goes back to normal.", inline=False)
        await i.message.edit(embed=e, view=ArgumentButtons(self, slowed=True))
        await self.bot.audit(embed("Slow mode turned on for an argument", color=c.BLUE, Channel=channel.mention, By=who(i.user), Wait=wait))
        await reply(i, embed("Slow mode is on", f"{channel.mention} is slowed to one message every {wait}.\n\nIf someone needs it, use `/warn` or "
                             "`/timeout`. Press **Resolved** on the report when you are done."))

    async def settle(self, i, row, outcome, color):
        """Close an argument report, and undo the slow mode it turned on."""
        await i.response.defer(ephemeral=True, thinking=True)
        key, note = f"argument_slow:{i.message.id}", ""
        saved = self.bot.store.get(key)
        if saved:
            channel = self.bot.get_channel(row["channel_id"])
            # If staff changed it by hand since, leave it how they set it
            if channel is not None and channel.slowmode_delay == saved[1]:
                try:
                    await channel.edit(slowmode_delay=saved[0], reason=f"{i.user}: argument {outcome.lower()}")
                    state = f"You can send one message every {util.say_duration(saved[0])}." if saved[0] else "You can chat normally again."
                    await channel.send(embed=embed("Slow mode is off" if not saved[0] else "Slow mode is back to normal", f"{state} Thanks for your patience."))
                    note = f" {channel.mention} is back to normal."
                except discord.HTTPException:
                    note = " I could not change slow mode back, so use `/slowdown` with the wait set to off."
            self.bot.store.set(key, None)
        await self.close(i.message, outcome, i.user, color)
        self.heat.pop(row["channel_id"], None)
        self.arguing.pop(row["channel_id"], None)       # a new argument can set off a new report
        await self.bot.audit(embed(f"Argument report: {outcome.lower()}", color=c.BLUE, Channel=f"<#{row['channel_id']}>", By=who(i.user)))
        await reply(i, embed(outcome, f"Report closed.{note}"))

    async def act(self, i, kind, card, row, reason, length):
        now = self.bot.store.report_on(card.id)
        if now is None or now["status"] != "open":
            return await reply(i, embed("Nothing to do", "Someone already took care of this one.", c.GRAY))
        member = self.bot.home.get_member(row["user_id"])
        if member is None:
            return await reply(i, embed("Could not do that", "They are not in the server any more.", c.RED))
        before = len(self.bot.store.cases_for(member.id))
        mod = self.bot.get_cog("Moderation")
        if kind == "warn":
            await mod.warn.callback(mod, i, member, reason)
        else:
            await mod.timeout.callback(mod, i, member, length, reason)
        if len(self.bot.store.cases_for(member.id)) > before:       # it went through
            await self.close(card, "Warned" if kind == "warn" else f"Timed out for {length}", i.user, c.GREEN)

    async def delete(self, i, row):
        await i.response.defer(ephemeral=True, thinking=True)
        channel = self.bot.get_channel(row["channel_id"])
        self.bot.hidden.add(row["target_id"])
        try:
            await channel.get_partial_message(row["target_id"]).delete()
        except discord.NotFound:
            return await reply(i, embed("Already gone", "That message was deleted before you got to it.", c.GRAY))
        except (discord.HTTPException, AttributeError):
            self.bot.hidden.discard(row["target_id"])
            return await reply(i, embed("Could not do that", "I could not delete that message.", c.RED))
        saved = self.bot.store.message(row["target_id"])
        await self.bot.audit(embed("Message deleted from a report", cut(saved["content"] if saved else "", 1500), c.AMBER,
                                   From=f"<@{row['user_id']}>", Channel=f"<#{row['channel_id']}>", By=who(i.user)))
        await reply(i, embed("Deleted", "The message is gone. You can still warn or time them out from the report."))


async def setup(bot):
    await bot.add_cog(Reports(bot))
