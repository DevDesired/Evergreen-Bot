"""Ban appeals by DM.

Discord blocks messages between a bot and a person it shares no server with. The exception is when the person adds
the bot to their own account, which is one button press. So the ban DM has that button and a form to copy and send.
/appeal is a second way in, because commands always work once the bot is on their account. The messages themselves
are handled in dms.py.
"""
import discord
from discord import app_commands
from discord.ext import commands

FORM = """BAN APPEAL
What happened:
Why should we unban you:
What will you do differently:"""


class AppealForm(discord.ui.Modal, title="Ban appeal"):
    happened = discord.ui.TextInput(label="What happened?", style=discord.TextStyle.paragraph, max_length=1000)
    why = discord.ui.TextInput(label="Why should we unban you?", style=discord.TextStyle.paragraph, max_length=1000)
    change = discord.ui.TextInput(label="What will you do differently?", style=discord.TextStyle.paragraph, max_length=1000)

    def __init__(self, bot):
        super().__init__(timeout=1800)
        self.bot = bot

    async def on_submit(self, i):
        await i.response.defer(ephemeral=True, thinking=True)
        text = "\n\n".join(f"**{x.label}**\n{x.value}" for x in (self.happened, self.why, self.change))
        await self.bot.get_cog("DMs").appeal(i, text)

    async def on_error(self, i, error):
        await self.bot.tree.on_error(i, error)


class Appeals(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @staticmethod
    def instructions():
        return ("**1.** Press **Turn on messages** below, then **Authorize**. This lets you message me while you are banned. "
                "It does not give me access to your account.\n"
                f"**2.** Copy this form, fill it out, and send it to me right here:\n```\n{FORM}\n```"
                "If your message will not send, type `/appeal` here instead.")

    def button(self):
        view = discord.ui.View()
        view.add_item(discord.ui.Button(label="Turn on messages", emoji="💬", url="https://discord.com/oauth2/authorize"
                                        f"?client_id={self.bot.application_id}&integration_type=1&scope=applications.commands"))
        return view

    @app_commands.command(name="appeal", description="Appeal your ban from Evergreen Mesh.")
    @app_commands.allowed_installs(guilds=False, users=True)
    @app_commands.allowed_contexts(guilds=False, dms=True, private_channels=False)
    async def appeal(self, i: discord.Interaction):
        await i.response.send_modal(AppealForm(self.bot))


async def setup(bot):
    await bot.add_cog(Appeals(bot))
