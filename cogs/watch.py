"""Posts when an observer or repeater goes offline, and when it comes back."""
import asyncio
import logging
import time
from datetime import datetime

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

import config as c
from util import admin_only, cut, embed, reply, say_duration, who

log = logging.getLogger("evergreen.watch")
CHECK_MINUTES = 2
REPEATERS_EVERY = 15        # look at repeaters on every 15th check, so twice an hour
FAILS = 5                   # this many failed checks in a row means the analyzer is down
SHOW = 20                   # names in one message


def stamp(text):
    try:
        return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp())
    except (AttributeError, ValueError):
        return 0


def label(text):
    """Names are typed by strangers, so they must not be able to add formatting or links."""
    text = discord.utils.escape_markdown(cut(" ".join(str(text or "").split()), 60)) or "Unnamed"
    return text.replace("[", "(").replace("]", ")")


class Watch(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.round = 0
        self.fails = 0
        self.wait_until = 0     # do not judge observers until they have had time to reconnect

    def cog_unload(self):
        self.look.cancel()

    @commands.Cog.listener()
    async def on_home_ready(self, guild):
        if not self.look.is_running():
            self.look.start()

    async def ask(self, path, key):
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as web:
            async with web.get(c.ANALYZER + path) as res:
                res.raise_for_status()
                return list((await res.json())[key])

    @tasks.loop(minutes=CHECK_MINUTES)
    async def look(self):
        try:
            await self.check(int(time.time()))
        except Exception:       # one bad check must not stop the next ones
            log.exception("Offline check failed")

    async def check(self, now):
        try:
            observers = await self.ask("/api/observers", "observers")
        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, TypeError, ValueError) as err:
            log.warning("Could not read the observers: %s", err)
            self.fails += 1
            if self.fails >= FAILS and not self.bot.store.get("analyzer_down"):
                if await self.say(embed("🔴 The analyzer is not answering", f"{c.ANALYZER} has not answered for about "
                                        f"{FAILS * CHECK_MINUTES} minutes. Offline alerts are paused until it is back.", c.RED)):
                    self.bot.store.set("analyzer_down", now - FAILS * CHECK_MINUTES * 60)
            return
        if self.fails:
            self.wait_until = now + c.OBSERVER_MINUTES * 60
        self.fails = 0
        since = self.bot.store.get("analyzer_down")
        if since:
            self.wait_until = now + c.OBSERVER_MINUTES * 60
            if await self.say(embed("🟢 The analyzer is back", f"It was down for about {self.length(now - since)}.", c.GREEN)):
                self.bot.store.set("analyzer_down", None)

        seen = {str(o["id"]): (label(o.get("name")), stamp(o.get("last_seen")), str(o.get("iata") or "")) for o in observers}
        down = await self.compare("observers", seen, c.OBSERVER_MINUTES * 60, now, self.observer_alert, pause=now < self.wait_until)

        if self.round % REPEATERS_EVERY == 0:
            nodes = await self.ask("/api/nodes?role=repeater&limit=5000", "nodes")
            seen = {}
            for n in nodes:
                heard = stamp(n.get("last_heard") or n.get("last_seen"))
                if n.get("role") == "repeater" and heard - stamp(n.get("first_seen")) >= c.REPEATER_KNOWN_HOURS * 3600:
                    seen[str(n["public_key"])] = (label(n.get("name")), heard, "")
            lately = [t for t in down.values() if now - t < 7 * 86400]      # not ones that left for good
            await self.compare("repeaters", seen, c.REPEATER_HOURS * 3600, now, lambda *a: self.repeater_alert(*a, lately))
        self.round += 1

    async def compare(self, kind, seen, limit, now, alert, pause=False):
        """Work out what changed since last time, post it, and remember it. Returns what is offline."""
        name = f"offline_{kind}"
        old = self.bot.store.get(name)
        quiet = {k: v[1] for k, v in seen.items() if now - v[1] > limit}
        if old is None:
            # The first time, only take note. Otherwise everything that is already off would be announced at once.
            self.bot.store.set(name, quiet)
            return quiet
        gone = [] if pause else [k for k in quiet if k not in old]
        back = [k for k in old if k in seen and k not in quiet]
        state = {k: t for k, t in old.items() if k in seen}     # forget ones the analyzer has dropped
        if gone and await self.say(alert(gone, seen, None, now)):
            state.update({k: quiet[k] for k in gone})
        if back and await self.say(alert(back, seen, old, now)):
            for k in back:
                state.pop(k, None)
        if state != old:
            self.bot.store.set(name, state)
        return state

    def observer_alert(self, keys, seen, old, now):
        def line(k):
            name, heard, area = seen[k]
            area = f" ({label(area)})" if area else ""
            if old is None:
                return f"**{name}**{area}, last heard <t:{heard}:R>"
            return f"**{name}**{area}, was offline for about {self.length(now - old[k])}"
        many = len(keys) > 1
        if old is not None:
            title = f"🟢 {len(keys)} observers are back" if many else "🟢 Observer back online"
            return embed(title, self.listed(keys, line), c.GREEN)
        text = self.listed(keys, line)
        if many and not any(now - v[1] <= c.OBSERVER_MINUTES * 60 for v in seen.values()):
            text += "\n\n**Nobody is feeding the analyzer right now.** The problem is probably on our server, not theirs."
        e = embed(f"🔴 {len(keys)} observers went offline" if many else "🔴 Observer went offline", text, c.RED)
        e.add_field(name="See them all", value=f"[Observers page]({c.ANALYZER}/#/observers)")
        return e

    def repeater_alert(self, keys, seen, old, now, down):
        def line(k):
            name, heard, _ = seen[k]
            link = f"**[{name}]({c.ANALYZER}/#/nodes/{k})**"
            return f"{link}, last heard <t:{heard}:R>" if old is None else f"{link}, was quiet for about {self.length(now - old[k])}"
        many = len(keys) > 1
        if old is not None:
            return embed(f"🟢 {len(keys)} repeaters are back" if many else "🟢 Repeater back online", self.listed(keys, line), c.GREEN)
        text = self.listed(keys, line)
        if down:
            text += "\n\nSome observers are offline too, so these may be fine and just have nobody nearby listening."
        days = self.length(c.REPEATER_HOURS * 3600)
        return embed(f"🟠 {len(keys)} repeaters not heard in {days}" if many else f"🟠 Repeater not heard in {days}", text, c.AMBER)

    @staticmethod
    def listed(keys, line, show=SHOW):
        rows, size = [], 0
        for k in keys[:show]:
            row = line(k)
            size += len(row) + 1
            if size > 3600:
                break
            rows.append(row)
        if len(keys) > len(rows):
            rows.append(f"...and {len(keys) - len(rows)} more")
        return "\n".join(rows)

    @staticmethod
    def length(seconds):
        """A rough length of time, like '3 hours'."""
        for size in (86400, 3600, 60):
            if seconds >= size:
                return say_duration(seconds // size * size)
        return "a minute"

    @app_commands.command(description="Post a fresh list of online observers in the observer status channel.")
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.guild_only()
    @admin_only()
    async def observers(self, i: discord.Interaction):
        await i.response.defer(ephemeral=True, thinking=True)
        try:
            found = await self.ask("/api/observers", "observers")
        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, TypeError, ValueError):
            return await reply(i, embed("Could not do that", "The analyzer is not answering right now. Try again in a minute.", c.RED))
        sent = await self.bot.post(c.WATCH_CHANNEL, self.roll_call(found, int(time.time())))
        if sent is None:
            return await reply(i, embed("Could not do that", f"I could not post in <#{c.WATCH_CHANNEL}>. Check my permissions there.", c.RED))
        old = self.bot.store.get("observer_list")
        self.bot.store.set("observer_list", sent.id)
        if old:
            try:        # only keep the newest list
                self.bot.hidden.add(old)
                await sent.channel.get_partial_message(old).delete()
            except discord.HTTPException:
                self.bot.hidden.discard(old)
        await reply(i, embed("Posted", f"[See the list]({sent.jump_url})"))
        await self.bot.audit(embed("Observer list posted", f"[Jump to it]({sent.jump_url})", c.BLUE, By=who(i.user)))

    def roll_call(self, found, now):
        found = sorted(found, key=lambda o: str(o.get("name") or "").lower())
        online = [o for o in found if now - stamp(o.get("last_seen")) <= c.OBSERVER_MINUTES * 60]
        offline = [o for o in found if o not in online]

        def line(o):
            area = f" ({label(o['iata'])})" if o.get("iata") else ""
            if o in offline:
                return f"🔴 **{label(o.get('name'))}**{area}, last heard <t:{stamp(o.get('last_seen'))}:R>"
            return f"🟢 **{label(o.get('name'))}**{area}, {o.get('packetsLastHour') or 0:,} packets this hour"
        text = self.listed(online + offline, line, 100) or "Nobody is feeding the analyzer right now."
        e = embed(f"👀 Observers online: {len(online)}", text, c.GREEN if online else c.RED)
        if offline:
            e.add_field(name="Offline", value=str(len(offline)))
        e.add_field(name="See more", value=f"[Observers page]({c.ANALYZER}/#/observers)")
        return e

    async def say(self, e):
        return await self.bot.post(c.WATCH_CHANNEL, e) is not None


async def setup(bot):
    await bot.add_cog(Watch(bot))
