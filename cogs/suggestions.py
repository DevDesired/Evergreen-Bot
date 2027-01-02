"""Turns messages in #website-suggestions into cards that people vote on and admins accept or reject."""
import asyncio

import discord
from discord.ext import commands

import config as c
import util
from cogs.tickets import Tickets
from util import embed, reply, who

PICTURES = (".png", ".jpg", ".jpeg", ".gif", ".webp")


class RejectForm(discord.ui.Modal, title="Reject this suggestion"):
    reason = discord.ui.TextInput(label="Why? (optional, they will see this)", style=discord.TextStyle.paragraph, required=False,
                                  max_length=800)

    def __init__(self, cog):
        super().__init__(timeout=1800)
        self.cog = cog

    async def on_submit(self, i):
        await self.cog.decide(i, "rejected", self.reason.value.strip())

    async def on_error(self, i, error):
        await self.cog.bot.tree.on_error(i, error)


class Decide(discord.ui.View):
    def __init__(self, cog, up=0, down=0):
        super().__init__(timeout=None)
        self.cog = cog
        self.vote_up.label, self.vote_down.label = str(up), str(down)

    async def on_error(self, i, error, item):
        await self.cog.bot.tree.on_error(i, error)

    async def allowed(self, i):
        problem = None
        row = self.cog.bot.store.suggestion_on(i.message.id)
        if not util.is_admin(i.user):
            problem = "Only admins can accept or reject suggestions."
        elif row is None or row["status"] != "waiting":
            problem = "This suggestion was already decided."
        if problem:
            await reply(i, embed("Could not do that", problem, c.RED))
        return problem is None

    @discord.ui.button(emoji="👍", style=discord.ButtonStyle.secondary, custom_id="suggestion:up", row=0)
    async def vote_up(self, i, button):
        await self.cog.vote(i, True)

    @discord.ui.button(emoji="👎", style=discord.ButtonStyle.secondary, custom_id="suggestion:down", row=0)
    async def vote_down(self, i, button):
        await self.cog.vote(i, False)

    @discord.ui.button(label="Accept", emoji="✅", style=discord.ButtonStyle.success, custom_id="suggestion:accept", row=1)
    async def accept(self, i, button):
        if await self.allowed(i):
            await self.cog.decide(i, "accepted")

    @discord.ui.button(label="Reject", emoji="✖️", style=discord.ButtonStyle.danger, custom_id="suggestion:reject", row=1)
    async def reject(self, i, button):
        if await self.allowed(i):
            await i.response.send_modal(RejectForm(self.cog))


class Suggestions(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.lock = asyncio.Lock()
        self.view = Decide(self)
        bot.add_view(self.view)

    async def vote(self, i, up):
        row = self.bot.store.suggestion_on(i.message.id)
        if row is None or row["status"] != "waiting":
            return await reply(i, embed("Voting is over", "This suggestion was already decided.", c.GRAY))
        self.bot.store.vote(row["id"], i.user.id, up)
        await i.response.edit_message(view=Decide(self, *self.bot.store.tally(row["id"])))

    @commands.Cog.listener()
    async def on_message(self, m):
        if (m.channel.id != c.SUGGESTION_CHANNEL or m.author.bot or m.webhook_id
                or m.type not in (discord.MessageType.default, discord.MessageType.reply)
                or not (m.content.strip() or m.attachments)):
            return
        number = self.bot.store.add_suggestion(m.author.id, m.content)
        files, skipped = await Tickets.attachments([m], 9_000_000)
        e = embed(f"💡 Suggestion {number}", m.content, c.BLUE, Status="⏳ Waiting for review", Suggested_by=m.author.mention,
                  Files_too_big_to_keep=", ".join(skipped))
        e.set_footer(text="Like this idea? Vote on it instead of posting it again.", icon_url=c.LOGO)
        e.set_author(name=m.author.display_name, icon_url=m.author.display_avatar.url)
        picture = next((f for f in files if f.filename.lower().endswith(PICTURES)), None)
        if picture:
            e.set_image(url=f"attachment://{picture.filename}")
        try:
            card = await m.channel.send(embed=e, files=files, view=Decide(self))
        except discord.HTTPException as err:
            # Leave their message alone if the card could not be posted
            self.bot.store.drop_suggestion(number)
            await self.bot.alert(embed("I could not post a suggestion", str(err), c.RED, From=who(m.author), Message=m.jump_url))
            return
        self.bot.store.update_suggestion(number, message_id=card.id)
        self.bot.hidden.add(m.id)
        try:
            await m.delete()
        except discord.HTTPException:
            self.bot.hidden.discard(m.id)
        await self.bot.audit(embed(f"Suggestion {number} posted", m.content, c.BLUE, By=who(m.author), Card=f"[Jump to it]({card.jump_url})"))

    async def decide(self, i, status, reason=""):
        await i.response.defer(ephemeral=True, thinking=True)
        async with self.lock:
            row = self.bot.store.suggestion_on(i.message.id)
            if row is None or row["status"] != "waiting":
                return await reply(i, embed("Nothing to do", "Someone else just decided this one.", c.GRAY))
            self.bot.store.update_suggestion(row["id"], status=status, reason=reason)
        good = status == "accepted"
        color = c.GREEN if good else c.RED
        card = i.message.embeds[0]
        card.color = color
        for a in i.message.attachments:
            if card.image and card.image.url and a.filename in card.image.url:
                card.set_image(url=f"attachment://{a.filename}")     # otherwise Discord shows the picture twice
        for n, field in enumerate(card.fields):
            if field.name == "Status":
                card.set_field_at(n, name="Status", value="✅ Accepted" if good else "❌ Rejected", inline=True)
        up, down = self.bot.store.tally(row["id"])
        card.add_field(name="Final votes", value=f"👍 {up}   👎 {down}")
        card.set_footer(text="Evergreen Mesh", icon_url=c.LOGO)
        try:
            await i.message.edit(embed=card, view=None)
        except discord.HTTPException:
            pass

        if good:
            e = embed("✅ Your suggestion was accepted!", "Thanks for helping make Evergreen Mesh better. Keep an eye out for it.", color)
        else:
            e = embed("Your suggestion was not accepted", "Thanks for taking the time to send it. We are not going with this one, but "
                      "please keep the ideas coming.", color, Reason=reason)
        e.add_field(name="You suggested", value=util.cut(row["text"], 1000) or "(a picture or file)", inline=False)
        e.set_thumbnail(url=c.LOGO)
        try:
            user = self.bot.get_user(row["user_id"]) or await self.bot.fetch_user(row["user_id"])
            await user.send(embed=e)
            told = "They were sent a DM."
        except discord.HTTPException:
            told = "I could not DM them, because their DMs are closed or they left."
        await self.bot.audit(embed(f"Suggestion {row['id']} {status}", row["text"], color, Suggested_by=f"<@{row['user_id']}>",
                                   By=who(i.user), Votes=f"👍 {up}   👎 {down}", Reason=reason, DM=told, Card=f"[Jump to it]({i.message.jump_url})"))
        await reply(i, embed("Done", f"Suggestion {status}. {told}", color))


async def setup(bot):
    await bot.add_cog(Suggestions(bot))
