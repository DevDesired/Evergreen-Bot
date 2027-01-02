"""Audit logging: what changed, and who did it.

Three sources feed the mod log:
  1. Discord's own audit log, for anything done to the server, channels, roles and members.
  2. Live events the audit log does not cover: messages, voice, reactions and profile changes.
  3. The bot's own actions, which the other files log with the real staff member's name.
"""
import asyncio
import difflib
import io
import re
import time

import discord
from discord.ext import commands, tasks

import config as c
from util import cut, embed, who

A = discord.AuditLogAction
CREATE, DELETE = discord.AuditLogActionCategory.create, discord.AuditLogActionCategory.delete
# Friendlier names. Any other audit log action is still logged, using Discord's own name for it.
TITLES = {
    A.ban: "Member banned", A.unban: "Member unbanned", A.kick: "Member kicked", A.member_update: "Member changed",
    A.member_role_update: "Member roles changed", A.member_prune: "Members pruned", A.bot_add: "Bot added",
    A.member_move: "Member moved in voice", A.member_disconnect: "Member disconnected from voice",
    A.channel_create: "Channel created", A.channel_delete: "Channel deleted", A.channel_update: "Channel changed",
    A.overwrite_create: "Channel permissions added", A.overwrite_update: "Channel permissions changed",
    A.overwrite_delete: "Channel permissions removed", A.guild_update: "Server settings changed",
    A.message_pin: "Message pinned", A.message_unpin: "Message unpinned",
}
RED = {A.ban, A.kick, A.member_prune}
AMBER = {A.guild_update, A.bot_add, A.webhook_create, A.integration_create, A.member_disconnect}
OVERWRITES = (A.overwrite_create, A.overwrite_update, A.overwrite_delete)
# Logged with the message itself instead, see who_deleted
MESSAGE_DELETES = (A.message_delete, A.message_bulk_delete)
# Commands that do not write their own log entry
LOG_USE_OF = {"history", "ticket add", "ticket remove", "ticket panel", "raid status"}
LEGEND = "-# ~~Crossed out~~ was removed. __**Bold and underlined**__ was added."


def perm(name):
    name = {"read_messages": "view_channel", "moderate_members": "timeout_members", "external_emojis": "use_external_emojis"}.get(name, name)
    return name.replace("_", " ").replace("guild", "server").title()


def perm_lines(**groups):
    marks = {"allowed": "✅ Allowed", "denied": "❌ Denied", "reset": "➖ Back to default"}
    return [f"{marks[k]}: {', '.join(perm(n) for n in sorted(v))}" for k, v in groups.items() if v]


def on(perms):
    return {n for n, value in perms if value} if isinstance(perms, discord.Permissions) else set()


def nice(value):
    if value is None or value == "" or value == [] or value == ():
        return "none"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, discord.Permissions):
        return ", ".join(perm(n) for n in sorted(on(value))) or "none"
    if isinstance(value, discord.PermissionOverwrite):
        allow, deny = value.pair()
        return "; ".join(perm_lines(allowed=on(allow), denied=on(deny))) or "nothing set"
    if isinstance(value, tuple) and len(value) == 2 and isinstance(value[1], discord.PermissionOverwrite):
        return f"{nice(value[0])} ({nice(value[1])})"
    if isinstance(value, (list, tuple, set)):
        return ", ".join(nice(v) for v in value)
    if hasattr(value, "timestamp"):
        return discord.utils.format_dt(value, "f")
    if isinstance(value, discord.Asset):
        return f"[picture]({value.url})"
    if isinstance(value, discord.Object):
        return f"ID `{value.id}`"
    return getattr(value, "mention", None) or getattr(value, "name", None) or str(value)


def changes(entry):
    """Readable before and after lines for an audit log entry."""
    before, after = dict(entry.before), dict(entry.after)
    if entry.action in OVERWRITES:
        a1, a2, d1, d2 = on(before.get("allow")), on(after.get("allow")), on(before.get("deny")), on(after.get("deny"))
        allowed, denied = a2 - a1, d2 - d1
        lines = perm_lines(allowed=allowed, denied=denied, reset=((a1 - a2) | (d1 - d2)) - allowed - denied)
        return "\n".join(lines) or "No permissions were set"
    lines = []
    for key in dict.fromkeys([*before, *after]):
        old, new = before.get(key), after.get(key)
        label = key.replace("_", " ").capitalize()
        if entry.action is A.member_role_update:
            lines += [f"➖ Removed {nice(r)}" for r in old or []] + [f"➕ Added {nice(r)}" for r in new or []]
            break
        if isinstance(old, discord.Permissions) and isinstance(new, discord.Permissions):
            lines += [f"✅ Turned on: {', '.join(perm(n) for n in sorted(on(new) - on(old)))}"] if on(new) - on(old) else []
            lines += [f"❌ Turned off: {', '.join(perm(n) for n in sorted(on(old) - on(new)))}"] if on(old) - on(new) else []
        elif entry.action.category is CREATE:
            if new not in (None, "", [], False, 0):
                lines.append(f"**{label}:** {cut(nice(new), 700)}")
        elif entry.action.category is DELETE:
            if old not in (None, "", [], False, 0):
                lines.append(f"**{label}:** {cut(nice(old), 700)}")
        else:
            lines.append(f"**{label}:** {cut(nice(old), 500)} → {cut(nice(new), 500)}")
    return "\n".join(lines)


