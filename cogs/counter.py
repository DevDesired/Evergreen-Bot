"""Live analyzer numbers: the voice channel at the top of the list, and the bot's status."""
import asyncio
import logging

import aiohttp
import discord
from discord.ext import commands, tasks

import config as c
from util import embed

log = logging.getLogger("evergreen.counter")


class Counter(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.stats = None       # last good answer from the analyzer
        self.turn = 0

    def cog_unload(self):
        self.refresh.cancel()
        self.presence.cancel()

    @commands.Cog.listener()
    async def on_home_ready(self, guild):
        if not self.refresh.is_running():
            self.refresh.start()
        if not self.presence.is_running():
            self.presence.start()

    @staticmethod
    def channel_name(stats):
        """Like '📡 278 📱 28 💬 23'."""
        numbers = {**(stats.get("counts") or {}), "observers": stats.get("totalObservers")}
        parts = [f"{icon} {numbers[kind]:,}" for kind, icon in c.COUNTER_ICONS.items()
                 if isinstance(numbers.get(kind), int) and numbers[kind] > 0]
        return " ".join(parts) or f"🌲 {stats['totalNodes']:,} nodes"

    async def fetch(self):
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as web:
                async with web.get(c.STATS_URL) as res:
                    res.raise_for_status()
                    stats = await res.json()
                    if not isinstance(stats["totalNodes"], int) or stats["totalNodes"] < 0:
                        return None
                    self.stats = stats
                    return stats
        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, TypeError, ValueError) as err:
            log.warning("Could not read the node count: %s", err)
            return None

    @tasks.loop(minutes=c.COUNTER_MINUTES)
    async def refresh(self):
        stats = await self.fetch()
        if stats is None:
            return      # keep showing the last numbers
        name = self.channel_name(stats)
        guild = self.bot.home
        try:
            channel = guild.get_channel(self.bot.store.get("counter") or 0)
            if channel is None:
                channel = await guild.create_voice_channel(
                    name, position=0, reason="Live node counter", overwrites={
                        guild.default_role: discord.PermissionOverwrite(view_channel=True, connect=False),
                        guild.me: discord.PermissionOverwrite(view_channel=True, connect=True, manage_channels=True)})
                self.bot.store.set("counter", channel.id)
            elif channel.name != name:
                await channel.edit(name=name, reason="Live node counter")
        except discord.HTTPException as err:
            log.warning("Could not update the node counter: %s", err)
            if not self.bot.store.get("counter_problem"):
                self.bot.store.set("counter_problem", True)
                await self.bot.alert(embed("I could not update the node counter", str(err), c.RED))
        else:
            self.bot.store.set("counter_problem", False)

    def lines(self):
        """What the status rotates through. Anything that is zero is left out."""
        s = self.stats or {}
        kinds = s.get("counts") or {}

        def say(n, one, many):
            return f"{n:,} {one if n == 1 else many}" if isinstance(n, int) and n > 0 else None
        out = [say(kinds.get("repeaters"), "repeater", "repeaters"),
               say(kinds.get("companions"), "companion", "companions"),
               say(kinds.get("rooms"), "room server", "room servers"),
               say(kinds.get("sensors"), "sensor", "sensors"),
               say(s.get("totalNodes"), "active node", "active nodes"),
               say(s.get("totalObservers"), "observer feeding us", "observers feeding us"),
               say(s.get("packetsLastHour"), "packet this hour", "packets this hour")]
        return [x for x in out if x] or ["the mesh"]

    @tasks.loop(seconds=c.STATUS_SECONDS)
    async def presence(self):
        lines = self.lines()
        if self.turn and self.turn % len(lines) == 0:
            await self.fetch()      # new numbers each time around
            lines = self.lines()
        text = lines[self.turn % len(lines)]
        self.turn += 1
        try:
            await self.bot.change_presence(activity=discord.Activity(type=discord.ActivityType.watching, name=text))
        except Exception as err:    # reconnecting; try again next time
            log.warning("Could not update the status: %s", err)


async def setup(bot):
    await bot.add_cog(Counter(bot))
