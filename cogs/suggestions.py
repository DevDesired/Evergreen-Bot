"""Turns messages in #website-suggestions into cards that people vote on and admins accept or reject."""
import asyncio

import discord
from discord.ext import commands

import config as c
import similar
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


class Different(discord.ui.View):
    """Sent with the "already suggested" notice, in case the bot guessed wrong."""
    def __init__(self, cog, author, channel, text, files, skipped):
        super().__init__(timeout=3600)
        self.cog, self.author, self.held, self.notice = cog, author, (author, channel, text, files, skipped), None

    async def on_error(self, i, error, item):
        await self.cog.bot.tree.on_error(i, error)

    async def on_timeout(self):
        self.held = None
        try:
            await self.notice.edit(view=None)
        except (discord.HTTPException, AttributeError):
            pass

    @discord.ui.button(label="Mine is different, post it", emoji="💡", style=discord.ButtonStyle.secondary)
    async def post_it(self, i, button):
        if i.user.id != self.author.id:
            return await reply(i, embed("Could not do that", "Only the person who sent this suggestion can post it.", c.RED))
        if self.held is None:
            return await reply(i, embed("Already posted", "Your suggestion is already up.", c.GRAY))
        held, self.held = self.held, None
        self.stop()
        await i.response.defer()
        card = await self.cog.publish(*held)
        if card:
            e = embed("💡 Your suggestion was posted", f"[Go to your suggestion]({card.jump_url})", c.GREEN)
        else:
            e = embed("That did not work", "I could not post it. Staff have been told.", c.RED)
        await i.edit_original_response(content=None, embed=e, view=None)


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
        automod = self.bot.get_cog("AutoMod")
        if automod and not util.is_staff(m.author) and await automod.bad_link(m):
            return      # automod removes it
        files, skipped = await Tickets.attachments([m], 9_000_000)
        match = await self.find_match(m.channel, m.content)
        if match and await self.tell_repeat(m, *match, files, skipped):
            done = True
        else:
            done = await self.publish(m.author, m.channel, m.content, files, skipped)
        if not done:
            return      # leave their message alone if nothing could be posted
        self.bot.hidden.add(m.id)
        try:
            await m.delete()
        except discord.HTTPException:
            self.bot.hidden.discard(m.id)

    async def find_match(self, channel, text):
        """The closest suggestion that is still up, with its card, or None."""
        for row in similar.closest(text, self.bot.store.live_suggestions())[:3]:
            try:
                return row, await channel.fetch_message(row["message_id"])
            except discord.HTTPException:
                continue        # someone deleted that card
        return None

    async def tell_repeat(self, m, row, card, files, skipped):
        """Point them to the suggestion that is already there. Returns False if they could not be told."""
        link = f"[Suggestion {row['id']}]({card.jump_url})"
        if row["status"] == "accepted":
            text = f"Good news: {link} looks like the same idea, and it was already accepted."
        else:
            text = f"{link} looks like the same idea. Please vote 👍 on that one instead, so all the votes are in one place."
        e = embed("💡 That was already suggested", text, c.BLUE)
        e.add_field(name=f"Suggestion {row['id']}", value=util.cut(row["text"], 1000), inline=False)
        e.add_field(name="You wrote", value=util.cut(m.content, 1000), inline=False)
        e.set_footer(text="Not the same thing? Press the button within an hour and I will post yours.", icon_url=c.LOGO)
        view = Different(self, m.author, m.channel, m.content, files, skipped)
        try:
            view.notice = await m.author.send(embed=e, view=view)
            how = "They were sent a DM."
        except discord.HTTPException:
            e.set_footer(text="Not the same thing? Press the button within 2 minutes and I will post yours.", icon_url=c.LOGO)
            try:
                view.notice = await m.channel.send(m.author.mention, embed=e, view=view, delete_after=120)
                how = "Their DMs are closed, so I told them in the channel."
            except discord.HTTPException:
                return False
        await self.bot.audit(embed("Repeat suggestion stopped", m.content, c.GRAY, By=who(m.author), Same_as=link, Told=how))
        return True

    async def publish(self, author, channel, text, files, skipped):
        """Post the card. Returns it, or None if it could not be posted."""
        number = self.bot.store.add_suggestion(author.id, text)
        e = embed(f"💡 Suggestion {number}", text, c.BLUE, Status="⏳ Waiting for review", Suggested_by=author.mention,
                  Files_too_big_to_keep=", ".join(skipped))
        e.set_footer(text="Like this idea? Vote on it instead of posting it again.", icon_url=c.LOGO)
        e.set_author(name=author.display_name, icon_url=author.display_avatar.url)
        picture = next((f for f in files if f.filename.lower().endswith(PICTURES)), None)
        if picture:
            e.set_image(url=f"attachment://{picture.filename}")
        try:
            card = await channel.send(embed=e, files=files, view=Decide(self))
        except discord.HTTPException as err:
            self.bot.store.drop_suggestion(number)
            await self.bot.alert(embed("I could not post a suggestion", str(err), c.RED, From=who(author), They_wrote=util.cut(text, 1000)))
            return None
        self.bot.store.update_suggestion(number, message_id=card.id)
        await self.bot.audit(embed(f"Suggestion {number} posted", text, c.BLUE, By=who(author), Card=f"[Jump to it]({card.jump_url})"))
        return card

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
