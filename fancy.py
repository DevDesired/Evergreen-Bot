"""Makes text typed into a bot form look the way it would in a normal Discord message.

Discord's own app turns :emoji:, #channel and @role into the real thing as you type. It does not do
that inside bot forms, so this does it. Bold, lists, headings and links already work by themselves.
"""
import re

import emoji

CODE = re.compile(r"(```.*?```|`[^`\n]+`)", re.S)
SHORTCODE = re.compile(r"(?<![\w<]):([A-Za-z0-9_+\-]{2,40}):(?!\d)")
CHANNEL = re.compile(r"(?<![\w/<&#?=.])#([^\s#<>()\[\]]+)")
ONLY_PING = re.compile(r"^[ \t]*\|*[ \t]*@(?:everyone|here)[ \t]*\|*[ \t]*$\n?", re.M)


def emojis(text, guild):
    own = {x.name.lower(): str(x) for x in guild.emojis}

    def swap(m):
        name = m.group(1)
        if name.lower() in own:
            return own[name.lower()]
        out = emoji.emojize(f":{name.lower()}:", language="alias")
        return m.group(0) if out == f":{name.lower()}:" else out
    return SHORTCODE.sub(swap, text)


def mentions(text, guild):
    channels = {x.name.lower(): x.mention for x in guild.channels}

    def channel(m):
        name = m.group(1)
        for end in range(len(name), 0, -1):
            if name[:end].lower() in channels:
                return channels[name[:end].lower()] + name[end:]
            if name[end - 1].isalnum():
                break           # only trim punctuation from the end
        return m.group(0)
    text = CHANNEL.sub(channel, text)

    roles = {r.name.lower(): r.mention for r in guild.roles if not r.is_default()}
    if roles:
        names = "|".join(re.escape(n) for n in sorted(roles, key=len, reverse=True))
        text = re.sub(rf"(?<![\w<])@({names})(?!\w)", lambda m: roles[m.group(1).lower()], text, flags=re.I)
    return text


def body_text(text, guild):
    text = ONLY_PING.sub("", text.replace("\r\n", "\n"))
    parts = CODE.split(text)        # every second part is code, which is left alone
    parts[::2] = [mentions(emojis(p, guild), guild) for p in parts[::2]]
    return "".join(parts).strip()


def title_text(text, guild):
    """Titles are already big and bold, and do not support headings or mentions."""
    text = re.sub(r"^\s*#{1,3}\s+", "", text)
    text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text)
    return emojis(text, guild).strip()
