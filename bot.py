"""Evergreen Mesh Discord bot."""
import logging
import os
import sys

import discord
from discord import app_commands
from discord.ext import commands

import config as c
import util
from store import Store

log = logging.getLogger("evergreen")
COGS = ("moderation", "automod", "tickets", "logs", "members", "announce", "counter", "info", "honeypot", "dms", "appeals", "suggestions", "watch", "reports", "alertrole")

NEEDED = ("view_channel", "send_messages", "embed_links", "attach_files", "read_message_history",
          "manage_messages", "manage_channels", "manage_roles", "kick_members", "ban_members",
          "moderate_members", "manage_guild", "view_audit_log", "mention_everyone", "connect")


class Tree(app_commands.CommandTree):
    async def on_error(self, i, error):
        if isinstance(error, util.NotAllowed):
            text = str(error)
        elif isinstance(error, app_commands.CommandOnCooldown):
            text = f"That was just posted here. Try again in {int(error.retry_after) + 1} seconds."
        elif isinstance(getattr(error, "original", None), discord.Forbidden):
            text = ("Discord would not let me do that. Check that my role is above theirs in "
                    "Server Settings > Roles, and that I have the right permissions.")
        else:
            log.error("Command failed", exc_info=error)
            text = "Something went wrong on my end. It has been written to the bot's log."
        try:
            await util.reply(i, util.embed("Could not do that", text, c.RED))
        except discord.HTTPException:
            pass


class EvergreenBot(commands.Bot):
    def __init__(self, store):
        intents = discord.Intents.none()
        intents.guilds = intents.members = intents.moderation = True
        intents.dm_messages = True
        intents.auto_moderation_execution = True
        intents.guild_messages = intents.message_content = True
        intents.guild_reactions = intents.voice_states = intents.invites = intents.expressions = True
        super().__init__(
            command_prefix=commands.when_mentioned, help_command=None, intents=intents, tree_cls=Tree,
            max_messages=5000, allowed_mentions=discord.AllowedMentions.none(),
            activity=discord.Activity(type=discord.ActivityType.watching, name="the mesh"))
        self.store = store
        self.home = None            # our server
        self.hidden = set()         # message ids already covered by another log entry

    async def setup_hook(self):
        for name in COGS:
            await self.load_extension(f"cogs.{name}")

    async def on_ready(self):
        channel = self.get_channel(c.MOD_LOG_CHANNEL)
        if channel is None:
            log.error("PROBLEM: I cannot see the mod log channel. Is the bot in the server?")
            return
        first = self.home is None
        self.home = channel.guild
        if first:
            self.tree.copy_global_to(guild=self.home)
            self.tree.remove_command("appeal", guild=self.home)
            synced = await self.tree.sync(guild=self.home)
            # Everything above belongs to our server only. /appeal is the one command that works in DMs,
            # because banned people are not in the server to use it there.
            appeal = self.tree.get_command("appeal")
            self.tree.clear_commands(guild=None)
            self.tree.add_command(appeal)
            try:
                await self.tree.sync()
            except discord.HTTPException as err:
                log.warning("CHECK: Ban appeals are not ready. On discord.com/developers, open Installation, turn on "
                            "User Install and save, then run setup.sh again (%s)", err)
            log.info("Registered %d commands in %s", len(synced), self.home.name)
            self.self_check()
            self.dispatch("home_ready", self.home)
        log.info("BOT IS ONLINE as %s", self.user)

    def self_check(self):
        """Write anything that is not set up right to the log in plain words."""
        problems = []
        me = self.home.me
        for perm in NEEDED:
            if not getattr(me.guild_permissions, perm):
                problems.append(f"I am missing the server permission: {perm.replace('_', ' ')}")
        for name in ("MOD_LOG", "MOD_BOT", "TRANSCRIPT", "SUPPORT", "ANNOUNCE", "HONEYPOT", "SUGGESTION", "WATCH"):
            ch = self.get_channel(getattr(c, f"{name}_CHANNEL"))
            if ch is None:
                problems.append(f"I cannot see the {name} channel")
                continue
            p = ch.permissions_for(me)
            if not (p.view_channel and p.send_messages and p.embed_links):
                problems.append(f"I cannot post embeds in #{ch.name}")
            if name in ("HONEYPOT", "SUGGESTION") and not p.manage_messages:
                problems.append(f"I cannot delete messages in #{ch.name}")
            if name in ("MOD_LOG", "MOD_BOT", "TRANSCRIPT") and ch.permissions_for(self.home.default_role).view_channel:
                problems.append(f"#{ch.name} can be seen by everyone. It should be staff only")
        if self.get_channel(c.TICKET_CATEGORY) is None:
            problems.append("I cannot see the Support Tickets category")
        if self.get_channel(c.DM_CATEGORY) is None:
            problems.append("I cannot see the category for private messages")
        for rid in c.STAFF_ROLES:
            role = self.home.get_role(rid)
            if role is None:
                problems.append(f"Role {rid} does not exist")
                continue
            if role >= me.top_role:
                problems.append(f"My role is below {role.name}, so I cannot act on people who have it")
            if not (role.permissions.manage_messages or role.permissions.administrator):
                problems.append(f"{role.name} does not have Manage Messages, so they will not see the staff commands")
        for p in problems:
            log.warning("CHECK: %s", p)
        if not problems:
            log.info("CHECK: everything looks good")

    async def post(self, channel_id, e, **kw):
        """Post an embed. Returns the message, or None if it could not be sent."""
        channel = self.get_channel(channel_id)
        if channel is None:
            log.warning("Cannot see channel %s", channel_id)
            return None
        try:
            return await channel.send(embed=e, **kw)
        except discord.HTTPException as err:
            log.warning("Could not post in #%s: %s", channel.name, err)
            return None

    async def audit(self, e, **kw):
        return await self.post(c.MOD_LOG_CHANNEL, e, **kw)

    def alert_role(self):
        role_id = self.store.get("alert_role")
        return self.home.get_role(role_id) if role_id and self.home else None

    async def alert(self, e, ping=False, **kw):
        """Post in the Mod-Bot channel. ping=True is for things that need a mod to look right away."""
        role = self.alert_role() if ping else None
        if role:
            kw.update(content=role.mention, allowed_mentions=discord.AllowedMentions(roles=[role]))
        return await self.post(c.MOD_BOT_CHANNEL, e, **kw)


def main():
    logging.getLogger("discord").setLevel(logging.WARNING)
    token = os.environ.get("DISCORD_TOKEN", "").strip()
    if not token:
        sys.exit("DISCORD_TOKEN is not set. Run setup.sh.")
    bot = EvergreenBot(Store(os.environ.get("DB_PATH", "data/bot.db")))
    try:
        bot.run(token, root_logger=True)
    except discord.LoginFailure:
        sys.exit("PROBLEM: Discord rejected the token. Run: bash setup.sh new-token")
    except discord.PrivilegedIntentsRequired:
        sys.exit("PROBLEM: Turn on Server Members Intent and Message Content Intent on the bot's page "
                 "at discord.com/developers, then run setup.sh again.")


if __name__ == "__main__":
    main()