def highlight(old, new):
    """Mark the words that changed. Returns (before, after) ready to post."""
    esc = discord.utils.escape_markdown
    a, b = re.split(r"(\s+)", old), re.split(r"(\s+)", new)
    # Skip what is the same at both ends, then only compare the middle word by word if it is short.
    # Comparing a long, repetitive message in full is slow enough to freeze the bot.
    head = 0
    while head < min(len(a), len(b)) and a[head] == b[head]:
        head += 1
    tail = 0
    while tail < min(len(a), len(b)) - head and a[-1 - tail] == b[-1 - tail]:
        tail += 1
    x, y = a[head:len(a) - tail], b[head:len(b) - tail]
    if max(len(x), len(y)) <= 150:
        steps = difflib.SequenceMatcher(None, x, y, autojunk=False).get_opcodes()
    else:
        steps = [("replace", 0, len(x), 0, len(y))]
    same = [w for w in a[:head] + a[len(a) - tail:] if w.strip()]
    same += [w for kind, i1, i2, _, _ in steps if kind == "equal" for w in x[i1:i2] if w.strip()]
    if not same:
        return esc(old), esc(new)       # nothing in common, so marking every word would not help

    def mark(text, left, right):
        # Markers have to touch the text, and cannot run across lines
        return "".join(p if not p.strip() or "\n" in p else re.sub(r"^(\s*)(.*?)(\s*)$", lambda m: m[1] + left + esc(m[2]) + right + m[3], p)
                       for p in re.split(r"(\n+)", text))
    before = after = esc("".join(a[:head]))
    for kind, i1, i2, j1, j2 in steps:
        was, now = "".join(x[i1:i2]), "".join(y[j1:j2])
        before += esc(was) if kind == "equal" else mark(was, "~~", "~~")
        after += esc(now) if kind == "equal" else mark(now, "__**", "**__")
    end = esc("".join(a[len(a) - tail:]))
    return before + end, after + end


def text_file(text, name):
    return discord.File(io.BytesIO(text.encode()[:8_000_000]), name)


