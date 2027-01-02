"""Staff commands: warn, mute, timeout, kick, ban, purge, slowdown, lock, raid mode and history.

Staff names only ever go to the mod log and private replies, never to members."""
from datetime import timedelta
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks

import config as c
import util
from util import embed, reply, staff_only, who

LOOK = {"warn": ("Warning", c.AMBER), "timeout": ("Timeout", c.AMBER), "untimeout": ("Timeout removed", c.GREEN),
        "mute": ("Mute", c.AMBER), "unmute": ("Unmute", c.GREEN),
        "kick": ("Kick", c.RED), "ban": ("Ban", c.RED), "unban": ("Unban", c.GREEN), "note": ("Note", c.BLUE)}
DONE = {"warn": "warned", "timeout": "timed out", "kick": "kicked", "ban": "banned", "mute": "muted",
        "untimeout": "taken out of timeout", "unmute": "unmuted", "unban": "unbanned"}
NEXT = {"warn": "Please take a moment to read the server rules. More warnings can lead to a timeout or a ban.",
        "timeout": "You can read messages, but you cannot talk until this runs out.",
        "mute": "You can read messages, but you cannot talk until staff unmute you.",
        "kick": "You can join again with a new invite. Please follow the server rules if you do.",
        "ban": "You can no longer join the server.",
        "unban": f"Welcome back! You can join again here: {c.INVITE}",
        "untimeout": "You can talk again.", "unmute": "You can talk again."}
MAX_TIMEOUT = timedelta(days=28)
Reason = app_commands.Range[str, 1, 400]


def staff_cmd(**kw):
    """A slash command hidden from, and refused for, anyone who is not staff."""
    def wrap(func):
        func = app_commands.default_permissions(manage_messages=True)(func)
        func = app_commands.guild_only()(func)
        return app_commands.command(**kw)(staff_only()(func))
    return wrap


