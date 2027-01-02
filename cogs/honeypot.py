"""The honeypot: a channel only spam bots post in. Anyone who does is kicked and their spam is cleaned up."""
import io
import logging
import pathlib

import discord
from discord.ext import commands

import config as c
import util
from util import embed, reply, who

log = logging.getLogger("evergreen.honeypot")
TREE = pathlib.Path(__file__).parent.parent / "assets" / "tree.png"
REASON = "Posted in the honeypot channel"


class Counter(discord.ui.View):
    def __init__(self, cog):
        super().__init__(timeout=None)
        self.cog = cog
        self.show.label = f"Kicks: {cog.count():,}"
        self.show.emoji = cog.emoji

    @discord.ui.button(style=discord.ButtonStyle.secondary, custom_id="honeypot:count")
    async def show(self, i, button):
        await reply(i, embed("Honeypot", f"**{self.cog.count():,}** accounts kicked so far. Pressing this button does not "
                             "kick anyone. Posting a message in this channel does."))


def sign():
    e = embed("DO NOT SEND MESSAGES IN THIS CHANNEL",
              "This channel is used to catch spam bots. Any messages sent here will result in **a kick**.")
    e.timestamp = None
    e.set_thumbnail(url=c.LOGO)
    return e


class Honeypot(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.busy = set()       # people being kicked right now
        self.emoji = "🌲"       # until the logo is loaded
        bot.add_view(Counter(self))

    def count(self):
        return self.bot.store.get("honeypot_kicks", c.HONEYPOT_START)

    @commands.Cog.listener()
    async def on_home_ready(self, guild):
        self.emoji = await self.logo()
        await self.place_sign()
        channel = self.bot.get_channel(c.HONEYPOT_CHANNEL)
        if channel and not channel.permissions_for(guild.me).manage_messages:
            log.warning("CHECK: I cannot delete messages in the honeypot channel")

    async def logo(self):
        """Our tree as an emoji that belongs to the bot, so it does not use up a server emoji slot."""
        try:
            for x in await self.bot.fetch_application_emojis():
                if x.name == "evergreen_tree":
                    return x
            return await self.bot.create_application_emoji(name="evergreen_tree", image=TREE.read_bytes())
        except (discord.HTTPException, OSError) as err:
            log.warning("Could not load the logo emoji: %s", err)
            return "🌲"

    async def place_sign(self):
        """Post the warning, or update the one that is already there."""
        channel = self.bot.get_channel(c.HONEYPOT_CHANNEL)
        if channel is None:
            return
        try:
            saved = self.bot.store.get("honeypot_sign")
            if saved:
                try:
                    await channel.get_partial_message(saved).edit(embed=sign(), view=Counter(self))
                    return
                except discord.NotFound:
                    pass
            message = await channel.send(embed=sign(), view=Counter(self))
            self.bot.store.set("honeypot_sign", message.id)
        except discord.HTTPException as err:
            await self.bot.alert(embed("I could not post the honeypot message", str(err), c.RED, Channel=channel.mention))

    @commands.Cog.listener()
    async def on_message(self, message):
        member = message.author
        if (message.channel.id != c.HONEYPOT_CHANNEL or message.webhook_id or member.bot
                or not isinstance(member, discord.Member)):
            return
        self.bot.hidden.add(message.id)
        try:
            await message.delete()
        except discord.HTTPException:
            self.bot.hidden.discard(message.id)
        if util.is_staff(member) or member.id == member.guild.owner_id:
            try:
                await message.channel.send(embed=embed("Careful!", "Staff are not kicked, but please do not post here.", c.AMBER),
                                           delete_after=8)
            except discord.HTTPException:
                pass
            return
        if member.id in self.busy:
            return
        self.busy.add(member.id)
        log.info("Honeypot: %s (%s) posted", member, member.id)
        try:
            await self.catch(member, message)
        except Exception as err:
            log.exception("Honeypot failed on %s", member)
            await self.bot.alert(embed("The honeypot hit a problem", str(err), c.RED, Member=who(member)))
        finally:
            self.busy.discard(member.id)

    async def cannot_kick(self, member, why):
        log.warning("Honeypot could not kick %s: %s", member, why)
        await self.bot.alert(embed("The honeypot could not kick someone", why, c.RED, Member=who(member)))

    async def catch(self, member, message):
        me = member.guild.me
        if not me.guild_permissions.kick_members:
            return await self.cannot_kick(member, "I do not have the **Kick Members** permission.")
        if member.top_role >= me.top_role:
            return await self.cannot_kick(member, f"Their highest role, {member.top_role.mention}, is above mine or the same as mine. "
                                          "Move my role above it in Server Settings > Roles.")
        e = embed("🌲 You were kicked from Evergreen Mesh",
                  "You posted in a channel that is only there to catch spam bots.\n\n"
                  "**Did not post it yourself?** Someone may be using your account. Change your Discord password, which also "
                  "signs out everyone else.\n\n**Just a mistake?** You are not banned, so you can join again with a new invite.", c.RED)
        e.set_thumbnail(url=c.LOGO)
        try:
            await member.send(embed=e)
            told = True
        except discord.HTTPException:
            told = False
        try:
            await member.kick(reason=REASON)
        except discord.HTTPException as err:
            return await self.cannot_kick(member, str(err))
        self.bot.store.set("honeypot_kicks", self.count() + 1)

        posts = self.bot.store.messages_from(member.id, c.HONEYPOT_CLEAN_MINUTES * 60)
        cleaned = await self.clean(posts, message.id)
        sample = util.cut(discord.utils.escape_markdown(message.content), 900) or "(no text)"
        extra = {"Message": sample, "Files": ", ".join(a.filename for a in message.attachments),
                 "Also_deleted": f"{cleaned} other messages from the last {c.HONEYPOT_CLEAN_MINUTES} minutes" if cleaned else ""}
        await self.bot.get_cog("Moderation").record("kick", member, self.bot.user, REASON, auto=True, told=told, extra=extra)
        if len(posts) > 1:
            text = "\n".join(f"#{getattr(self.bot.get_channel(p['channel_id']), 'name', p['channel_id'])}: {p['content']}"
                             + (f" [files: {p['files']}]" if p["files"] else "") for p in posts)
            await self.bot.audit(embed("Messages removed by the honeypot", color=c.GRAY, Member=who(member)),
                                 file=discord.File(io.BytesIO(text.encode()), "honeypot-messages.txt"))
        await self.place_sign()

    async def clean(self, posts, already):
        """Delete what they posted in other channels. Spam bots usually hit several at once."""
        done = 0
        for p in posts:
            channel = self.bot.get_channel(p["channel_id"]) or self.bot.home.get_thread(p["channel_id"])
            if p["id"] == already or channel is None:
                continue
            self.bot.hidden.add(p["id"])
            try:
                await channel.get_partial_message(p["id"]).delete()
                done += 1
            except discord.HTTPException:
                self.bot.hidden.discard(p["id"])
        return done


async def setup(bot):
    await bot.add_cog(Honeypot(bot))
