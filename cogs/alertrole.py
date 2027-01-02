"""The Moderation Alerts role: made by the bot, and staff turn it on or off for themselves with a button."""
import logging
import re

import discord
from discord.ext import commands

import config as c
import util
from util import embed, reply, who

log = logging.getLogger("evergreen.alertrole")


def panel(role):
    e = embed("🔔 Moderation Alerts",
              f"Want to know right away when something needs a mod? Press the button below to get {role.mention}.\n\n"
              f"**You will be pinged in <#{c.MOD_BOT_CHANNEL}> when:**\n"
              "🔥 An argument may be starting in a channel\n"
              "🚨 Someone may have made a threat or shared private information\n"
              "👀 A message may break the by-laws, like harassment, adult content, politics or ads\n"
              "🔗 A scam link was removed\n"
              "⚠️ Someone keeps getting automatic warnings\n"
              "🛡️ The bot could not kick someone, or raid mode was left on\n\n"
              "**It is only for pings.** It gives no extra permissions, and tickets and private messages still ping all staff like before.\n\n"
              "Need a break? Press the button again to take it off.", c.BLUE)
    e.set_thumbnail(url=c.LOGO)
    return e


class Toggle(discord.ui.View):
    def __init__(self, cog):
        super().__init__(timeout=None)
        self.cog = cog

    async def on_error(self, i, error, item):
        await self.cog.bot.tree.on_error(i, error)

    @discord.ui.button(label="Turn alerts on or off", emoji="🔔", style=discord.ButtonStyle.primary, custom_id="alertrole:toggle")
    async def toggle(self, i, button):
        if not util.is_staff(i.user):
            return await reply(i, embed("Could not do that", "This role is only for staff.", c.RED))
        role = self.cog.bot.alert_role()
        if role is None:
            return await reply(i, embed("Could not do that", "The role is missing. Restart the bot and it will make a new one.", c.RED))
        await i.response.defer(ephemeral=True, thinking=True)
        have = role in i.user.roles
        try:
            if have:
                await i.user.remove_roles(role, reason="Turned moderation alerts off")
            else:
                await i.user.add_roles(role, reason="Turned moderation alerts on")
        except discord.Forbidden:
            return await reply(i, embed("Could not do that", f"I cannot hand out {role.mention}. In Server Settings > Roles, "
                                        "it has to be below my role.", c.RED))
        if have:
            await reply(i, embed("🔕 Alerts are off", "You will not be pinged any more. Press the button again any time.", c.GRAY))
        else:
            await reply(i, embed("🔔 Alerts are on", f"You will be pinged in <#{c.MOD_BOT_CHANNEL}> when something needs a look."))


class AlertRole(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        bot.add_view(Toggle(self))

    @commands.Cog.listener()
    async def on_home_ready(self, guild):
        try:
            role = await self.make_role(guild)
            await self.place_message(guild, role)
        except discord.Forbidden:
            log.warning("CHECK: I could not set up the %s role. I need Manage Roles, and permission to post in the mods channel", c.ALERT_ROLE_NAME)
        except discord.HTTPException as err:
            log.warning("CHECK: I could not set up the %s role: %s", c.ALERT_ROLE_NAME, err)

    async def make_role(self, guild):
        role = self.bot.alert_role()
        if role is None:        # use one that was made by hand, if there is one
            role = discord.utils.find(lambda r: r.name.lower() == c.ALERT_ROLE_NAME.lower() and not r.managed, guild.roles)
        if role is None:
            mod = guild.get_role(c.MOD_ROLE)
            role = await guild.create_role(name=c.ALERT_ROLE_NAME, colour=mod.colour if mod else discord.Colour(c.BLUE),
                                           permissions=discord.Permissions.none(), hoist=False, mentionable=False,
                                           reason="Pings for staff who want moderation alerts")
            self.bot.store.set("alert_role", role.id)
            # New roles start at the very bottom, so move it to just under the bot's own
            mine = max((r for r in await guild.fetch_roles() if guild.me.get_role(r.id)), key=lambda r: r.position)
            if mine.position > 2:
                try:
                    await role.edit(position=mine.position - 1, reason="Just under the bot's role")
                except discord.HTTPException as err:
                    log.warning("I made the %s role but could not move it up: %s", role.name, err)
            log.info("Made the %s role", role.name)
        elif role >= guild.me.top_role:
            log.warning("CHECK: The %s role is above mine, so I cannot give it to people. Drag it below my role", role.name)
        self.bot.store.set("alert_role", role.id)
        return role

    def mods_channel(self, guild):
        """The staff channel named mods, whatever emoji or dashes are around it."""
        for name in c.MODS_CHANNEL_NAMES:
            for ch in guild.text_channels:
                if re.sub(r"[^a-z0-9]", "", ch.name.lower()) == name and not ch.permissions_for(guild.default_role).view_channel:
                    return ch
        return None

    async def place_message(self, guild, role):
        channel = self.mods_channel(guild)
        if channel is None:
            log.warning("CHECK: I could not find a private channel called #mods, so the alerts button went in the Mod-Bot channel")
            channel = self.bot.get_channel(c.MOD_BOT_CHANNEL)
            if channel is None:
                return
        saved = self.bot.store.get("alert_message")      # [channel id, message id]
        if saved:
            old = self.bot.get_channel(saved[0])
            try:
                if old is not None and old.id == channel.id:
                    await old.get_partial_message(saved[1]).edit(embed=panel(role), view=Toggle(self))
                    return
                if old is not None:
                    await old.get_partial_message(saved[1]).delete()
            except discord.NotFound:
                pass
        message = await channel.send(embed=panel(role), view=Toggle(self))
        self.bot.store.set("alert_message", [channel.id, message.id])
        log.info("Posted the alerts button in #%s", channel.name)


async def setup(bot):
    await bot.add_cog(AlertRole(bot))
