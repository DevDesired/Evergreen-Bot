"""/announce for admins."""
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

import config as c
from fancy import body_text, title_text
from util import admin_only, embed, reply, who


class Form(discord.ui.Modal, title="New announcement"):
    heading = discord.ui.TextInput(label="Title", max_length=200)
    body = discord.ui.TextInput(label="Message", style=discord.TextStyle.paragraph, max_length=4000,
                                placeholder="**bold**, # headings, - lists, [links](https://...), :emoji:, #channels and @roles")

    def __init__(self, bot, everyone, image):
        super().__init__(timeout=1800)
        self.bot, self.everyone, self.image = bot, everyone, image

    async def on_submit(self, i):
        text = body_text(self.body.value, i.guild)
        if len(text) > 4000:
            return await reply(i, embed("Could not do that", "That is a little too long once channels and emoji are filled in. "
                                        "Please shorten it.", c.RED))
        e = embed(title_text(self.heading.value, i.guild) or "Announcement", text)
        if self.image:
            e.set_image(url=self.image.url)
        ping = "**It will ping @everyone.**" if self.everyone else "It will not ping anyone."
        await i.response.send_message(content=f"Preview for <#{c.ANNOUNCE_CHANNEL}>. {ping}", embed=e, ephemeral=True,
                                      view=Confirm(self.bot, e, self.everyone, self.image))

    async def on_error(self, i, error):
        await self.bot.tree.on_error(i, error)


class Confirm(discord.ui.View):
    def __init__(self, bot, e, everyone, image):
        super().__init__(timeout=840)
        self.bot, self.e, self.everyone, self.image, self.used = bot, e, everyone, image, False

    @discord.ui.button(label="Send it", style=discord.ButtonStyle.success)
    async def send(self, i, button):
        if self.used:
            return
        self.used = True
        self.stop()
        await i.response.edit_message(content="Sending...", view=None)
        kw = {}
        if self.image:
            # Upload our own copy, because links to command uploads stop working
            try:
                file = await self.image.to_file(filename="announcement." + self.image.filename.rsplit(".", 1)[-1])
            except discord.HTTPException:
                return await i.edit_original_response(content="I could not load the image, so nothing was sent. Please try again.")
            self.e.set_image(url=f"attachment://{file.filename}")
            kw["file"] = file
        if self.everyone:
            kw.update(content="@everyone", allowed_mentions=discord.AllowedMentions(everyone=True))
        sent = await self.bot.post(c.ANNOUNCE_CHANNEL, self.e, **kw)
        if sent is None:
            return await i.edit_original_response(content="Nothing was sent. Check that I can post in the announcements channel.")
        await i.edit_original_response(content=f"Sent: {sent.jump_url}", embed=None)
        await self.bot.audit(embed("Announcement sent", f"[{self.e.title}]({sent.jump_url})", c.BLUE, By=who(i.user),
                                   Pinged_everyone="Yes" if self.everyone else "No"))

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, i, button):
        self.used = True
        self.stop()
        await i.response.edit_message(content="Cancelled. Nothing was sent.", embed=None, view=None)


class Announce(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(description="Write an announcement. You get a preview before it goes out.")
    @app_commands.describe(ping_everyone="Ping @everyone with it?", image="Optional picture")
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.guild_only()
    @admin_only()
    async def announce(self, i: discord.Interaction, ping_everyone: bool, image: Optional[discord.Attachment] = None):
        if image and not (image.content_type or "").startswith("image/"):
            return await reply(i, embed("Could not do that", "That file is not a picture.", c.RED))
        await i.response.send_modal(Form(self.bot, ping_everyone, image))


async def setup(bot):
    await bot.add_cog(Announce(bot))
