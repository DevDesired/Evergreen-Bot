"""Commands everyone can use."""
import discord
from discord import app_commands
from discord.ext import commands

import config as c
from util import embed


class Info(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(description="What are regions, and do they break the mesh? (No, they do not.)")
    @app_commands.guild_only()
    @app_commands.checks.cooldown(1, 30, key=lambda i: i.channel_id)
    async def regions(self, i: discord.Interaction):
        e = embed("🗺️ What Are Regions?",
                  "Regions are short tags, like `sea`, `pdx` or `pnw`, that tell repeaters which messages to pass along. "
                  "They keep local chat local, so the mesh stays usable as it grows.")
        for name, text in (
            ("✅ They do NOT break the mesh",
             "Adding regions to a repeater does not block anything. Messages sent without a region keep working exactly "
             "like before, unless a repeater owner chooses to turn that off."),
            ("How they work",
             "When you send a message with a region on it, only repeaters carrying that tag pass it along. "
             "A message tagged `pdx` stays around Portland instead of using up airtime in Seattle and Boise."),
            ("Using them on your phone or companion",
             "Set your **Default Region Scope** under **Settings > Network Settings**, or pick a region for each channel. "
             "Only use tags that repeaters near you carry. **Tools > Discover Regions** shows you which ones."),
            ("Running a repeater?",
             "Our Region Config tool writes the commands for you. Just enter your location."),
        ):
            e.add_field(name=name, value=text, inline=False)
        e.set_thumbnail(url=c.LOGO)
        view = discord.ui.View()
        view.add_item(discord.ui.Button(label="Learn More", emoji="📖", url=f"{c.WEBSITE}/regions.html"))
        view.add_item(discord.ui.Button(label="Find Your Tag", emoji="🔎", url=f"{c.WEBSITE}/regions.html#find-your-tag"))
        view.add_item(discord.ui.Button(label="Set Up a Repeater", emoji="📡", url=f"{c.WEBSITE}/region-config.html"))
        await i.response.send_message(embed=e, view=view)


async def setup(bot):
    await bot.add_cog(Info(bot))
