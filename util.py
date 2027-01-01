"""Shared helpers."""
import re

import discord
from discord import app_commands

import config as c


class NotAllowed(app_commands.CheckFailure):
    pass


def role_ids(member):
    return {r.id for r in getattr(member, "roles", [])}


def is_staff(member):
    return bool(role_ids(member) & set(c.STAFF_ROLES))


def is_admin(member):
    return c.ADMIN_ROLE in role_ids(member)


def staff_only():
    def check(i):
        if not is_staff(i.user):
            raise NotAllowed("Only mods and admins can use this command.")
        return True
    return app_commands.check(check)


def admin_only():
    def check(i):
        if not is_admin(i.user):
            raise NotAllowed("Only admins can use this command.")
        return True
    return app_commands.check(check)


def cut(text, limit):
    text = str(text or "")
    return text if len(text) <= limit else text[: limit - 3] + "..."


def embed(title, text="", color=c.GREEN, **fields):
    e = discord.Embed(title=cut(title, 256), description=cut(text, 4000) or None, color=color,
                      timestamp=discord.utils.utcnow())
    for name, value in fields.items():
        value = cut(value, 1000)
        if value:
            e.add_field(name=name.replace("_", " "), value=value, inline=len(value) < 60)
    e.set_footer(text="Evergreen Mesh", icon_url=c.LOGO)
    return e


def who(user):
    return f"{user.mention} `{user.name}`\nID `{user.id}`"


UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}


def parse_duration(text):
    """'10m', '2h', '1d 12h' -> seconds. None if it is not a valid length."""
    clean = re.sub(r"\s+", "", text.lower())
    if not re.fullmatch(r"(\d{1,6}[smhdw])+", clean):
        return None
    return sum(int(n) * UNITS[u] for n, u in re.findall(r"(\d+)([smhdw])", clean))


def say_duration(seconds):
    parts = []
    for name, size in (("day", 86400), ("hour", 3600), ("minute", 60), ("second", 1)):
        n, seconds = divmod(seconds, size)
        if n:
            parts.append(f"{n} {name}{'s' if n != 1 else ''}")
    return " ".join(parts) or "0 seconds"


async def reply(i, e, **kw):
    """Answer a command privately, whether or not it was already deferred."""
    if i.response.is_done():
        await i.followup.send(embed=e, ephemeral=True, **kw)
    else:
        await i.response.send_message(embed=e, ephemeral=True, **kw)
