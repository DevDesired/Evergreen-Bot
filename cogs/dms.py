"""Private messages to the bot. Each person gets a staff channel, and staff answer with /dm reply.

Anything staff type normally in that channel stays private, so they can talk it over first.
Members only ever see "Evergreen Mesh Team", never a staff member's name.
"""
import asyncio
import io
import re
import time
from collections import defaultdict, deque
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

import config as c
import util
from cogs.tickets import Tickets, transcript
from fancy import body_text
from util import admin_only, embed, reply, staff_only, who

ROOM = 9_000_000        # bytes of files to pass along per message


class SendForm(discord.ui.Modal):
    text = discord.ui.TextInput(label="Message", style=discord.TextStyle.paragraph, max_length=3500,
                                placeholder="They will see this as coming from the Evergreen Mesh Team.")

    def __init__(self, cog, member, file):
        super().__init__(title=util.cut(f"Message {member.display_name}", 45), timeout=1800)
        self.cog, self.member, self.file = cog, member, file

    async def on_submit(self, i):
        await self.cog.reach_out(i, self.member, self.text.value.strip(), self.file)

    async def on_error(self, i, error):
        await self.cog.bot.tree.on_error(i, error)


class DMs(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.locks = defaultdict(asyncio.Lock)          # one message at a time per person, so nobody gets two channels
        self.recent = defaultdict(lambda: deque(maxlen=c.DM_PER_MINUTE + 1))
        self.slowed = {}

    # ---- from the member

    @commands.Cog.listener()
    async def on_message(self, m):
        if m.guild is not None or m.author.bot or self.bot.home is None:
            return
        member = self.bot.home.get_member(m.author.id) or m.author
        if member.id in self.bot.store.get("dm_blocked", []):
            return
        now = time.monotonic()
        recent = self.recent[member.id]
        recent.append(now)
        if len(recent) > c.DM_PER_MINUTE and now - recent[0] < 60:
            if now - self.slowed.get(member.id, -60) >= 60:
                self.slowed[member.id] = now
                await self.say(m, embed("Slow down a little", "You are sending messages too fast, so the last one did not go through. "
                                        "Please wait a minute and send it again.", c.AMBER))
            return
        ban = None
        if not isinstance(member, discord.Member):
            ban = await self.ban_of(member)
            if ban is None:
                return await self.say(m, embed("🌲 Evergreen Mesh", f"I can only pass along messages from people in our server. Join us here: {c.INVITE}"))
        async with self.locks[member.id]:
            await self.receive(member, m, ban)

    async def ban_of(self, user):
        try:
            return await self.bot.home.fetch_ban(user)
        except discord.HTTPException:
            return None

    async def appeal(self, i, text):
        """The /appeal form, for anyone whose normal message will not send."""
        ban = await self.ban_of(i.user) if self.bot.home else None
        if ban is None:
            return await reply(i, embed("You are not banned", f"You can join here: {c.INVITE}"))
        if i.user.id in self.bot.store.get("dm_blocked", []):
            return await reply(i, embed("Your appeal is closed", "Our staff already made a decision.", c.GRAY))
        async with self.locks[i.user.id]:
            try:
                channel, _ = await self.channel_for(i.user, ban)
                await channel.send(embed=self.said(i.user, text))
            except discord.HTTPException as err:
                await self.bot.alert(embed("I could not pass along a ban appeal", f"{text}\n\n{err}", c.RED, From=who(i.user)))
        await reply(i, self.thanks(ban))

    async def channel_for(self, member, ban):
        saved = self.bot.store.dm_for(member.id)
        channel = self.bot.get_channel(saved["channel_id"]) if saved else None
        if channel is None:
            return await self.make_channel(member, ban), True
        if ban and channel.name.startswith("dm-"):
            # They were already talking to us when they were banned, so turn that into an appeal
            await channel.edit(name="appeal-" + channel.name[3:], reason="Now a ban appeal")
            await self.introduce(channel, member, ban)
            return channel, True
        return channel, False

    @staticmethod
    def said(member, text):
        e = embed("💬 Message from member", text, c.GREEN)
        e.set_author(name=f"{member.display_name} ({member.name})", icon_url=member.display_avatar.url)
        return e

    @staticmethod
    def thanks(ban):
        if ban:
            e = embed("🌲 We got your ban appeal", "The Evergreen Mesh team has been notified. Please allow some time for someone to get "
                      "back to you. We will reply right here.\n\nYou can add more messages or screenshots while you wait.")
        else:
            e = embed("🌲 Thanks for your message!",
                      "The Evergreen Mesh team has been notified. Please allow some time for someone to get back to you. "
                      "We will reply right here.\n\nYou can keep adding messages or screenshots. Only our staff can see them.\n\n"
                      f"**Need help right now?** Press **I NEED A MOD** in <#{c.SUPPORT_CHANNEL}>.")
        e.set_thumbnail(url=c.LOGO)
        return e

    async def receive(self, member, m, ban=None):
        try:
            channel, new = await self.channel_for(member, ban)
            files, skipped = await Tickets.attachments([m], ROOM)
            e = self.said(member, m.content or "")
            if m.stickers:
                e.add_field(name="Stickers", value=util.cut(", ".join(s.name for s in m.stickers), 1000))
            if skipped:
                e.add_field(name="Files too big to pass along", value=util.cut(", ".join(skipped), 1000))
            await channel.send(embed=e, files=files)
        except discord.HTTPException as err:
            await self.bot.alert(embed("I could not pass along a private message", f"{util.cut(m.content, 1500)}\n\n{err}", c.RED,
                                       From=who(member)))
            await self.say(m, embed("Sorry, that did not go through", "Something went wrong on our end. Our staff have been told.", c.RED))
            return
        if new:
            await self.say(m, self.thanks(ban))
        else:
            try:
                await m.add_reaction("✅")      # a quiet "got it"
            except discord.HTTPException:
                pass

    @staticmethod
    async def say(m, e):
        try:
            await m.channel.send(embed=e)
        except discord.HTTPException:
            pass

    async def make_channel(self, member, ban=None):
        guild = self.bot.home
        see = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True, attach_files=True,
                                          embed_links=True)
        access = {guild.default_role: discord.PermissionOverwrite(view_channel=False),
                  guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, embed_links=True, attach_files=True,
                                                        read_message_history=True, manage_channels=True, manage_messages=True)}
        staff = [r for r in map(guild.get_role, c.STAFF_ROLES) if r]
        access.update({r: see for r in staff})
        name = re.sub(r"[^a-z0-9]+", "-", member.name.lower()).strip("-")[:60] or str(member.id)
        channel = await guild.create_text_channel(
            f"{'appeal' if ban else 'dm'}-{name}", category=self.bot.get_channel(c.DM_CATEGORY), overwrites=access,
            topic=f"Private messages with {member.name} | {member.id}", reason=f"{member} messaged the bot")
        self.bot.store.open_dm(member.id, channel.id)
        await self.introduce(channel, member, ban)
        await self.bot.audit(embed("Ban appeal opened" if ban else "Private message conversation opened", color=c.GREEN, With=who(member),
                                   Channel=channel.mention))
        return channel

    async def introduce(self, channel, member, ban):
        staff = [r for r in map(self.bot.home.get_role, c.STAFF_ROLES) if r]
        past = len(self.bot.store.cases_for(member.id))
        e = embed("📬 New private message", "**`/dm reply`** answers them. They will see it as coming from the team, not from you.\n"
                  "**Typing normally** is staff only. They never see it.\n"
                  "**`/dm close`** saves a transcript and deletes this channel.", c.BLUE, From=who(member),
                  On_record=f"{past} past cases, see /history" if past else "Nothing")
        sent = self.bot.store.get("reached_out", {}).get(str(member.id))
        if sent:
            e.add_field(name="We messaged them first", value=f"<t:{sent['at']}:R> by <@{sent['by']}>\n{util.cut(sent['text'], 850)}", inline=False)
        if ban:
            e.title, e.color = "📝 New ban appeal", c.AMBER
            case = self.bot.store.last_ban(member.id)
            e.add_field(name="Banned for", value=util.cut(case["reason"] if case else ban.reason or "No reason on record", 1000), inline=False)
            if case:
                e.add_field(name="Banned", value=f"<t:{case['at']}:R> by <@{case['mod_id']}>")
            e.add_field(name="To decide", inline=False, value="**Accept:** type `/unban` and press Enter. They get an invite, and this channel closes by itself.\n"
                        "**Deny:** tell them with `/dm reply`, then `/dm close`. Use `/dm block` if they keep asking.")
        e.set_thumbnail(url=member.display_avatar.url)
        await channel.send(content=" ".join(r.mention for r in staff), embed=e,
                           allowed_mentions=discord.AllowedMentions(roles=staff))

    # ---- from staff

    dm = app_commands.Group(name="dm", description="Private messages with members", guild_only=True,
                            default_permissions=discord.Permissions(manage_messages=True))

    async def current(self, i):
        row = self.bot.store.dm_in(i.channel_id)
        if row is None:
            await reply(i, embed("Could not do that", "Use this inside a private message channel.", c.RED))
        return row

    @dm.command(name="reply", description="Send them a reply from the Evergreen Mesh Team.")
    @app_commands.describe(message="What to tell them", file="Optional picture or file")
    @staff_only()
    async def dm_reply(self, i: discord.Interaction, message: app_commands.Range[str, 1, 3500],
                       file: Optional[discord.Attachment] = None):
        row = await self.current(i)
        if row is None:
            return
        if file and file.size > ROOM:
            return await reply(i, embed("Could not do that", "That file is too big. 9 MB is the most I can send.", c.RED))
        await i.response.defer()
        e = embed("🌲 Evergreen Mesh Team", message)
        e.set_thumbnail(url=c.LOGO)
        kw = {"file": await file.to_file()} if file else {}
        try:
            user = self.bot.get_user(row["user_id"]) or await self.bot.fetch_user(row["user_id"])
            await user.send(embed=e, **kw)
        except discord.HTTPException:
            return await i.followup.send(embed=embed("Not delivered", "They may have left the server, turned off DMs, or removed me from their account.\n\n"
                                                     f"**Your message was**\n{util.cut(message, 3000)}", c.RED))
        await i.followup.send(embed=embed("📤 Reply sent", message, c.BLUE, Sent_by=i.user.mention, File=file.filename if file else ""))
        await self.bot.audit(embed("Private message reply sent", message, c.BLUE, To=f"<@{row['user_id']}>", By=who(i.user),
                                   File=file.filename if file else ""))

    @dm.command(name="send", description="Message any member from the Evergreen Mesh Team. Opens a box to type in.")
    @app_commands.describe(member="Who to message", file="Optional picture or file")
    @admin_only()
    async def dm_send(self, i: discord.Interaction, member: discord.Member, file: Optional[discord.Attachment] = None):
        if member.bot:
            return await reply(i, embed("Could not do that", "Bots cannot get messages from me.", c.RED))
        if file and file.size > ROOM:
            return await reply(i, embed("Could not do that", "That file is too big. 9 MB is the most I can send.", c.RED))
        await i.response.send_modal(SendForm(self, member, file))

    async def reach_out(self, i, member, message, file):
        await i.response.defer(ephemeral=True, thinking=True)
        if not message:
            return await reply(i, embed("Not sent", "The message was empty.", c.RED))
        message = body_text(message, self.bot.home)
        e = embed("🌲 Evergreen Mesh Team", message)
        e.set_thumbnail(url=c.LOGO)
        e.set_footer(text="You can reply right here and our staff will see it.", icon_url=c.LOGO)
        kw = {"file": await file.to_file()} if file else {}
        try:
            await member.send(embed=e, **kw)
        except discord.HTTPException:
            return await reply(i, embed("Not delivered", f"{member.mention} has their DMs turned off or blocked me.\n\n"
                                        f"**Your message was**\n{util.cut(message, 3000)}", c.RED))
        name = file.filename if file else ""
        channel = self.open_channel(member.id)
        if channel:
            try:
                await channel.send(embed=embed("📤 Message sent", message, c.BLUE, Sent_by=i.user.mention, File=name))
            except discord.HTTPException:
                pass
            where = f"Replies go to {channel.mention}."
        else:
            # Remember it, so staff know what it is about if they answer
            now = int(time.time())
            recent = {k: v for k, v in self.bot.store.get("reached_out", {}).items() if now - v["at"] < 30 * 86400}
            recent[str(member.id)] = {"text": message, "by": i.user.id, "at": now}
            self.bot.store.set("reached_out", recent)
            where = "If they reply, I will open a staff channel for it."
        if member.id in self.bot.store.get("dm_blocked", []):
            where = "They are blocked from messaging me, so you will not see a reply unless you use `/dm unblock`."
        await reply(i, embed("Message sent", f"Sent to {member.mention}. {where}"))
        await self.bot.audit(embed("Private message sent", message, c.BLUE, To=who(member), By=who(i.user), File=name))

    @dm.command(name="close", description="Save a transcript and close this conversation.")
    @app_commands.describe(tell_them="Let them know it was closed? Yes unless you say otherwise.")
    @staff_only()
    async def dm_close(self, i: discord.Interaction, tell_them: bool = True):
        row = await self.current(i)
        if row is None:
            return
        await i.response.defer()
        bye = None
        if tell_them:
            bye = embed("This conversation was closed", "Thanks for reaching out!" + (
                "" if i.channel.name.startswith("appeal-") else " If you need anything else, just send another message here."), c.GRAY)
        problem = await self.finish(i.channel, row["user_id"], i.user, bye)
        if problem:
            await i.followup.send(embed=embed("Not closed", problem, c.RED))

    async def finish(self, channel, user_id, staff, bye=None, outcome=""):
        """Save a transcript, tell them, and delete the channel. Returns what went wrong, or None."""
        by = who(staff) if staff else "Someone using Discord's own unban button"
        async with self.locks[user_id]:
            row = self.bot.store.dm_in(channel.id)
            if row is None:
                return "This is already closing."
            messages = [m async for m in channel.history(limit=None, oldest_first=True)]
            page = transcript(f"Private messages: {channel.name}", messages)
            files, skipped = await Tickets.attachments(messages, ROOM - len(page))
            kind = "Ban appeal" if channel.name.startswith("appeal-") else "Private message conversation"
            saved = await self.bot.post(
                c.TRANSCRIPT_CHANNEL, embed(f"{kind} closed", color=c.GRAY, With=f"<@{user_id}>", Outcome=outcome, Closed_by=by,
                                            Opened=f"<t:{row['at']}:f>", Messages=str(len(messages)),
                                            Files_too_big_to_save=", ".join(skipped)),
                files=[discord.File(io.BytesIO(page), f"{channel.name}.html")] + files)
            if saved is None:
                return ("I could not save the transcript, so I left this open. Check that I can post files in the transcripts channel, "
                        "then use `/dm close`.")
            self.bot.store.close_dm(user_id)
        if bye:
            try:
                user = self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
                await user.send(embed=bye)
            except discord.HTTPException:
                pass
        await self.bot.audit(embed(f"{kind} closed", f"[Transcript]({saved.jump_url})", c.GRAY, With=f"<@{user_id}>", Outcome=outcome, By=by))
        try:
            await channel.send(embed=embed("Saved", "This channel will be deleted in 10 seconds.", c.GRAY, Outcome=outcome))
            await asyncio.sleep(10)
            await channel.delete(reason=f"Conversation closed by {staff or 'an unban'}")
        except discord.HTTPException as err:
            await self.bot.alert(embed("I could not delete a closed conversation", str(err), c.RED, Channel=channel.mention))
        return None

    def open_channel(self, user_id):
        row = self.bot.store.dm_for(user_id)
        return self.bot.get_channel(row["channel_id"]) if row else None

    async def accepted(self, user_id, staff, bye=None):
        """Close someone's appeal once they are unbanned."""
        channel = self.open_channel(user_id)
        if channel is None:
            return
        problem = await self.finish(channel, user_id, staff, bye, "Accepted, they were unbanned")
        if problem and self.bot.store.dm_in(channel.id):
            await channel.send(embed=embed("Not closed", problem, c.RED))

    @commands.Cog.listener()
    async def on_member_unban(self, guild, user):
        """Covers unbans made in Discord's own settings. /unban closes the appeal by itself, and is done before this wakes up."""
        if guild != self.bot.home or self.open_channel(user.id) is None:
            return
        await asyncio.sleep(20)
        await self.accepted(user.id, None, self.accepted_message())

    @staticmethod
    def accepted_message(reason=""):
        e = embed("✅ Your ban appeal was accepted", f"You are unbanned and can join again here: {c.INVITE}\n\n"
                  "This conversation is now closed. Welcome back!", c.GREEN, From_the_team=reason)
        e.set_thumbnail(url=c.LOGO)
        return e

    @dm.command(name="block", description="Ignore someone's messages to the bot. They are not told.")
    @staff_only()
    async def dm_block(self, i: discord.Interaction, user: discord.User, reason: app_commands.Range[str, 1, 400]):
        ids = self.bot.store.get("dm_blocked", [])
        if user.id in ids:
            return await reply(i, embed("Nothing to do", f"{user.mention} is already blocked.", c.GRAY))
        self.bot.store.set("dm_blocked", ids + [user.id])
        await reply(i, embed("Done", f"I will ignore messages from {user.mention}. They can still open tickets."))
        await self.bot.audit(embed("Blocked from messaging the bot", color=c.AMBER, Member=who(user), By=who(i.user), Reason=reason))

    @dm.command(name="unblock", description="Let someone message the bot again.")
    @staff_only()
    async def dm_unblock(self, i: discord.Interaction, user: discord.User):
        ids = self.bot.store.get("dm_blocked", [])
        if user.id not in ids:
            return await reply(i, embed("Nothing to do", f"{user.mention} is not blocked.", c.GRAY))
        self.bot.store.set("dm_blocked", [x for x in ids if x != user.id])
        await reply(i, embed("Done", f"{user.mention} can message me again."))
        await self.bot.audit(embed("Unblocked from messaging the bot", color=c.GREEN, Member=who(user), By=who(i.user)))


async def setup(bot):
    await bot.add_cog(DMs(bot))