class Logs(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.batch = []         # small things, posted together once a minute
        self.invites = None
        self.seen = {}          # audit entry id -> how many deletes it has counted so far
        self.credits = []       # deletes the audit log reported that are not matched to a message yet
        self.checked = 0.0
        self.lock = asyncio.Lock()
        self.flush.start()
        self.tidy.start()

    def cog_unload(self):
        self.flush.cancel()
        self.tidy.cancel()

    def ours(self, guild):
        return self.bot.home is not None and guild is not None and guild.id == self.bot.home.id

    @commands.Cog.listener()
    async def on_home_ready(self, guild):
        self.invites = await self.read_invites()
        try:
            await self.read_deletes()
        except discord.HTTPException:
            pass
        self.credits.clear()    # those happened before we started

    @tasks.loop(hours=6)
    async def tidy(self):
        self.bot.store.forget_old_messages(c.KEEP_MESSAGES_DAYS)

    # ---- Discord's audit log

    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entry):
        # Things this bot does are already logged with the real person's name
        if not self.ours(entry.guild) or entry.user_id == self.bot.user.id or entry.action in MESSAGE_DELETES:
            return
        act, target, extra = entry.action, entry.target, entry.extra
        plain = re.sub(r"(create|update|delete)$", lambda m: {"update": "changed"}.get(m[1], m[1] + "d"), act.name)
        title = TITLES.get(act) or plain.replace("_", " ").replace("guild", "server").capitalize()
        color = (c.RED if act in RED or act.category is DELETE else c.AMBER if act in AMBER
                 else c.GREEN if act.category is CREATE else c.BLUE)
        if act is A.member_update and hasattr(entry.after, "timed_out_until"):
            title, color = ("Member timed out", c.AMBER) if entry.after.timed_out_until else ("Timeout removed", c.GREEN)
        if isinstance(target, (discord.Member, discord.User)):
            shown = who(target)
        else:
            shown = nice(target) if target is not None else ""
        fields = {"Target": shown, "By": who(entry.user) if entry.user else f"ID `{entry.user_id}`"}
        if act in OVERWRITES and extra is not None:
            fields = {"Channel": shown, "Permissions_for": nice(extra), "By": fields["By"]}
        else:
            if getattr(extra, "channel", None) is not None:
                fields["Channel"] = nice(extra.channel)
            if getattr(extra, "count", None):
                fields["How_many"] = str(extra.count)
        await self.bot.audit(embed(title, changes(entry), color, **fields, Reason=entry.reason))

    # ---- who deleted a message

    async def read_deletes(self):
        """Discord adds up deletes in one audit entry, so a rising count means another delete."""
        self.checked = time.monotonic()
        async for entry in self.bot.home.audit_logs(limit=15, action=A.message_delete):
            count = getattr(entry.extra, "count", 1)
            new = count - self.seen.get(entry.id, 0)
            self.seen[entry.id] = count
            for _ in range(min(new, 50)):
                self.credits.append((time.monotonic(), getattr(entry.target, "id", None),
                                     getattr(getattr(entry.extra, "channel", None), "id", None), entry.user, entry.user_id))
        self.credits = [x for x in self.credits if time.monotonic() - x[0] < 60]
        if len(self.seen) > 500:
            self.seen = dict(list(self.seen.items())[-100:])

    async def who_deleted(self, channel_id, author_id):
        """Discord only records it when someone deletes another person's message."""
        gone = time.monotonic()
        await asyncio.sleep(2)          # the audit log runs slightly behind
        async with self.lock:
            try:
                if self.checked < gone + 1:
                    await self.read_deletes()
            except discord.HTTPException:
                return "Unknown. I need the View Audit Log permission to see this"
            for x in self.credits:
                if x[2] == channel_id and author_id in (None, x[1]):
                    self.credits.remove(x)
                    return who(x[3]) if x[3] else f"ID `{x[4]}`"
        return f"<@{author_id}> (their own message)" if author_id else "Probably the person who wrote it"

    async def who_bulk_deleted(self, channel_id):
        await asyncio.sleep(2)
        try:
            async for entry in self.bot.home.audit_logs(limit=5, action=A.message_bulk_delete):
                recent = (discord.utils.utcnow() - entry.created_at).total_seconds() < 20
                if recent and getattr(entry.target, "id", None) == channel_id:
                    if entry.user_id == self.bot.user.id:
                        return "This bot. See the purge entry for who asked"
                    return who(entry.user) if entry.user else f"ID `{entry.user_id}`"
        except discord.HTTPException:
            pass
        return "Unknown. This also happens when someone is banned and their messages are removed"

    # ---- messages

    @commands.Cog.listener()
    async def on_message(self, m):
        if self.ours(m.guild) and not m.author.bot and not m.webhook_id:
            self.bot.store.keep_message(m)

    @commands.Cog.listener()
    async def on_raw_message_delete(self, p):
        if self.bot.home is None or p.guild_id != self.bot.home.id:
            return
        m, saved = p.cached_message, self.bot.store.message(p.message_id)
        self.bot.store.forget_messages([p.message_id])
        if p.message_id in self.bot.hidden:
            self.bot.hidden.discard(p.message_id)
            return
        if p.channel_id in (c.MOD_LOG_CHANNEL, c.TRANSCRIPT_CHANNEL) and not saved and (m is None or m.author.bot):
            old = m.embeds[0].title if m and m.embeds else ""
            by = await self.who_deleted(p.channel_id, m.author.id if m else None)
            await self.bot.audit(embed("⚠️ A log entry was deleted", "Someone deleted a message from a log channel.", c.RED,
                                       Deleted_by=by, Channel=f"<#{p.channel_id}>", It_was=old))
            return
        if m and m.author.bot:
            return
        if saved or m:
            text = saved["content"] if saved else m.content
            files = saved["files"] if saved else ", ".join(a.filename for a in m.attachments)
            author = who(m.author) if m else f"<@{saved['user_id']}> `{saved['name']}`\nID `{saved['user_id']}`"
            sent = saved["at"] if saved else int(m.created_at.timestamp())
            by = await self.who_deleted(p.channel_id, saved["user_id"] if saved else m.author.id)
            e = embed("Message deleted", text or "(no text)", c.RED, Written_by=author, Deleted_by=by,
                      Channel=f"<#{p.channel_id}>", Sent=f"<t:{sent}:f>", Files=files)
        else:
            e = embed("Message deleted", "It is from before I started keeping track, or from another bot, so I do not have the text.",
                      c.RED, Deleted_by=await self.who_deleted(p.channel_id, None), Channel=f"<#{p.channel_id}>")
        await self.bot.audit(e)

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self, p):
        if self.bot.home is None or p.guild_id != self.bot.home.id:
            return
        live = {m.id: m for m in p.cached_messages}
        lines, ids = [], sorted(p.message_ids)
        for mid in ids:
            row, m = self.bot.store.message(mid), live.get(mid)
            if row:
                lines.append((row["at"], row["name"], row["user_id"], row["content"], row["files"]))
            elif m:
                lines.append((m.created_at.timestamp(), m.author.name, m.author.id, m.content, ", ".join(a.filename for a in m.attachments)))
        self.bot.store.forget_messages(ids)
        text = "\n".join(f"[{time.strftime('%Y-%m-%d %H:%M', time.gmtime(at))} UTC] {name} ({uid}): {body}"
                         + (f" [files: {files}]" if files else "") for at, name, uid, body, files in lines)
        kw = {"file": text_file(text, "deleted-messages.txt")} if text else {}
        by = await self.who_bulk_deleted(p.channel_id)
        await self.bot.audit(embed("Messages deleted in bulk", color=c.RED, Deleted_by=by, Channel=f"<#{p.channel_id}>",
                                   Total=str(len(ids)), Saved_in_file=str(len(lines))), **kw)

    @commands.Cog.listener()
    async def on_raw_message_edit(self, p):
        if self.bot.home is None or p.guild_id != self.bot.home.id:
            return
        m = p.message
        if m.author.bot or m.webhook_id:
            return
        saved = self.bot.store.message(p.message_id)
        old = saved["content"] if saved else p.cached_message.content if p.cached_message else None
        old_files = saved["files"] if saved else None
        files = ", ".join(a.filename for a in m.attachments)
        if old is None:
            # Link previews and pins also count as edits, so only log a real one that just happened
            if not m.edited_at or (discord.utils.utcnow() - m.edited_at).total_seconds() > 60:
                return
        elif old == m.content and (old_files is None or old_files == files):
            return
        self.bot.store.keep_message(m)
        fields = {"Author": who(m.author), "Channel": m.channel.mention, "Message": f"[Jump to it]({m.jump_url})"}
        if old_files is not None and old_files != files:
            fields["Files"] = f"{old_files or 'none'} → {files or 'none'}"
        kw = {}
        if old is None:
            text = f"**Before**\nIt is from before I started keeping track.\n\n**After**\n{cut(m.content, 3500) or '(no text)'}"
        else:
            before, after = highlight(old, m.content)
            text = (f"**Before**\n{cut(before, 1850) or '(no text)'}\n\n**After**\n{cut(after, 1850) or '(no text)'}"
                    + (f"\n\n{LEGEND}" if "~~" in before or "__**" in after else ""))
            if len(before) > 1850 or len(after) > 1850:
                kw["file"] = text_file(f"BEFORE\n{old}\n\nAFTER\n{m.content}", "full-edit.txt")
        await self.bot.audit(embed("Message edited", text, c.BLUE, **fields), **kw)

    # ---- members and profiles

    @commands.Cog.listener()
    async def on_member_update(self, before, after):
        # Names, roles and timeouts come from the audit log, which also says who did it
        if not self.ours(after.guild):
            return
        if before.pending and not after.pending:
            await self.bot.audit(embed("Member accepted the rules", color=c.GREEN, Member=who(after)))
        if before.premium_since != after.premium_since:
            await self.bot.audit(embed("Started boosting" if after.premium_since else "Stopped boosting", color=c.BLUE, Member=who(after)))
        if before.guild_avatar != after.guild_avatar:
            await self.picture("Server picture changed", after, before.guild_avatar, after.guild_avatar)

    @commands.Cog.listener()
    async def on_user_update(self, before, after):
        if self.bot.home is None or self.bot.home.get_member(after.id) is None or after.bot:
            return
        esc = discord.utils.escape_markdown
        lines = [f"**{label}:** {esc(str(x or 'none'))} → {esc(str(y or 'none'))}" for label, x, y in (
            ("Username", before.name, after.name), ("Display name", before.global_name, after.global_name)) if x != y]
        if lines:
            await self.bot.audit(embed("Member changed their name", "\n".join(lines), c.BLUE, Member=who(after)))
        if before.avatar != after.avatar:
            await self.picture("Profile picture changed", after, before.avatar, after.avatar)

    async def picture(self, title, user, old, new):
        e = embed(title, color=c.BLUE, Member=who(user), Before=f"[Old picture]({old.url})" if old else "none",
                  After=f"[New picture]({new.url})" if new else "none")
        e.set_thumbnail(url=(new or user.display_avatar).url)
        await self.bot.audit(e)

    # ---- invites

    async def read_invites(self):
        """Uses per invite. Needs the Manage Server permission; without it this is skipped."""
        guild = self.bot.home
        if guild is None or not guild.me.guild_permissions.manage_guild:
            return None
        try:
            return {x.code: (x.uses or 0, x.inviter) for x in await guild.invites()}
        except discord.HTTPException:
            return None

    async def invite_used(self):
        old, new = self.invites, await self.read_invites()
        self.invites = new
        if old is None or new is None:
            return None
        used = [code for code, (uses, _) in new.items() if uses > old.get(code, (0, None))[0]]
        if len(used) != 1:
            return "Not sure which one"
        by = new[used[0]][1]
        return f"`{used[0]}`" + (f" made by {by.mention}" if by else "")

    @commands.Cog.listener()
    async def on_invite_create(self, invite):
        if self.invites is not None and self.ours(invite.guild):
            self.invites[invite.code] = (invite.uses or 0, invite.inviter)

    # ---- voice

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if not self.ours(member.guild):
            return
        if before.channel != after.channel:
            if before.channel is None:
                title, color, place = "Joined voice", c.GREEN, after.channel.mention
            elif after.channel is None:
                title, color, place = "Left voice", c.GRAY, before.channel.mention
            else:
                title, color, place = "Switched voice channel", c.BLUE, f"{before.channel.mention} → {after.channel.mention}"
            await self.bot.audit(embed(title, color=color, Member=who(member), Channel=place))
        elif after.channel:
            for attr, started, stopped in (("self_stream", "started sharing their screen", "stopped sharing their screen"),
                                           ("self_video", "turned their camera on", "turned their camera off"),
                                           ("self_mute", "muted themselves", "unmuted themselves"),
                                           ("self_deaf", "deafened themselves", "undeafened themselves")):
                if getattr(before, attr) != getattr(after, attr):
                    self.small(f"🔊 {member.mention} {started if getattr(after, attr) else stopped} in {after.channel.mention}")

    # ---- reactions and other small things, posted together so they do not bury the rest

    def small(self, line):
        self.batch.append(f"<t:{int(time.time())}:T> {line}")

    def reaction(self, p, word):
        if self.bot.home is None or p.guild_id != self.bot.home.id or (p.member and p.member.bot):
            return
        link = f"https://discord.com/channels/{p.guild_id}/{p.channel_id}/{p.message_id}"
        self.small(f"{p.emoji} <@{p.user_id}> {word} [a message]({link}) in <#{p.channel_id}>")

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, p):
        self.reaction(p, "reacted to")

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, p):
        self.reaction(p, "took back a reaction to")

    @commands.Cog.listener()
    async def on_raw_reaction_clear(self, p):
        if self.bot.home is not None and p.guild_id == self.bot.home.id:
            link = f"https://discord.com/channels/{p.guild_id}/{p.channel_id}/{p.message_id}"
            await self.bot.audit(embed("All reactions cleared", f"[Jump to message]({link})", c.AMBER, Channel=f"<#{p.channel_id}>"))

    @tasks.loop(seconds=60)
    async def flush(self):
        lines, self.batch = self.batch, []
        page = ""
        for line in lines + [None]:
            if line is None or len(page) + len(line) > 3900:
                if page:
                    await self.bot.audit(embed("Reactions and voice activity", page, c.GRAY))
                page = ""
            if line is not None:
                page += line + "\n"

    # ---- staff commands that do not log themselves

    @commands.Cog.listener()
    async def on_app_command_completion(self, i, command):
        if not self.ours(i.guild) or command.qualified_name not in LOG_USE_OF:
            return
        picked = ", ".join(f"{k}: {nice(v)}" for k, v in vars(i.namespace).items() if v is not None)
        await self.bot.audit(embed(f"Used /{command.qualified_name}", color=c.GRAY, By=who(i.user),
                                   Channel=i.channel.mention, With=picked))


async def setup(bot):
    await bot.add_cog(Logs(bot))
