"""Ban appeals, using buttons in the ban DM.

A banned person no longer shares a server with the bot, so they cannot message it and it cannot message them.
Pressing a button on a message they already have still works, and the bot can answer that press. So the DM has
one button to send an appeal and another to check on it.
"""
import asyncio

import discord
from discord.ext import commands

import config as c
import util
from util import embed, reply, who


class AppealForm(discord.ui.Modal, title="Appeal your ban"):
    why = discord.ui.TextInput(label="Why should we lift your ban?", style=discord.TextStyle.paragraph, min_length=10, max_length=1500,
                               placeholder="Tell us what happened, in your own words. You can only send one appeal.")

    def __init__(self, cog):
        super().__init__(timeout=1800)
        self.cog = cog

    async def on_submit(self, i):
        await self.cog.submit(i, self.why.value)

    async def on_error(self, i, error):
        await self.cog.bot.tree.on_error(i, error)


class MemberView(discord.ui.View):
    """Goes on the ban DM."""
    def __init__(self, cog):
        super().__init__(timeout=None)
        self.cog = cog

    async def on_error(self, i, error, item):
        await self.cog.bot.tree.on_error(i, error)

    @discord.ui.button(label="Appeal this ban", emoji="📝", style=discord.ButtonStyle.primary, custom_id="appeal:open")
    async def open(self, i, button):
        ban, appeal = self.cog.find(i.user.id)
        if ban is None or appeal is not None:
            return await reply(i, self.cog.status(ban, appeal))
        await i.response.send_modal(AppealForm(self.cog))

    @discord.ui.button(label="Check my appeal", emoji="🔎", style=discord.ButtonStyle.secondary, custom_id="appeal:status")
    async def check(self, i, button):
        await reply(i, self.cog.status(*self.cog.find(i.user.id)))


class Decide(discord.ui.Modal):
    answer = discord.ui.TextInput(label="Message to them (they will see this)", style=discord.TextStyle.paragraph, max_length=800)

    def __init__(self, cog, appeal, approve):
        super().__init__(title="Approve and unban" if approve else "Deny this appeal", timeout=1800)
        self.cog, self.appeal, self.approve = cog, appeal, approve

    async def on_submit(self, i):
        await self.cog.decide(i, self.appeal["id"], self.approve, self.answer.value)

    async def on_error(self, i, error):
        await self.cog.bot.tree.on_error(i, error)


class StaffView(discord.ui.View):
    """Goes on the appeal in the mod bot channel."""
    def __init__(self, cog):
        super().__init__(timeout=None)
        self.cog = cog

    async def on_error(self, i, error, item):
        await self.cog.bot.tree.on_error(i, error)

    async def start(self, i, approve):
        if not util.is_staff(i.user):
            return await reply(i, embed("Could not do that", "Only staff can decide appeals.", c.RED))
        appeal = self.cog.bot.store.appeal_on(i.message.id)
        if appeal is None or appeal["status"] != "waiting":
            return await reply(i, embed("Nothing to do", "This appeal was already decided.", c.GRAY))
        await i.response.send_modal(Decide(self.cog, appeal, approve))

    @discord.ui.button(label="Approve and unban", emoji="✅", style=discord.ButtonStyle.success, custom_id="appeal:approve")
    async def approve(self, i, button):
        await self.start(i, True)

    @discord.ui.button(label="Deny", emoji="✖️", style=discord.ButtonStyle.danger, custom_id="appeal:deny")
    async def deny(self, i, button):
        await self.start(i, False)


