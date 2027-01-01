"""Settings for the Evergreen Mesh bot. Nothing secret goes in this file."""

# Who can use staff commands
ADMIN_ROLE = 1345237875977097248
MOD_LEAD_ROLE = 1525001508893229166
MOD_ROLE = 1345977396440076339
STAFF_ROLES = (ADMIN_ROLE, MOD_LEAD_ROLE, MOD_ROLE)

# Where things go
MOD_LOG_CHANNEL = 1345205923605643304      # every action and audit log entry
MOD_BOT_CHANNEL = 1526828300268212285      # alerts that need a mod's attention
TRANSCRIPT_CHANNEL = 1447385687702638692   # closed tickets
SUPPORT_CHANNEL = 1432905828758978764      # the "open a ticket" message
TICKET_CATEGORY = 1488384030301749300      # "Support Tickets", where new tickets are made
ANNOUNCE_CHANNEL = 1345218183627542548     # /announce

# Join and leave messages. None = the server's own system messages channel.
JOIN_LEAVE_CHANNEL = None

# Automatic warnings
SPAM_MESSAGES = 6         # this many messages...
SPAM_SECONDS = 6          # ...within this many seconds
REPEAT_MESSAGES = 4       # the same message this many times...
REPEAT_SECONDS = 30       # ...within this many seconds
MASS_PING_COUNT = 5       # this many different people or roles in one message
AUTO_WARN_COOLDOWN = 20   # one burst of spam = one warning
ALERT_AFTER = 3           # tell the mods after this many automatic warnings in an hour

# Tickets
MAX_OPEN_TICKETS = 2      # per person

# The node counter at the top of the channel list. It is made the first time the bot starts.
STATS_URL = "https://analyzer.evergreenmesh.com/api/stats"
COUNTER_NAME = "🌲 Active Nodes: {count}"
COUNTER_MINUTES = 10      # Discord only allows 2 renames every 10 minutes, so do not go below 6

WEBSITE = "https://evergreenmesh.com"
LOGO = "https://evergreenmesh.com/assets/EvergreenMeshLogo.png"

GREEN, AMBER, RED, BLUE, GRAY = 0x34D399, 0xF59E0B, 0xEF4444, 0x3B82F6, 0x64748B
