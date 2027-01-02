"""Settings for the Evergreen Mesh bot. Nothing secret goes in this file."""

# Who can use staff commands
ADMIN_ROLE = 1345237875977097248
MOD_LEAD_ROLE = 1525001508893229166
MOD_ROLE = 1345977396440076339
STAFF_ROLES = (ADMIN_ROLE, MOD_LEAD_ROLE, MOD_ROLE)

# Where things go
MOD_LOG_CHANNEL = 1345205923605643304      # every action and audit log entry
MOD_BOT_CHANNEL = 1526828300268212285      # alerts that need a mod's attention
ALERT_ROLE_NAME = "Moderation Alerts"       # made by the bot. Staff give it to themselves to be pinged
MODS_CHANNEL_NAMES = ("mods", "modchat", "modschat")   # where the button for it goes, without emoji or dashes
TRANSCRIPT_CHANNEL = 1447385687702638692   # closed tickets
SUPPORT_CHANNEL = 1432905828758978764      # the "open a ticket" message
TICKET_CATEGORY = 1488384030301749300      # "Support Tickets", where new tickets are made
ANNOUNCE_CHANNEL = 1345218183627542548     # /announce

# Private messages to the bot. Each conversation gets its own staff channel in this category.
DM_CATEGORY = 1525333130633019505
DM_PER_MINUTE = 10                         # ignore anyone sending more than this

# Anything posted here becomes a suggestion with Accept and Reject buttons for staff
SUGGESTION_CHANNEL = 1587988261874442290

# The trap channel for spam bots. Anyone who posts there is kicked, except staff.
HONEYPOT_CHANNEL = 1580671413642076323
HONEYPOT_CLEAN_MINUTES = 60                # also delete what they posted elsewhere in this long
HONEYPOT_START = 2                         # kicks the old honeypot bot had already counted

# Join and leave messages. None = the server's own system messages channel.
JOIN_LEAVE_CHANNEL = None

# Logging
KEEP_MESSAGES_DAYS = 14   # how long the bot remembers message text, so it can show what was edited or deleted

# Automatic warnings
SPAM_MESSAGES = 6         # this many messages...
SPAM_SECONDS = 6          # ...within this many seconds
REPEAT_MESSAGES = 4       # the same message this many times...
REPEAT_SECONDS = 30       # ...within this many seconds
MASS_PING_COUNT = 5       # this many different people or roles in one message
AUTO_WARN_COOLDOWN = 20   # one burst of spam = one warning
ALERT_AFTER = 3           # tell the mods after this many automatic warnings in an hour

# The bylaws. The bot removes other servers' invites and scam links by itself, and only asks mods to look at the rest.
# Partner servers. Any invite that leads to one of these is fine to post anywhere, whoever made the link.
ALLOWED_SERVERS = (
    1505260592649338981,  # Mesh America
)
PROMO_CHANNEL_NAME = "buy-sell-trade-promo"   # invites and ads are fine in here
REPORT_COOLDOWN = 10      # minutes before the same person is reported again for the same thing
SCAM_LIST = "https://raw.githubusercontent.com/Discord-AntiScam/scam-links/main/list.json"

# Arguments. Angry words, shouting and !!! add up, and at least two people have to be at it.
ARGUMENT_MINUTES = 5      # how far back to look
ARGUMENT_POINTS = 7       # lower = more alerts, higher = fewer
ARGUMENT_SLOW_SECONDS = 120   # slow mode while staff review
ARGUMENT_QUIET = 20       # minutes before the same channel can set off a new alert

# Tickets
MAX_OPEN_TICKETS = 2      # per person

# The node counter at the top of the channel list. It is made the first time the bot starts.
STATS_URL = "https://analyzer.evergreenmesh.com/api/stats"
# One emoji for each number in its name. A type with none heard is left out.
COUNTER_ICONS = {"repeaters": "📡", "companions": "📱", "observers": "👀"}
STATUS_SECONDS = 30       # how often the bot's status switches to the next number
COUNTER_MINUTES = 10      # Discord only allows 2 renames every 10 minutes, so do not go below 6

# Alerts when observers or repeaters go quiet
WATCH_CHANNEL = 1588813948033958019   # where they are posted
ANALYZER = "https://analyzer.evergreenmesh.com"
LIST_MINUTES = 10         # how often the /observers list updates itself
OBSERVER_MINUTES = 30     # an observer that has sent nothing for this long is offline
REPEATER_HOURS = 96       # repeaters only advertise every 47 hours by default, so this allows for one missed advert
REPEATER_KNOWN_HOURS = 24 # ignore repeaters that were only around for less than this, like ones passing through

INVITE = "https://discord.gg/PArja8BFaH"    # sent to people when they are unbanned
WEBSITE = "https://evergreenmesh.com"
LOGO = "https://evergreenmesh.com/assets/EvergreenMeshLogo.png"

GREEN, AMBER, RED, BLUE, GRAY = 0x34D399, 0xF59E0B, 0xEF4444, 0x3B82F6, 0x64748B
