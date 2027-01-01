"""A voice channel at the top of the list that shows how many nodes the analyzer can hear."""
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

    def cog_unload(self):
        self.refresh.cancel()

    @commands.Cog.listener()
    async def on_home_ready(self, guild):
        if not self.refresh.is_running():
            self.refresh.start()

    async def count(self):
        """Nodes heard lately, or None if the analyzer did not answer."""
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as web:
                async with web.get(c.STATS_URL) as res:
                    res.raise_for_status()
                    nodes = (await res.json())["totalNodes"]
                    return nodes if isinstance(nodes, int) and nodes >= 0 else None
        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, TypeError, ValueError) as err:
            log.warning("Could not read the node count: %s", err)
            return None

    @tasks.loop(minutes=c.COUNTER_MINUTES)
    async def refresh(self):
        count = await self.count()
        if count is None:
            return      # keep showing the last number
        name = c.COUNTER_NAME.format(count=f"{count:,}")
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


async def setup(bot):
    await bot.add_cog(Counter(bot))