class Moderation(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.raid_kicks = 0
        self.raid_reminder.start()
        self.renew_mutes.start()

    def cog_unload(self):
        self.raid_reminder.cancel()
        self.renew_mutes.cancel()

    # ---- shared pieces

    def refuse(self, i, target):
        """Why this person cannot be acted on, or None if it is fine."""
        me = i.guild.me
        if target.id == i.user.id:
            return "You cannot do that to yourself."
        if target.id == me.id:
            return "Nice try."
        if target.id == i.guild.owner_id:
            return "That is the server owner."
        if isinstance(target, discord.Member):
            if util.is_staff(target) and not util.is_admin(i.user):
                return "Only an admin can do that to another staff member."
            if util.is_admin(target):
                return "Admins cannot be moderated with the bot."
        return None

    def outranked(self, i, target):
        if isinstance(target, discord.Member) and target.top_role >= i.guild.me.top_role:
            return "Their role is higher than mine. Move my role up in Server Settings > Roles."
        return None

    async def tell(self, user, kind, reason, detail=""):
        """DM the person. Returns False if their DMs are closed."""
        e = embed(f"🌲 You were {DONE[kind]} in Evergreen Mesh", NEXT[kind], LOOK[kind][1], Reason=reason, Length=detail)
        e.set_thumbnail(url=c.LOGO)
        try:
            extra = {}
            if kind == "ban":
                appeals = self.bot.get_cog("Appeals")
                e.add_field(name="Want to appeal?", value=appeals.instructions(), inline=False)
                extra["view"] = appeals.button()
            await user.send(embed=e, **extra)
            return True
        except discord.HTTPException:
            return False

    async def record(self, kind, user, mod, reason, detail="", auto=False, told=None, extra=None):
        """Save a case and post it in the mod log. Returns the case number."""
        case = self.bot.store.add_case(kind, user.id, mod.id, reason, detail, auto)
        title, color = LOOK[kind]
        e = embed(f"{title} | Case {case}", color=color, Member=who(user),
                  By="Automatic" if auto else who(mod), Reason=reason, Length=detail, **(extra or {}))
        if kind == "warn":
            e.add_field(name="Active warnings", value=str(self.bot.store.warning_count(user.id)))
        if told is False:
            e.add_field(name="DM", value="Not delivered, their DMs are closed")
        e.set_thumbnail(url=user.display_avatar.url)
        await self.bot.audit(e)
        return case

    async def finish(self, i, kind, user, case, told):
        note = "" if told is not False else "\nThey were not told, because their DMs are closed."
        await reply(i, embed(f"{LOOK[kind][0]} | Case {case}", f"{user.mention} was {DONE[kind]}.{note}", LOOK[kind][1]))

    async def blocked(self, i, problem):
        if problem:
            await reply(i, embed("Could not do that", problem, c.RED))
        return bool(problem)

    # ---- people

    @staff_cmd(description="Warn a member. They get a DM and it goes on their record.")
    async def warn(self, i: discord.Interaction, member: discord.Member, reason: Reason):
        if await self.blocked(i, self.refuse(i, member)):
            return
        await i.response.defer(ephemeral=True)
        told = await self.tell(member, "warn", reason)
        case = await self.record("warn", member, i.user, reason, told=told)
        await self.finish(i, "warn", member, case, told)

    @staff_cmd(description="Stop a member from talking for a while.")
    @app_commands.describe(length="Like 10m, 2h, 1d or 1d 12h. 28 days at most.")
    async def timeout(self, i: discord.Interaction, member: discord.Member, length: str, reason: Reason):
        seconds = util.parse_duration(length)
        problem = self.refuse(i, member) or self.outranked(i, member)
        if not seconds or seconds > 28 * 86400:
            problem = "I did not understand that length. Try 10m, 2h or 1d. The most Discord allows is 28d."
        if await self.blocked(i, problem):
            return
        await i.response.defer(ephemeral=True)
        await member.timeout(timedelta(seconds=seconds), reason=f"{i.user}: {reason}")
        self.set_muted(member.id, False)
        detail = util.say_duration(seconds)
        told = await self.tell(member, "timeout", reason, detail)
        case = await self.record("timeout", member, i.user, reason, detail, told=told)
        await self.finish(i, "timeout", member, case, told)

    @staff_cmd(description="End a member's timeout early.")
    async def untimeout(self, i: discord.Interaction, member: discord.Member, reason: Reason):
        await self.lift(i, "untimeout", member, reason)

    @staff_cmd(description="Stop a member from talking until you unmute them.")
    async def mute(self, i: discord.Interaction, member: discord.Member, reason: Reason):
        if await self.blocked(i, self.refuse(i, member) or self.outranked(i, member)):
            return
        await i.response.defer(ephemeral=True)
        await member.timeout(MAX_TIMEOUT, reason=f"{i.user}: {reason}")
        self.set_muted(member.id, True)
        detail = "Until staff unmute them"
        told = await self.tell(member, "mute", reason, "Until staff unmute you")
        case = await self.record("mute", member, i.user, reason, detail, told=told)
        await self.finish(i, "mute", member, case, told)

    @staff_cmd(description="Let a muted member talk again.")
    async def unmute(self, i: discord.Interaction, member: discord.Member, reason: Reason):
        await self.lift(i, "unmute", member, reason)

    async def lift(self, i, kind, member, reason):
        if not member.is_timed_out() and member.id not in self.muted():
            return await reply(i, embed("Nothing to do", f"{member.mention} can already talk.", c.GRAY))
        if await self.blocked(i, self.refuse(i, member) or self.outranked(i, member)):
            return
        await i.response.defer(ephemeral=True)
        await member.timeout(None, reason=f"{i.user}: {reason}")
        self.set_muted(member.id, False)
        told = await self.tell(member, kind, reason)
        case = await self.record(kind, member, i.user, reason, told=told)
        await self.finish(i, kind, member, case, told)

    def muted(self):
        return self.bot.store.get("muted", [])

    def set_muted(self, user_id, on):
        ids = set(self.muted()) - {user_id}
        self.bot.store.set("muted", sorted(ids | {user_id} if on else ids))

    @tasks.loop(hours=12)
    async def renew_mutes(self):
        """Discord timeouts end after 28 days at most, so mutes are topped up until someone unmutes."""
        if self.bot.home is None:
            return
        for user_id in self.muted():
            member = self.bot.home.get_member(user_id)
            if member is None:
                continue        # they left; Discord keeps the timeout if they come back
            left = member.timed_out_until - discord.utils.utcnow() if member.timed_out_until else timedelta(0)
            if left < timedelta(days=14):
                try:
                    await member.timeout(MAX_TIMEOUT, reason="Still muted")
                except discord.HTTPException as err:
                    await self.bot.alert(embed("I could not keep someone muted", str(err), c.RED, Member=who(member)))

    @staff_cmd(description="Remove a member. They can come back with an invite.")
    async def kick(self, i: discord.Interaction, member: discord.Member, reason: Reason):
        if await self.blocked(i, self.refuse(i, member) or self.outranked(i, member)):
            return
        await i.response.defer(ephemeral=True)
        told = await self.tell(member, "kick", reason)
        await member.kick(reason=f"{i.user}: {reason}")
        case = await self.record("kick", member, i.user, reason, told=told)
        await self.finish(i, "kick", member, case, told)

    @staff_cmd(description="Ban someone. Works with a user ID too, even if they already left.")
    @app_commands.describe(delete_days="Also delete their messages from this many days back.")
    async def ban(self, i: discord.Interaction, user: discord.User, reason: Reason,
                  delete_days: app_commands.Range[int, 0, 7] = 0):
        target = i.guild.get_member(user.id) or user
        if await self.blocked(i, self.refuse(i, target) or self.outranked(i, target)):
            return
        await i.response.defer(ephemeral=True)
        told = await self.tell(target, "ban", reason) if isinstance(target, discord.Member) else None
        await i.guild.ban(target, reason=f"{i.user}: {reason}", delete_message_seconds=delete_days * 86400)
        case = await self.record("ban", target, i.user, reason, told=told)
        await self.finish(i, "ban", target, case, told)

    @staff_cmd(description="Lift a ban. In an appeal channel, just press Enter.")
    @app_commands.describe(user="Their user ID. Leave empty in an appeal channel", reason="Optional. They will see it")
    async def unban(self, i: discord.Interaction, user: Optional[discord.User] = None, reason: Optional[Reason] = None):
        await i.response.defer(ephemeral=True)
        if user is None:
            row = self.bot.store.dm_in(i.channel_id)
            if row is None:
                return await reply(i, embed("Who should I unban?", "Put their user ID in the **user** box. You can only leave it empty "
                                            "inside an appeal channel.", c.RED))
            user = await self.bot.fetch_user(row["user_id"])
        try:
            await i.guild.unban(user, reason=f"{i.user}: {reason or 'no reason given'}")
        except discord.NotFound:
            return await reply(i, embed("Nothing to do", f"{user.mention} is not banned.", c.GRAY))
        dms = self.bot.get_cog("DMs")
        appealed = dms.open_channel(user.id) is not None
        if appealed:
            try:
                await user.send(embed=dms.accepted_message(reason or ""))
                told = True
            except discord.HTTPException:
                told = False
        else:
            told = await self.tell(user, "unban", reason or "")
        case = await self.record("unban", user, i.user, reason or ("Appeal accepted" if appealed else "No reason given"), told=told or None)
        await reply(i, embed(f"Unban | Case {case}", f"{user.mention} can join again. " + (
            "I sent them an invite." if told else "I could not message them, so send them an invite yourself.")
                             + (" Their appeal is closing now." if appealed else "")))
        if appealed:
            await dms.accepted(user.id, i.user)

    # ---- records

    @staff_cmd(description="Add a private staff note to someone's record. They are not told.")
    async def note(self, i: discord.Interaction, user: discord.User, text: Reason):
        await i.response.defer(ephemeral=True)
        case = await self.record("note", user, i.user, text)
        await reply(i, embed(f"Note saved | Case {case}", f"Added to {user.mention}'s record.", c.BLUE))

    @staff_cmd(description="Show someone's warnings, timeouts, bans and notes.")
    async def history(self, i: discord.Interaction, user: discord.User):
        rows = self.bot.store.cases_for(user.id)
        lines = []
        for r in rows[:15]:
            by = "Automatic" if r["auto"] else f"<@{r['mod_id']}>"
            extra = f" ({r['detail']})" if r["detail"] else ""
            lines.append(f"**Case {r['id']}: {LOOK[r['kind']][0]}**{extra} <t:{r['at']}:R> by {by}\n"
                         f"{util.cut(r['reason'], 180)}")
        if len(rows) > 15:
            lines.append(f"...and {len(rows) - 15} older.")
        e = embed(f"History for {user.name}", "\n\n".join(lines) or "Nothing on record.", c.BLUE,
                  Active_warnings=str(self.bot.store.warning_count(user.id)))
        e.set_thumbnail(url=user.display_avatar.url)
        await reply(i, e)

    @staff_cmd(description="Remove a case from someone's record, by case number.")
    async def removecase(self, i: discord.Interaction, case: app_commands.Range[int, 1], reason: Reason):
        row = self.bot.store.case(case)
        if not row or row["removed"]:
            return await reply(i, embed("Nothing to do", f"There is no active case {case}.", c.GRAY))
        if await self.blocked(i, "You cannot remove your own case." if row["user_id"] == i.user.id else None):
            return
        await i.response.defer(ephemeral=True)
        self.bot.store.remove_case(case)
        await self.bot.audit(embed(f"Case {case} removed", color=c.BLUE, Was=f"{LOOK[row['kind']][0]}: {row['reason']}",
                                   Member=f"<@{row['user_id']}>", By=who(i.user), Reason=reason))
        await reply(i, embed("Done", f"Case {case} no longer counts."))

    # ---- channels

    @staff_cmd(description="Delete recent messages in this channel.")
    @app_commands.describe(count="How many messages to look through", member="Only delete messages from this person")
    async def purge(self, i: discord.Interaction, count: app_commands.Range[int, 1, 200], reason: Reason,
                    member: Optional[discord.User] = None):
        await i.response.defer(ephemeral=True)
        gone = await i.channel.purge(
            limit=count, check=lambda m: not m.pinned and (member is None or m.author.id == member.id),
            reason=f"{i.user}: {reason}")
        await self.bot.audit(embed("Messages purged", color=c.AMBER, Channel=i.channel.mention, By=who(i.user),
                                   Deleted=str(len(gone)), Only_from=who(member) if member else "", Reason=reason))
        await reply(i, embed("Done", f"Deleted {len(gone)} messages. Pinned messages were kept."))

    @staff_cmd(description="Make people wait between messages in a channel. 2 minutes unless you say otherwise.")
    @app_commands.describe(channel="Leave empty for the channel you are in",
                           wait="Like 30s, 5m or 1h. 6 hours at most. Type off to turn it off.")
    async def slowdown(self, i: discord.Interaction, reason: Reason, channel: Optional[discord.TextChannel] = None,
                       wait: str = "2m"):
        channel = channel or i.channel
        off = wait.strip().lower() in ("off", "0")
        seconds = 0 if off else util.parse_duration(wait)
        problem = None
        if not off and (not seconds or seconds > 21600):
            problem = "I did not understand that length. Try 30s, 2m or 1h, or off. The most Discord allows is 6h."
        elif not hasattr(channel, "slowmode_delay"):
            problem = "That channel does not support slow mode."
        if await self.blocked(i, problem):
            return
        await i.response.defer(ephemeral=True)
        await channel.edit(slowmode_delay=seconds, reason=f"{i.user}: {reason}")
        title = "🐢 Slow mode is on" if seconds else "Slow mode is off"
        state = f"You can send one message every {util.say_duration(seconds)}." if seconds else "You can chat normally again."
        await channel.send(embed=embed(title, state, c.AMBER if seconds else c.GREEN, Reason=reason))
        await self.bot.audit(embed("Slow mode changed", color=c.BLUE, Channel=channel.mention, By=who(i.user),
                                   Wait=util.say_duration(seconds) if seconds else "Off", Reason=reason))
        await reply(i, embed("Done", f"{channel.mention}: {state}"))

    @staff_cmd(description="Stop members from talking in this channel. Staff still can.")
    async def lock(self, i: discord.Interaction, reason: Reason):
        key = f"lock:{i.channel.id}"
        if not isinstance(i.channel, discord.TextChannel):
            return await reply(i, embed("Could not do that", "That only works in normal text channels.", c.RED))
        if self.bot.store.get(key):
            return await reply(i, embed("Nothing to do", "This channel is already locked.", c.GRAY))
        await i.response.defer(ephemeral=True)
        await i.channel.send(embed=embed("🔒 Channel locked", "Only staff can talk here for now.", c.AMBER, Reason=reason))
        want = {i.guild.default_role.id: False, **{r: True for r in c.STAFF_ROLES}}
        before = {}
        for rid in want:
            role = i.guild.get_role(rid)
            if role:
                before[str(rid)] = i.channel.overwrites_for(role).send_messages
        self.bot.store.set(key, before)
        # Staff first, so nobody on staff is shut out halfway through
        for rid, value in reversed(list(want.items())):
            role = i.guild.get_role(rid)
            if role:
                await i.channel.set_permissions(role, overwrite=self.changed(i.channel, role, value),
                                                reason=f"Lock by {i.user}")
        await self.bot.audit(embed("Channel locked", color=c.AMBER, Channel=i.channel.mention, By=who(i.user), Reason=reason))
        await reply(i, embed("Done", "Only staff can talk here now. Use /unlock to undo it."))

    @staff_cmd(description="Undo /lock in this channel.")
    async def unlock(self, i: discord.Interaction):
        key = f"lock:{i.channel.id}"
        before = self.bot.store.get(key)
        if not before:
            return await reply(i, embed("Nothing to do", "I did not lock this channel.", c.GRAY))
        await i.response.defer(ephemeral=True)
        for rid, value in before.items():
            role = i.guild.get_role(int(rid))
            if role:
                ow = self.changed(i.channel, role, value)
                await i.channel.set_permissions(role, overwrite=None if ow.is_empty() else ow,
                                                reason=f"Unlock by {i.user}")
        self.bot.store.set(key, None)
        await i.channel.send(embed=embed("Channel unlocked", "You can talk here again."))
        await self.bot.audit(embed("Channel unlocked", color=c.GREEN, Channel=i.channel.mention, By=who(i.user)))
        await reply(i, embed("Done", "Everyone can talk here again."))

    @staticmethod
    def changed(channel, role, value):
        ow = channel.overwrites_for(role)
        ow.send_messages = value
        return ow

    # ---- raid mode

    raid = app_commands.Group(name="raid", description="Turn raid mode on or off", guild_only=True,
                              default_permissions=discord.Permissions(manage_messages=True))

    @raid.command(name="enable", description="Kick every new person who joins until you turn it off.")
    @staff_only()
    async def raid_on(self, i: discord.Interaction, reason: Reason):
        if self.bot.store.get("raid"):
            return await reply(i, embed("Nothing to do", "Raid mode is already on.", c.GRAY))
        self.bot.store.set("raid", True)
        self.raid_kicks = 0
        self.raid_reminder.restart()
        await reply(i, embed("Raid mode is ON", "Anyone who joins is told to try later and kicked, not banned. "
                             "People already here are not affected. Use `/raid disable` when it is over.", c.RED))
        await self.bot.audit(embed("Raid mode turned ON", color=c.RED, By=who(i.user), Reason=reason))

    @raid.command(name="disable", description="Let people join again.")
    @staff_only()
    async def raid_off(self, i: discord.Interaction):
        if not self.bot.store.get("raid"):
            return await reply(i, embed("Nothing to do", "Raid mode is already off.", c.GRAY))
        self.bot.store.set("raid", False)
        await reply(i, embed("Raid mode is OFF", "People can join again."))
        await self.bot.audit(embed("Raid mode turned OFF", color=c.GREEN, By=who(i.user), Turned_away=str(self.raid_kicks)))

    @raid.command(name="status", description="Check whether raid mode is on.")
    @staff_only()
    async def raid_status(self, i: discord.Interaction):
        on = self.bot.store.get("raid")
        await reply(i, embed("Raid mode is ON" if on else "Raid mode is OFF",
                             f"{self.raid_kicks} people turned away so far." if on else "", c.RED if on else c.GREEN))

    async def turn_away(self, member):
        """Called for each join while raid mode is on."""
        try:
            await member.send(embed=embed("Evergreen Mesh is not taking new members right now",
                                          "We have paused joins for a little while. You are not banned, so please try "
                                          f"again later. Our website is still open: {c.WEBSITE}", c.AMBER))
        except discord.HTTPException:
            pass
        try:
            await member.kick(reason="Raid mode is on")
            self.raid_kicks += 1
            await self.bot.audit(embed("Turned away by raid mode", color=c.AMBER, Member=who(member),
                                       Account_made=discord.utils.format_dt(member.created_at, "R")))
        except discord.HTTPException as err:
            await self.bot.alert(embed("Raid mode could not kick someone", str(err), c.RED, Member=who(member)), ping=True)

    @tasks.loop(hours=1)
    async def raid_reminder(self):
        if self.raid_reminder.current_loop and self.bot.store.get("raid"):
            await self.bot.alert(embed("Raid mode is still on", f"{self.raid_kicks} people turned away so far. "
                                       "Use `/raid disable` when it is over.", c.AMBER), ping=True)


async def setup(bot):
    await bot.add_cog(Moderation(bot))
