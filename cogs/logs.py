"""Audit logging: what changed, and who did it."""
import io

import discord
from discord.ext import commands

import config as c
from util import cut, embed, who

A = discord.AuditLogAction
# What to log from Discord's own audit log, so actions by people and by other bots both show up
ACTIONS = {
    A.ban: ("Member banned", c.RED), A.unban: ("Member unbanned", c.GREEN), A.kick: ("Member kicked", c.RED),
    A.member_update: ("Member changed", c.BLUE), A.member_role_update: ("Member roles changed", c.BLUE),
    A.member_prune: ("Members pruned", c.RED), A.bot_add: ("Bot added", c.AMBER),
    A.channel_create: ("Channel created", c.GREEN), A.channel_delete: ("Channel deleted", c.RED),
    A.channel_update: ("Channel changed", c.BLUE), A.overwrite_create: ("Channel permissions added", c.BLUE),
    A.overwrite_update: ("Channel permissions changed", c.BLUE), A.overwrite_delete: ("Channel permissions removed", c.BLUE),
    A.role_create: ("Role created", c.GREEN), A.role_delete: ("Role deleted", c.RED), A.role_update: ("Role changed", c.BLUE),
    A.guild_update: ("Server settings changed", c.AMBER), A.webhook_create: ("Webhook created", c.AMBER),
    A.webhook_delete: ("Webhook deleted", c.BLUE), A.invite_create: ("Invite created", c.GRAY),
    A.invite_delete: ("Invite deleted", c.GRAY),
}


def nice(value):
    if value is None or value == "" or value == []:
        return "none"
    if isinstance(value, (list, tuple)):
        return ", ".join(nice(v) for v in value)
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, discord.Permissions):
        return ", ".join(n.replace("_", " ") for n, on in value if on) or "none"
    if hasattr(value, "timestamp"):
        return discord.utils.format_dt(value, "f")
    return getattr(value, "mention", None) or str(value)


def changes(entry):
    """Readable before and after lines."""
    before, after = dict(entry.before), dict(entry.after)
    lines = []
    for key in dict.fromkeys([*before, *after]):
        old, new = before.get(key), after.get(key)
        if isinstance(old, discord.Permissions) and isinstance(new, discord.Permissions):
            a, b = {n for n, on in old if on}, {n for n, on in new if on}
            bits = [f"+{n.replace('_', ' ')}" for n in sorted(b - a)] + [f"-{n.replace('_', ' ')}" for n in sorted(a - b)]
            lines.append(f"**{key}:** {', '.join(bits) or 'no change'}")
        elif entry.action is A.member_role_update:
            lines += [f"Removed {nice(r)}" for r in old or []] + [f"Added {nice(r)}" for r in new or []]
            break
        elif old is None:
            lines.append(f"**{key.replace('_', ' ')}:** {cut(nice(new), 300)}")
        elif new is None and entry.action.category is discord.AuditLogActionCategory.delete:
            lines.append(f"**{key.replace('_', ' ')}:** {cut(nice(old), 300)}")
        else:
            lines.append(f"**{key.replace('_', ' ')}:** {cut(nice(old), 300)} -> {cut(nice(new), 300)}")
    return "\n".join(lines)


class Logs(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def skip(self, guild_id, channel_id):
        return (self.bot.home is None or guild_id != self.bot.home.id
                or channel_id in (c.MOD_LOG_CHANNEL, c.TRANSCRIPT_CHANNEL))

    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entry):
        # Things this bot does are already logged with the real person's name
        if entry.guild != self.bot.home or entry.user_id == self.bot.user.id or entry.action not in ACTIONS:
            return
        title, color = ACTIONS[entry.action]
        target = entry.target
        if entry.action is A.member_update and hasattr(entry.after, "timed_out_until"):
            title, color = ("Member timed out", c.AMBER) if entry.after.timed_out_until else ("Timeout removed", c.GREEN)
        if isinstance(target, (discord.Member, discord.User)):
            shown = who(target)
        elif target is not None:
            shown = getattr(target, "mention", None) or getattr(target, "name", None) or f"ID `{getattr(target, 'id', '?')}`"
        else:
            shown = ""
        await self.bot.audit(embed(title, changes(entry), color, Target=shown,
                                   By=who(entry.user) if entry.user else "Unknown", Reason=entry.reason))

    @commands.Cog.listener()
    async def on_raw_message_delete(self, p):
        if p.message_id in self.bot.hidden:
            self.bot.hidden.discard(p.message_id)
            return
        m = p.cached_message
        if self.skip(p.guild_id, p.channel_id) or (m and m.author.bot):
            return
        e = embed("Message deleted", m.content if m else "It was sent before I started, or too long ago, so I do not have the text.",
                  c.RED, Author=who(m.author) if m else "", Channel=f"<#{p.channel_id}>",
                  Files=", ".join(a.filename for a in m.attachments) if m else "")
        await self.bot.audit(e)

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self, p):
        if self.skip(p.guild_id, p.channel_id):
            return
        known = sorted(p.cached_messages, key=lambda m: m.id)
        text = "\n".join(f"[{m.created_at:%Y-%m-%d %H:%M} UTC] {m.author} ({m.author.id}): {m.content}"
                         + "".join(f" [file: {a.filename}]" for a in m.attachments) for m in known)
        kw = {"file": discord.File(io.BytesIO(text.encode()[:8_000_000]), "deleted-messages.txt")} if text else {}
        await self.bot.audit(embed("Messages deleted in bulk", color=c.RED, Channel=f"<#{p.channel_id}>",
                                   Total=str(len(p.message_ids)), Saved_below=str(len(known))), **kw)

    @commands.Cog.listener()
    async def on_message_edit(self, before, after):
        if (after.guild is None or self.skip(after.guild.id, after.channel.id) or after.author.bot
                or before.content == after.content):
            return
        await self.bot.audit(embed("Message edited", f"[Jump to message]({after.jump_url})", c.BLUE, Author=who(after.author),
                                   Channel=after.channel.mention, Before=before.content or "(no text)",
                                   After=after.content or "(no text)"))


async def setup(bot):
    await bot.add_cog(Logs(bot))
