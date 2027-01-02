"""Tickets: the message in #support, private ticket channels and transcripts."""
import asyncio
import html
import io
import re

import discord
from discord import app_commands
from discord.ext import commands

import config as c
import util
from util import embed, reply, staff_only, who

# key: (button text, emoji, button color, question, urgent: shown in red)
KINDS = {
    "general": ("General Discord Help", "💬", discord.ButtonStyle.primary, "What do you need help with?", False),
    "monitor": ("Monitor Bot Help", "📡", discord.ButtonStyle.primary, "What is going on with the monitor bot?", False),
    "mod": ("I NEED A MOD", "🚨", discord.ButtonStyle.danger, "What is happening, and who is involved?", True),
    "suggestion": ("Suggestions", "💡", discord.ButtonStyle.success, "What is your idea?", False),
    "website": ("Website", "🌐", discord.ButtonStyle.secondary, "What is wrong, and on which page?", False),
}


def panel_embed():
    e = embed("🎫 Evergreen Mesh Support",
              "Pick a button below to open a private ticket. Only you and our staff can see it.\n\n"
              "💬 **General Discord Help:** roles, channels, or anything about the server\n"
              "📡 **Monitor Bot Help:** questions or problems with the monitor bot\n"
              "🚨 **I NEED A MOD:** something is happening now and you need staff\n"
              "💡 **Suggestions:** ideas for the server or the mesh\n"
              "🌐 **Website:** problems or ideas for evergreenmesh.com or the analyzer")
    e.timestamp = None
    e.set_thumbnail(url=c.LOGO)
    return e


class Panel(discord.ui.View):
    def __init__(self, cog):
        super().__init__(timeout=None)
        for key, (label, emoji, style, _, _) in KINDS.items():
            button = discord.ui.Button(label=label, emoji=emoji, style=style, custom_id=f"ticket:{key}")
            button.callback = self.opener(cog, key)
            self.add_item(button)

    @staticmethod
    def opener(cog, key):
        async def callback(i):
            problem = cog.cannot_open(i.user)
            if problem:
                return await reply(i, embed("Could not open a ticket", problem, c.RED))
            await i.response.send_modal(OpenForm(cog, key))
        return callback


class OpenForm(discord.ui.Modal):
    def __init__(self, cog, key):
        label, _, _, question, _ = KINDS[key]
        super().__init__(title=label, timeout=900)
        self.cog, self.key = cog, key
        self.details = discord.ui.TextInput(label=question, style=discord.TextStyle.paragraph, min_length=3, max_length=1500)
        self.add_item(self.details)

    async def on_submit(self, i):
        await self.cog.open(i, self.key, self.details.value)

    async def on_error(self, i, error):
        await self.cog.bot.tree.on_error(i, error)


class CloseForm(discord.ui.Modal, title="Close this ticket?"):
    reason = discord.ui.TextInput(label="How was it resolved? (optional)", style=discord.TextStyle.paragraph,
                                  required=False, max_length=500)

    def __init__(self, cog):
        super().__init__(timeout=900)
        self.cog = cog

    async def on_submit(self, i):
        await self.cog.close(i, self.reason.value)

    async def on_error(self, i, error):
        await self.cog.bot.tree.on_error(i, error)


class Controls(discord.ui.View):
    def __init__(self, cog):
        super().__init__(timeout=None)
        self.cog = cog

    async def on_error(self, i, error, item):
        await self.cog.bot.tree.on_error(i, error)

    @discord.ui.button(label="Claim", emoji="🙋", style=discord.ButtonStyle.success, custom_id="ticket:claim")
    async def claim(self, i, button):
        await self.cog.claim(i)

    @discord.ui.button(label="Close", emoji="🔒", style=discord.ButtonStyle.danger, custom_id="ticket:close")
    async def close(self, i, button):
        await self.cog.ask_close(i)


