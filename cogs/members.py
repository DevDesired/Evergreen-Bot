"""Join and leave messages."""
import discord
from discord.ext import commands

import config as c
from util import embed, who


class Members(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.turned_away = set()

    def channel_id(self, guild):
        if c.JOIN_LEAVE_CHANNEL:
            return c.JOIN_LEAVE_CHANNEL
        return guild.system_channel.id if guild.system_channel else None

    @commands.Cog.listener()
    async def on_member_join(self, member):
        if member.guild != self.bot.home:
            return
        if self.bot.store.get("raid") and not member.bot:
            self.turned_away.add(member.id)
            await self.bot.get_cog("Moderation").turn_away(member)
            return
        logs = self.bot.get_cog("Logs")
        invite = await logs.invite_used() if logs and not member.bot else None
        new = (discord.utils.utcnow() - member.created_at).days < 7
        past = len(self.bot.store.cases_for(member.id))
        await self.bot.audit(embed("Member joined", color=c.AMBER if new or past else c.GREEN, Member=who(member),
                                   Account_made=discord.utils.format_dt(member.created_at, "R") + (" ⚠️ new account" if new else ""),
                                   Invite=invite, On_record=f"{past} past cases, see /history" if past else ""))
        target = self.channel_id(member.guild)
        if member.bot or target is None:
            return
        e = embed("🌲 Welcome to Evergreen Mesh!",
                  f"Hey {member.mention}, glad you are here. You are member **{member.guild.member_count}**.\n\n"
                  f"**New to MeshCore?** Start with the [Getting Started guide]({c.WEBSITE}/getting-started.html).\n"
                  f"**Need a hand?** Open a ticket in <#{c.SUPPORT_CHANNEL}>.")
        e.set_thumbnail(url=member.display_avatar.url)
        await self.bot.post(target, e, content=member.mention, allowed_mentions=discord.AllowedMentions(users=[member]))

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        if member.guild != self.bot.home:
            return
        if member.id in self.turned_away:
            self.turned_away.discard(member.id)
            return
        roles = " ".join(r.mention for r in member.roles if not r.is_default())
        await self.bot.audit(embed("Member left", color=c.GRAY, Member=who(member), Roles=roles,
                                   Joined=discord.utils.format_dt(member.joined_at, "R") if member.joined_at else ""))
        target = self.channel_id(member.guild)
        if not member.bot and target is not None:
            name = discord.utils.escape_markdown(member.display_name)
            await self.bot.post(target, embed("Goodbye", f"**{name}** left the server.", c.GRAY))


async def setup(bot):
    await bot.add_cog(Members(bot))
