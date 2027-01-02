"""Small SQLite store: cases, tickets and settings."""
import json
import os
import sqlite3
import time


class Store:
    def __init__(self, path):
        if os.path.dirname(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS cases (
                id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, user_id INTEGER NOT NULL,
                mod_id INTEGER NOT NULL, reason TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
                auto INTEGER NOT NULL DEFAULT 0, removed INTEGER NOT NULL DEFAULT 0, at INTEGER NOT NULL);
            CREATE INDEX IF NOT EXISTS cases_user ON cases (user_id);
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, user_id INTEGER NOT NULL,
                channel_id INTEGER UNIQUE, claimed_by INTEGER, closed_at INTEGER, at INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL, user_id INTEGER NOT NULL, name TEXT NOT NULL,
                content TEXT NOT NULL, files TEXT NOT NULL, at INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS dms (
                user_id INTEGER PRIMARY KEY, channel_id INTEGER UNIQUE NOT NULL, at INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS suggestions (
                id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, text TEXT NOT NULL, message_id INTEGER UNIQUE,
                status TEXT NOT NULL DEFAULT 'waiting', reason TEXT NOT NULL DEFAULT '', at INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS votes (
                suggestion_id INTEGER NOT NULL, user_id INTEGER NOT NULL, up INTEGER NOT NULL, PRIMARY KEY (suggestion_id, user_id));
            CREATE TABLE IF NOT EXISTS reports (
                message_id INTEGER PRIMARY KEY, rule TEXT NOT NULL, user_id INTEGER NOT NULL, channel_id INTEGER NOT NULL,
                target_id INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'open', at INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)
        self.db.commit()

    def run(self, sql, *args):
        with self.db:
            return self.db.execute(sql, args)

    # settings
    def get(self, name, default=None):
        row = self.run("SELECT value FROM settings WHERE name = ?", name).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, name, value):
        self.run("INSERT OR REPLACE INTO settings VALUES (?, ?)", name, json.dumps(value))

    # recent messages, so edits and deletes can be logged even after a restart
    def keep_message(self, m):
        self.run("INSERT OR REPLACE INTO messages VALUES (?,?,?,?,?,?,?)", m.id, m.channel.id, m.author.id, m.author.name,
                 m.content, ", ".join(a.filename for a in m.attachments), int(m.created_at.timestamp()))

    def message(self, message_id):
        return self.run("SELECT * FROM messages WHERE id = ?", message_id).fetchone()

    def messages_from(self, user_id, seconds):
        return self.run("SELECT * FROM messages WHERE user_id = ? AND at > ? ORDER BY at", user_id,
                        int(time.time()) - seconds).fetchall()

    def forget_messages(self, ids):
        with self.db:
            self.db.executemany("DELETE FROM messages WHERE id = ?", [(x,) for x in ids])

    def forget_old_messages(self, days):
        self.run("DELETE FROM messages WHERE at < ?", int(time.time()) - days * 86400)

    # cases
    def add_case(self, kind, user_id, mod_id, reason, detail="", auto=False):
        return self.run(
            "INSERT INTO cases (kind, user_id, mod_id, reason, detail, auto, at) VALUES (?,?,?,?,?,?,?)",
            kind, user_id, mod_id, reason, detail, int(auto), int(time.time())).lastrowid

    def case(self, case_id):
        return self.run("SELECT * FROM cases WHERE id = ?", case_id).fetchone()

    def cases_for(self, user_id):
        return self.run("SELECT * FROM cases WHERE user_id = ? AND removed = 0 ORDER BY id DESC", user_id).fetchall()

    def warning_count(self, user_id):
        return self.run("SELECT COUNT(*) FROM cases WHERE user_id = ? AND kind = 'warn' AND removed = 0",
                        user_id).fetchone()[0]

    def recent_auto_warnings(self, user_id, seconds):
        return self.run("SELECT COUNT(*) FROM cases WHERE user_id = ? AND kind = 'warn' AND auto = 1 AND removed = 0 AND at > ?",
                        user_id, int(time.time()) - seconds).fetchone()[0]

    def remove_case(self, case_id):
        self.run("UPDATE cases SET removed = 1 WHERE id = ?", case_id)

    # suggestions
    def add_suggestion(self, user_id, text):
        return self.run("INSERT INTO suggestions (user_id, text, at) VALUES (?,?,?)", user_id, text, int(time.time())).lastrowid

    def suggestion_on(self, message_id):
        return self.run("SELECT * FROM suggestions WHERE message_id = ?", message_id).fetchone()

    def live_suggestions(self):
        """The ones a new suggestion could be a repeat of. Rejected ones may be suggested again."""
        return self.run("SELECT * FROM suggestions WHERE status IN ('waiting', 'accepted') AND message_id IS NOT NULL ORDER BY id DESC "
                        "LIMIT 500").fetchall()

    def drop_suggestion(self, suggestion_id):
        self.run("DELETE FROM suggestions WHERE id = ?", suggestion_id)

    def update_suggestion(self, suggestion_id, **values):
        cols = ", ".join(f"{k} = ?" for k in values)
        self.run(f"UPDATE suggestions SET {cols} WHERE id = ?", *values.values(), suggestion_id)

    def vote(self, suggestion_id, user_id, up):
        """Each person gets one vote. Pressing the same button again takes it back. Returns their vote now, or None."""
        old = self.run("SELECT up FROM votes WHERE suggestion_id = ? AND user_id = ?", suggestion_id, user_id).fetchone()
        if old and bool(old["up"]) == up:
            self.run("DELETE FROM votes WHERE suggestion_id = ? AND user_id = ?", suggestion_id, user_id)
            return None
        self.run("INSERT OR REPLACE INTO votes VALUES (?,?,?)", suggestion_id, user_id, int(up))
        return up

    def tally(self, suggestion_id):
        row = self.run("SELECT COALESCE(SUM(up), 0), COUNT(*) FROM votes WHERE suggestion_id = ?", suggestion_id).fetchone()
        return row[0], row[1] - row[0]

    # things the bot asked a mod to look at
    def add_report(self, message_id, rule, user_id, channel_id, target_id):
        self.run("INSERT OR REPLACE INTO reports (message_id, rule, user_id, channel_id, target_id, at) VALUES (?,?,?,?,?,?)",
                 message_id, rule, user_id, channel_id, target_id, int(time.time()))

    def report_on(self, message_id):
        return self.run("SELECT * FROM reports WHERE message_id = ?", message_id).fetchone()

    def close_report(self, message_id, status):
        self.run("UPDATE reports SET status = ? WHERE message_id = ?", status, message_id)

    # private messages
    def dm_for(self, user_id):
        return self.run("SELECT * FROM dms WHERE user_id = ?", user_id).fetchone()

    def dm_in(self, channel_id):
        return self.run("SELECT * FROM dms WHERE channel_id = ?", channel_id).fetchone()

    def open_dm(self, user_id, channel_id):
        self.run("INSERT OR REPLACE INTO dms VALUES (?,?,?)", user_id, channel_id, int(time.time()))

    def close_dm(self, user_id):
        self.run("DELETE FROM dms WHERE user_id = ?", user_id)

    # bans
    def last_ban(self, user_id):
        return self.run("SELECT * FROM cases WHERE user_id = ? AND kind = 'ban' AND removed = 0 ORDER BY id DESC LIMIT 1",
                        user_id).fetchone()

    # tickets
    def add_ticket(self, kind, user_id):
        return self.run("INSERT INTO tickets (kind, user_id, at) VALUES (?,?,?)",
                        kind, user_id, int(time.time())).lastrowid

    def ticket_in(self, channel_id):
        return self.run("SELECT * FROM tickets WHERE channel_id = ? AND closed_at IS NULL", channel_id).fetchone()

    def open_tickets(self, user_id):
        return self.run("SELECT * FROM tickets WHERE user_id = ? AND channel_id IS NOT NULL AND closed_at IS NULL",
                        user_id).fetchall()

    def update_ticket(self, ticket_id, **values):
        cols = ", ".join(f"{k} = ?" for k in values)
        self.run(f"UPDATE tickets SET {cols} WHERE id = ?", *values.values(), ticket_id)
