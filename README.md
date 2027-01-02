# Evergreen Mesh bot

Discord bot for the Evergreen Mesh server: tickets, moderation, automatic spam warnings,
a honeypot channel,
join and leave messages, audit logging, announcements a live node counter and analyzer
numbers in the bot's status.

**Install or update:** `bash setup.sh`

The bot token is typed in on the server and saved in `.env`, which is never uploaded to GitHub.
Role IDs, channel IDs and spam limits are in `config.py`.

| Command | Who | What it does |
| --- | --- | --- |
| `/warn` `/timeout` `/untimeout` `/mute` `/unmute` `/kick` `/ban` `/unban` | Staff | Act on a member. They get a DM with the reason, but never who did it (no DM for unban) |
| `/history` `/note` `/removecase` | Staff | See and manage someone's record |
| `/slowdown` `/purge` `/lock` `/unlock` | Staff | Manage a channel. `/slowdown` is 2 minutes unless you set it |
| `/raid enable` `/raid disable` `/raid status` | Staff | Kick everyone who joins until it is turned off |
| `/ticket add` `/ticket remove` `/ticket close` `/ticket panel` | Staff | Manage tickets |
| `/dm reply` `/dm close` `/dm block` `/dm unblock` | Staff | Answer people who message the bot. They see the reply as coming from the team |
| `/regions` | Everyone | Explains MeshCore regions, with links to the website |
| `/announce` | Admin | Post in the announcements channel, with a preview first |

Banned members can appeal with the button in their ban DM. Appeals show up in the mod bot channel with Approve and
Deny buttons.

The mod log records message edits (with the changed words marked), deletes and who did them, members, names,
roles, channels and their permissions, voice, reactions, invites, server settings and every staff action.
Message text is kept on the server for 14 days so edits and deletes can be shown (`KEEP_MESSAGES_DAYS`).

Staff means the Admin, Mod Lead and Mod roles.