class Appeals(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.lock = asyncio.Lock()
        self.member_view, self.staff_view = MemberView(self), StaffView(self)
        bot.add_view(self.member_view)
        bot.add_view(self.staff_view)

    def find(self, user_id):
        ban = self.bot.store.last_ban(user_id)
        return ban, self.bot.store.appeal_for(ban["id"]) if ban else None

    def status(self, ban, appeal):
        """What the banned person sees. Never names the staff member."""
        if ban is None:
            return embed("No ban found", f"I do not have a ban on record for you. You can try joining again: {c.INVITE}", c.GRAY)
        if appeal is None:
            return embed("No appeal yet", "You have not sent an appeal. Press **Appeal this ban** to write one.", c.BLUE)
        if appeal["status"] == "approved":
            return embed("✅ Your appeal was approved", f"You are unbanned and can join again: {c.INVITE}", c.GREEN,
                         From_the_team=appeal["answer"])
        if appeal["status"] == "denied":
            return embed("Your appeal was denied", "This decision is final.", c.RED, From_the_team=appeal["answer"])
        return embed("⏳ Your appeal is waiting", "Our staff have it and will read it. Press **Check my appeal** later to see the answer.",
                     c.AMBER, Sent=f"<t:{appeal['at']}:R>")

    async def submit(self, i, why):
        await i.response.defer(ephemeral=True, thinking=True)
        guild = self.bot.home
        if guild is None:
            return await reply(i, embed("Try again in a minute", "I am still starting up.", c.AMBER))
        async with self.lock:
            ban, appeal = self.find(i.user.id)
            if ban is None or appeal is not None:
                return await reply(i, self.status(ban, appeal))
            try:
                await guild.fetch_ban(i.user)
            except discord.NotFound:
                return await reply(i, embed("You are not banned", f"You can join again: {c.INVITE}"))
            number = self.bot.store.add_appeal(i.user.id, ban["id"])
            staff = [r for r in map(guild.get_role, c.STAFF_ROLES) if r]
            by = "Automatic" if ban["auto"] else f"<@{ban['mod_id']}>"
            e = embed(f"📝 Ban appeal {number}", why, c.AMBER, From=who(i.user), Banned=f"<t:{ban['at']}:R> by {by}",
                      Ban_reason=ban["reason"], Record=f"{len(self.bot.store.cases_for(i.user.id))} cases, see /history")
            e.set_thumbnail(url=i.user.display_avatar.url)
            sent = await self.bot.alert(e, content=" ".join(r.mention for r in staff), view=self.staff_view,
                                        allowed_mentions=discord.AllowedMentions(roles=staff))
            if sent is None:
                self.bot.store.drop_appeal(number)
                return await reply(i, embed("Sorry, that did not go through", "Something went wrong on our end. Please try again later. "
                                            f"Here is what you wrote, so you do not lose it:\n\n{why}", c.RED))
            self.bot.store.update_appeal(number, message_id=sent.id)
        await reply(i, embed("🌲 Your appeal was sent", "Our staff have been notified. Please allow some time for them to read it.\n\n"
                             "I cannot message you while you are banned, so **press Check my appeal** later to see the answer."))
        await self.bot.audit(embed(f"Ban appeal {number} sent", why, c.AMBER, From=who(i.user)))

    async def decide(self, i, appeal_id, approve, answer):
        await i.response.defer(ephemeral=True, thinking=True)
        async with self.lock:
            appeal = self.bot.store.appeal_on(i.message.id)
            if appeal is None or appeal["id"] != appeal_id or appeal["status"] != "waiting":
                return await reply(i, embed("Nothing to do", "Someone else just decided this one.", c.GRAY))
            user = await self.bot.fetch_user(appeal["user_id"])
            if approve:
                try:
                    await i.guild.unban(user, reason=f"{i.user}: appeal {appeal_id} approved")
                except discord.NotFound:
                    pass        # someone already unbanned them
            self.bot.store.update_appeal(appeal_id, status="approved" if approve else "denied", answer=answer)
        word, color = ("approved", c.GREEN) if approve else ("denied", c.RED)
        if approve:
            await self.bot.get_cog("Moderation").record("unban", user, i.user, f"Appeal {appeal_id} approved: {answer}")
        try:
            await user.send(embed=self.status(*self.find_decided(appeal_id)))
        except discord.HTTPException:
            pass                # expected while they are banned; the button in their DM shows the answer
        e = i.message.embeds[0]
        e.title, e.color = f"Ban appeal {appeal_id} {word}", color
        e.add_field(name="Decided by", value=i.user.mention)
        e.add_field(name="Told them", value=util.cut(answer, 1000), inline=False)
        try:
            await i.message.edit(content=None, embed=e, view=None)
        except discord.HTTPException:
            pass
        if not approve:
            await self.bot.audit(embed(f"Ban appeal {appeal_id} denied", answer, c.RED, Member=who(user), By=who(i.user)))
        await reply(i, embed("Done", f"Appeal {word}. They will see your message, but not your name.", color))

    def find_decided(self, appeal_id):
        appeal = self.bot.store.run("SELECT * FROM appeals WHERE id = ?", appeal_id).fetchone()
        return self.bot.store.case(appeal["ban_case"]), appeal


async def setup(bot):
    await bot.add_cog(Appeals(bot))
