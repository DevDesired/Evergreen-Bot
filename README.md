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
| `/warn` `/timeout` `/untimeout` `/mute` `/unmute` `/kick` `/ban` `/unban` | Staff | Act on a member. They get a DM with the reason, but never who did it |
| `/history` `/note` `/removecase` | Staff | See and manage someone's record |
| `/slowdown` `/purge` `/lock` `/unlock` | Staff | Manage a channel. `/slowdown` is 2 minutes unless you set it |
| `/raid enable` `/raid disable` `/raid status` | Staff | Kick everyone who joins until it is turned off |
| `/ticket add` `/ticket remove` `/ticket close` `/ticket panel` | Staff | Manage tickets |
| `/dm reply` `/dm close` `/dm block` `/dm unblock` | Staff | Answer people who message the bot. They see the reply as coming from the team |
| `/regions` | Everyone | Explains MeshCore regions, with links to the website |
| `/dm send` | Admin | Message any member from the team. If they reply, it opens a staff channel |
| `/observers` | Admin | Post a list of who is feeding the analyzer in the observer status channel. It updates itself every 10 minutes, and anyone can page through it or search it privately |
| `/announce` | Admin | Post in the announcements channel, with a preview first |

**Suggestions:** anything posted in the suggestions channel becomes a card people can vote on, with Accept and Reject buttons that only admins can use.
Either one sends the person a DM with the outcome. If a new one uses much the same words as one that is waiting or accepted,
the person is pointed to that one instead, with a button to post theirs anyway.

**By-laws:** the bot removes slurs (through Discord's own AutoMod), known scam links and invites to other servers, and gives a warning.
Possible threats, private information, harassment, adult content, politics and advertising are only reported to mods, with Warn, Timeout,
Delete and Dismiss buttons. It also reports arguments as they heat up, with a button that slows the channel while staff review. Word lists are
in `rules.py`, and the limits are in `config.py`.

**Moderation Alerts role:** the bot makes this role and posts a button for it in #mods. Staff who turn it on are pinged for reports,
arguments, scam links and anything the bot could not handle.

**Offline alerts:** the bot posts when an observer has sent nothing for 30 minutes, when a repeater has not been heard for
4 days, when they come back, and when the analyzer itself stops answering. The channel and times are in `config.py`.

**Ban appeals** happen in DMs. Discord blocks messages between a bot and someone it shares no server with, unless that
person adds the bot to their own account. The ban DM has a button for that and a form to fill out. This needs **User
Install** turned on (Installation page) and **Public Bot** turned on (Bot page) at discord.com/developers.

The mod log records message edits (with the changed words marked), deletes and who did them, members, names,
roles, channels and their permissions, voice, reactions, invites, server settings and every staff action.
Message text is kept on the server for 14 days so edits and deletes can be shown (`KEEP_MESSAGES_DAYS`).

Staff means the Admin, Mod Lead and Mod roles.