class Tickets(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.busy = set()       # people opening a ticket, and channels being closed
        bot.add_view(Panel(self))
        bot.add_view(Controls(self))

    # ---- the message in #support

    @commands.Cog.listener()
    async def on_home_ready(self, guild):
        await self.place_panel()

    async def place_panel(self, fresh=False):
        channel = self.bot.get_channel(c.SUPPORT_CHANNEL)
        if channel is None:
            return False
        saved = self.bot.store.get("panel")
        try:
            if saved:
                old = channel.get_partial_message(saved)
                try:
                    if fresh:
                        await old.delete()
                    else:
                        await old.edit(embed=panel_embed(), view=Panel(self))
                        return True
                except discord.NotFound:
                    pass
            message = await channel.send(embed=panel_embed(), view=Panel(self))
        except discord.HTTPException as err:
            await self.bot.alert(embed("I could not post the ticket message", str(err), c.RED, Channel=channel.mention))
            return False
        self.bot.store.set("panel", message.id)
        return True

    # ---- opening

    def cannot_open(self, user):
        mine = [t for t in self.bot.store.open_tickets(user.id) if self.bot.get_channel(t["channel_id"])]
        if len(mine) >= c.MAX_OPEN_TICKETS:
            return "You already have open tickets: " + ", ".join(f"<#{t['channel_id']}>" for t in mine)
        return None

    async def open(self, i, key, details):
        label, emoji, _, _, urgent = KINDS[key]
        await i.response.defer(ephemeral=True, thinking=True)
        if i.user.id in self.busy:
            return await reply(i, embed("One moment", "Your ticket is already being opened.", c.AMBER))
        self.busy.add(i.user.id)
        try:
            problem = self.cannot_open(i.user)
            if problem:
                return await reply(i, embed("Could not open a ticket", problem, c.RED))
            number = self.bot.store.add_ticket(key, i.user.id)
            see = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True,
                                              attach_files=True, embed_links=True)
            access = {i.guild.default_role: discord.PermissionOverwrite(view_channel=False), i.user: see,
                      i.guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, embed_links=True,
                                                              attach_files=True, read_message_history=True,
                                                              manage_channels=True, manage_messages=True)}
            staff = [r for r in map(i.guild.get_role, c.STAFF_ROLES) if r]
            access.update({r: see for r in staff})
            name = re.sub(r"[^a-z0-9]+", "-", i.user.name.lower()).strip("-")[:40] or "member"
            category = self.bot.get_channel(c.TICKET_CATEGORY)
            if category is None:
                await self.bot.alert(embed("I cannot see the ticket category", "The next ticket was made outside of it. Check "
                                           "that I can view the Support Tickets category.", c.AMBER))
            channel = await i.guild.create_text_channel(
                f"{key}-{number:04d}-{name}", category=category, overwrites=access,
                topic=f"Ticket {number} | {label} | {i.user.id}", reason=f"Ticket {number} for {i.user}")
            self.bot.store.update_ticket(number, channel_id=channel.id)
        finally:
            self.busy.discard(i.user.id)

        e = embed(f"{emoji} Ticket {number} | {label}", details, c.RED if urgent else c.GREEN, Opened_by=who(i.user))
        e.add_field(name="What happens next", inline=False,
                    value="Staff will reply here. Add screenshots or more detail any time. Press Close when you are done.")
        first = await channel.send(
            content=" ".join([i.user.mention] + [r.mention for r in staff]), embed=e, view=Controls(self),
            allowed_mentions=discord.AllowedMentions(users=[i.user], roles=staff))
        try:
            await first.pin()
        except discord.HTTPException:
            pass
        await reply(i, embed("Ticket opened", f"Head over to {channel.mention}."))
        await self.bot.alert(embed(f"{emoji} New ticket | {label}", util.cut(details, 300), c.RED if urgent else c.BLUE,
                                   From=who(i.user), Ticket=channel.mention))
        await self.bot.audit(embed(f"Ticket {number} opened | {label}", util.cut(details, 1000), c.GREEN, By=who(i.user),
                                   Ticket=f"#{channel.name}"))

    # ---- inside a ticket

    async def current(self, i):
        ticket = self.bot.store.ticket_in(i.channel_id)
        if ticket is None:
            await reply(i, embed("Could not do that", "This is not an open ticket.", c.RED))
        return ticket

    async def claim(self, i):
        ticket = await self.current(i)
        if ticket is None:
            return
        if not util.is_staff(i.user):
            return await reply(i, embed("Could not do that", "Only staff can claim tickets.", c.RED))
        if ticket["claimed_by"]:
            return await reply(i, embed("Already claimed", f"<@{ticket['claimed_by']}> has this one.", c.GRAY))
        self.bot.store.update_ticket(ticket["id"], claimed_by=i.user.id)
        await i.response.send_message(embed=embed("Ticket claimed", f"{i.user.mention} is helping with this."))
        await self.bot.audit(embed(f"Ticket {ticket['id']} claimed", color=c.BLUE, By=who(i.user), Ticket=i.channel.mention))

    async def ask_close(self, i):
        ticket = await self.current(i)
        if ticket is None:
            return
        if i.user.id != ticket["user_id"] and not util.is_staff(i.user):
            return await reply(i, embed("Could not do that", "Only staff or the person who opened this can close it.", c.RED))
        await i.response.send_modal(CloseForm(self))

    async def close(self, i, reason):
        ticket = await self.current(i)
        if ticket is None:
            return
        channel = i.channel
        if channel.id in self.busy:
            return await reply(i, embed("One moment", "This ticket is already closing.", c.AMBER))
        self.busy.add(channel.id)
        try:
            await i.response.send_message(embed=embed("Closing this ticket", "Saving a copy for staff first.", c.AMBER))
            messages = [m async for m in channel.history(limit=None, oldest_first=True)]
            page = transcript(f"Ticket {ticket['id']}", messages)
            files, skipped = await self.attachments(messages, 9_000_000 - len(page))
            label = KINDS.get(ticket["kind"], (ticket["kind"],))[0]
            e = embed(f"Ticket {ticket['id']} closed | {label}", color=c.GRAY, Opened_by=f"<@{ticket['user_id']}>",
                      Closed_by=who(i.user), Claimed_by=f"<@{ticket['claimed_by']}>" if ticket["claimed_by"] else "Nobody",
                      Opened=f"<t:{ticket['at']}:f>", Messages=str(len(messages)), Resolution=reason,
                      Files_too_big_to_save=", ".join(skipped))
            saved = await self.bot.post(
                c.TRANSCRIPT_CHANNEL, e, files=[discord.File(io.BytesIO(page), f"ticket-{ticket['id']:04d}.html")] + files)
            if saved is None:
                # Never delete a ticket that was not saved
                await channel.send(embed=embed("Not closed", "I could not save the transcript, so I left this ticket open. "
                                               "Staff: check that I can post files in the transcripts channel.", c.RED))
                return
            self.bot.store.update_ticket(ticket["id"], closed_at=int(discord.utils.utcnow().timestamp()))
            await self.bot.audit(embed(f"Ticket {ticket['id']} closed | {label}", f"[Transcript]({saved.jump_url})", c.GRAY,
                                       Opened_by=f"<@{ticket['user_id']}>", By=who(i.user), Resolution=reason))
            await channel.send(embed=embed("Saved", "This channel will be deleted in 10 seconds.", c.GRAY))
            await asyncio.sleep(10)
            await channel.delete(reason=f"Ticket {ticket['id']} closed by {i.user}")
        finally:
            self.busy.discard(channel.id)

    @staticmethod
    async def attachments(messages, room):
        """Discord links stop working once the channel is gone, so keep real copies where they fit."""
        files, skipped = [], []
        for a in (a for m in messages for a in m.attachments):
            if len(files) >= 9 or a.size > room:
                skipped.append(a.filename)
                continue
            try:
                files.append(await a.to_file())
                room -= a.size
            except discord.HTTPException:
                skipped.append(a.filename)
        return files, skipped

    # ---- commands

    ticket = app_commands.Group(name="ticket", description="Manage the ticket you are in", guild_only=True,
                                default_permissions=discord.Permissions(manage_messages=True))

    @ticket.command(name="add", description="Let someone else into this ticket.")
    @staff_only()
    async def add(self, i: discord.Interaction, member: discord.Member):
        if await self.current(i) is None:
            return
        await i.channel.set_permissions(member, view_channel=True, send_messages=True, read_message_history=True,
                                        attach_files=True, reason=f"Added by {i.user}")
        await i.response.send_message(content=member.mention, embed=embed("Added to ticket", f"{member.mention} can see this now."),
                                      allowed_mentions=discord.AllowedMentions(users=[member]))

    @ticket.command(name="remove", description="Take someone out of this ticket.")
    @staff_only()
    async def remove(self, i: discord.Interaction, member: discord.Member):
        ticket = await self.current(i)
        if ticket is None:
            return
        if member.id == ticket["user_id"] or util.is_staff(member) or member.bot:
            return await reply(i, embed("Could not do that", "You can only remove people who were added.", c.RED))
        await i.channel.set_permissions(member, overwrite=None, reason=f"Removed by {i.user}")
        await i.response.send_message(embed=embed("Removed from ticket", f"{member.mention} can no longer see this."))

    @ticket.command(name="close", description="Save a transcript and close this ticket.")
    @staff_only()
    async def close_cmd(self, i: discord.Interaction):
        await self.ask_close(i)

    @ticket.command(name="panel", description="Post the ticket buttons in #support again.")
    @staff_only()
    async def panel(self, i: discord.Interaction):
        await i.response.defer(ephemeral=True)
        ok = await self.place_panel(fresh=True)
        await reply(i, embed("Done", f"Posted in <#{c.SUPPORT_CHANNEL}>.") if ok
                    else embed("Could not do that", "Check that I can post in the support channel.", c.RED))


def transcript(title, messages):
    """A plain web page with the whole conversation. All user text is escaped."""
    esc = html.escape
    rows = []
    for m in messages:
        body = esc(m.clean_content).replace("\n", "<br>")
        for x in m.embeds:
            bits = [f"<b>{esc(x.title)}</b>" if x.title else "", esc(x.description or "").replace("\n", "<br>")]
            bits += [f"<b>{esc(f.name)}:</b> {esc(f.value)}" for f in x.fields]
            body += '<div class="embed">' + "<br>".join(b for b in bits if b) + "</div>"
        for a in m.attachments:
            body += f'<div class="file">File: {esc(a.filename)}</div>'
        when = m.created_at.strftime("%Y-%m-%d %H:%M UTC")
        rows.append(f'<div class="msg"><b>{esc(m.author.display_name)}</b> <small>{esc(m.author.name)} | {when}</small>'
                    f"<div>{body}</div></div>")
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{esc(title)}</title><style>
body{{font:16px/1.5 system-ui,sans-serif;background:#0b1115;color:#edf4f7;max-width:800px;margin:0 auto;padding:20px}}
h1{{color:#34d399;font-size:1.4rem}}small{{color:#9eb2bd}}.msg{{padding:10px 0;border-top:1px solid #243642;overflow-wrap:anywhere}}
.embed{{border-left:4px solid #34d399;background:#121c22;padding:8px 12px;margin-top:6px}}.file{{color:#9eb2bd}}
</style></head><body><h1>{esc(title)}</h1>{''.join(rows)}</body></html>""".encode()


async def setup(bot):
    await bot.add_cog(Tickets(bot))
