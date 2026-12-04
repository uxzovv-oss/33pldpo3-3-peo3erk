# -*- coding: utf-8 -*-
"""
database.py — слой работы с SQLite (aiosqlite).

ВАЖНО:
  • Наказания (warns/bans/mutes) НИКОГДА не удаляются физически —
    только помечаются active = 0.
  • Чистится только техническая таблица cache.
"""

import datetime
import aiosqlite

from config import DB_PATH, DEFAULT_WARN_LIMIT, AD_INTERVAL_DEFAULT


# ─────────────────────────── утилиты времени ──────────────────────────────────
def now_iso() -> str:
    return datetime.datetime.utcnow().replace(microsecond=0).isoformat()


def utc_ts() -> int:
    return int(datetime.datetime.utcnow().timestamp())


# ─────────────────────────── схема БД ─────────────────────────────────────────
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id     INTEGER PRIMARY KEY,
    username    TEXT,
    first_name  TEXT,
    bio         TEXT DEFAULT '',
    reputation  INTEGER DEFAULT 0,
    level       INTEGER DEFAULT 0,
    messages    INTEGER DEFAULT 0,
    afk         TEXT,
    created_at  TEXT,
    last_seen   TEXT
);

CREATE TABLE IF NOT EXISTS warns (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id      INTEGER,
    user_id      INTEGER,
    moderator_id INTEGER,
    reason       TEXT,
    created_at   TEXT,
    active       INTEGER DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_warns_user ON warns(user_id, chat_id, active);

CREATE TABLE IF NOT EXISTS bans (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id      INTEGER,
    user_id      INTEGER,
    moderator_id INTEGER,
    reason       TEXT,
    until        INTEGER DEFAULT 0,
    created_at   TEXT,
    active       INTEGER DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_bans_user ON bans(user_id, chat_id, active);

CREATE TABLE IF NOT EXISTS mutes (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id      INTEGER,
    user_id      INTEGER,
    moderator_id INTEGER,
    reason       TEXT,
    until        INTEGER DEFAULT 0,
    created_at   TEXT,
    active       INTEGER DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_mutes_user ON mutes(user_id, chat_id, active);

CREATE TABLE IF NOT EXISTS pools (
    chat_id    INTEGER PRIMARY KEY,
    title      TEXT,
    owner_id   INTEGER,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS staff (
    user_id      INTEGER PRIMARY KEY,
    rank         INTEGER NOT NULL,
    appointed_by INTEGER,
    created_at   TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    chat_id INTEGER,
    key     TEXT,
    value   TEXT,
    PRIMARY KEY (chat_id, key)
);

CREATE TABLE IF NOT EXISTS reports (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id    INTEGER,
    user_id    INTEGER,
    kind       TEXT DEFAULT 'report',
    text       TEXT,
    message_id INTEGER,
    status     TEXT DEFAULT 'open',
    admin_id   INTEGER,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS logs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id    INTEGER,
    actor_id   INTEGER,
    action     TEXT,
    target_id  INTEGER,
    reason     TEXT,
    created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_logs_chat ON logs(chat_id, id DESC);

CREATE TABLE IF NOT EXISTS banwords (
    word TEXT PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS pending_ranks (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    action     TEXT,
    target_id  INTEGER,
    rank       INTEGER,
    actor_id   INTEGER,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS cmd_levels (
    command TEXT PRIMARY KEY,
    level   INTEGER
);

CREATE TABLE IF NOT EXISTS cache (
    key     TEXT PRIMARY KEY,
    value   TEXT,
    expires INTEGER
);
"""


async def init_db() -> None:
    async with aiosqlite.connect(DB_PATH) as con:
        await con.executescript(SCHEMA)
        await con.commit()


# ─────────────────────────── низкоуровневые хелперы ───────────────────────────
async def _exec(sql: str, params: tuple = ()) -> None:
    async with aiosqlite.connect(DB_PATH) as con:
        await con.execute(sql, params)
        await con.commit()


async def _one(sql: str, params: tuple = ()):
    async with aiosqlite.connect(DB_PATH) as con:
        con.row_factory = aiosqlite.Row
        cur = await con.execute(sql, params)
        return await cur.fetchone()


async def _all(sql: str, params: tuple = ()):
    async with aiosqlite.connect(DB_PATH) as con:
        con.row_factory = aiosqlite.Row
        cur = await con.execute(sql, params)
        return await cur.fetchall()


# ─────────────────────────── users ────────────────────────────────────────────
async def get_user(user_id: int):
    return await _one("SELECT * FROM users WHERE user_id=?", (user_id,))


async def get_user_by_username(username: str):
    return await _one("SELECT * FROM users WHERE LOWER(username)=?",
                      (username.lstrip("@").lower(),))


async def upsert_user(user_id: int, username: str | None, first_name: str | None):
    async with aiosqlite.connect(DB_PATH) as con:
        await con.execute(
            """INSERT INTO users(user_id, username, first_name, created_at, last_seen)
               VALUES(?,?,?,?,?)
               ON CONFLICT(user_id) DO UPDATE SET
                 username=excluded.username,
                 first_name=excluded.first_name,
                 last_seen=excluded.last_seen""",
            (user_id, username, first_name, now_iso(), now_iso()),
        )
        await con.commit()


async def touch_activity(user_id: int, username: str | None, first_name: str | None):
    """Инкремент активности: сообщения + уровень (1 уровень = 20 сообщений)."""
    async with aiosqlite.connect(DB_PATH) as con:
        await con.execute(
            """INSERT INTO users(user_id, username, first_name, messages, level, created_at, last_seen)
               VALUES(?,?,?,1,0,?,?)
               ON CONFLICT(user_id) DO UPDATE SET
                 username=excluded.username,
                 first_name=excluded.first_name,
                 messages=users.messages+1,
                 level=(users.messages+1)/20,
                 last_seen=excluded.last_seen""",
            (user_id, username, first_name, now_iso(), now_iso()),
        )
        await con.commit()


async def set_bio(user_id: int, bio: str):
    await _exec("UPDATE users SET bio=? WHERE user_id=?", (bio[:200], user_id))


async def add_reputation(user_id: int, delta: int):
    await _exec("UPDATE users SET reputation=reputation+? WHERE user_id=?", (delta, user_id))


async def set_afk(user_id: int, text: str | None):
    await _exec("UPDATE users SET afk=? WHERE user_id=?", (text, user_id))


async def top_users(limit: int = 10):
    return await _all(
        "SELECT * FROM users ORDER BY messages DESC LIMIT ?", (limit,)
    )


async def users_count() -> int:
    row = await _one("SELECT COUNT(*) AS c FROM users")
    return row["c"] if row else 0


# ─────────────────────────── warns ────────────────────────────────────────────
async def add_warn(chat_id: int, user_id: int, mod_id: int, reason: str) -> int:
    async with aiosqlite.connect(DB_PATH) as con:
        cur = await con.execute(
            "INSERT INTO warns(chat_id,user_id,moderator_id,reason,created_at,active)"
            " VALUES(?,?,?,?,?,1)",
            (chat_id, user_id, mod_id, reason, now_iso()),
        )
        await con.commit()
        return cur.lastrowid


async def count_warns(chat_id: int, user_id: int) -> int:
    row = await _one(
        "SELECT COUNT(*) AS c FROM warns WHERE chat_id=? AND user_id=? AND active=1",
        (chat_id, user_id),
    )
    return row["c"] if row else 0


async def get_warns(chat_id: int, user_id: int):
    return await _all(
        "SELECT * FROM warns WHERE chat_id=? AND user_id=? AND active=1 ORDER BY id",
        (chat_id, user_id),
    )


async def deactivate_last_warn(chat_id: int, user_id: int) -> bool:
    row = await _one(
        "SELECT id FROM warns WHERE chat_id=? AND user_id=? AND active=1 ORDER BY id DESC LIMIT 1",
        (chat_id, user_id),
    )
    if not row:
        return False
    await _exec("UPDATE warns SET active=0 WHERE id=?", (row["id"],))
    return True


async def deactivate_all_warns(chat_id: int, user_id: int):
    await _exec(
        "UPDATE warns SET active=0 WHERE chat_id=? AND user_id=? AND active=1",
        (chat_id, user_id),
    )


# ─────────────────────────── bans ─────────────────────────────────────────────
async def add_ban(chat_id: int, user_id: int, mod_id: int, reason: str, until: int):
    await _exec(
        "INSERT INTO bans(chat_id,user_id,moderator_id,reason,until,created_at,active)"
        " VALUES(?,?,?,?,?,?,1)",
        (chat_id, user_id, mod_id, reason, until, now_iso()),
    )


async def is_banned(chat_id: int, user_id: int) -> bool:
    row = await _one(
        "SELECT id FROM bans WHERE chat_id=? AND user_id=? AND active=1"
        " AND (until=0 OR until>?) ORDER BY id DESC LIMIT 1",
        (chat_id, user_id, utc_ts()),
    )
    return row is not None


async def get_bans(user_id: int, chat_id: int | None = None):
    if chat_id is None:
        return await _all("SELECT * FROM bans WHERE user_id=? ORDER BY id DESC", (user_id,))
    return await _all(
        "SELECT * FROM bans WHERE user_id=? AND chat_id=? ORDER BY id DESC",
        (user_id, chat_id),
    )


async def deactivate_ban(chat_id: int, user_id: int) -> bool:
    row = await _one(
        "SELECT id FROM bans WHERE chat_id=? AND user_id=? AND active=1 ORDER BY id DESC LIMIT 1",
        (chat_id, user_id),
    )
    if not row:
        return False
    await _exec("UPDATE bans SET active=0 WHERE id=?", (row["id"],))
    return True


# ─────────────────────────── mutes ────────────────────────────────────────────
async def add_mute(chat_id: int, user_id: int, mod_id: int, reason: str, until: int):
    await _exec(
        "INSERT INTO mutes(chat_id,user_id,moderator_id,reason,until,created_at,active)"
        " VALUES(?,?,?,?,?,?,1)",
        (chat_id, user_id, mod_id, reason, until, now_iso()),
    )


async def get_active_mute(chat_id: int, user_id: int):
    return await _one(
        "SELECT * FROM mutes WHERE chat_id=? AND user_id=? AND active=1"
        " AND (until=0 OR until>?) ORDER BY id DESC LIMIT 1",
        (chat_id, user_id, utc_ts()),
    )


async def get_mutes(user_id: int, chat_id: int | None = None):
    if chat_id is None:
        return await _all("SELECT * FROM mutes WHERE user_id=? ORDER BY id DESC", (user_id,))
    return await _all(
        "SELECT * FROM mutes WHERE user_id=? AND chat_id=? ORDER BY id DESC",
        (user_id, chat_id),
    )


async def deactivate_mute(chat_id: int, user_id: int) -> bool:
    row = await _one(
        "SELECT id FROM mutes WHERE chat_id=? AND user_id=? AND active=1 ORDER BY id DESC LIMIT 1",
        (chat_id, user_id),
    )
    if not row:
        return False
    await _exec("UPDATE mutes SET active=0 WHERE id=?", (row["id"],))
    return True


# ─────────────────────────── pools ────────────────────────────────────────────
async def add_pool(chat_id: int, title: str, owner_id: int):
    await _exec(
        "INSERT OR REPLACE INTO pools(chat_id,title,owner_id,created_at) VALUES(?,?,?,?)",
        (chat_id, title, owner_id, now_iso()),
    )


async def del_pool(chat_id: int):
    await _exec("DELETE FROM pools WHERE chat_id=?", (chat_id,))


async def pool_exists(chat_id: int) -> bool:
    return await _one("SELECT chat_id FROM pools WHERE chat_id=?", (chat_id,)) is not None


async def pool_chats():
    return await _all("SELECT * FROM pools")


async def pools_by_owner(owner_id: int):
    return await _all("SELECT * FROM pools WHERE owner_id=?", (owner_id,))


# ─────────────────────────── staff ────────────────────────────────────────────
async def set_staff(user_id: int, rank: int, appointed_by: int):
    await _exec(
        """INSERT INTO staff(user_id,rank,appointed_by,created_at) VALUES(?,?,?,?)
           ON CONFLICT(user_id) DO UPDATE SET
             rank=excluded.rank, appointed_by=excluded.appointed_by,
             created_at=excluded.created_at""",
        (user_id, rank, appointed_by, now_iso()),
    )


async def del_staff(user_id: int):
    await _exec("DELETE FROM staff WHERE user_id=?", (user_id,))


async def get_staff_rank(user_id: int):
    row = await _one("SELECT rank FROM staff WHERE user_id=?", (user_id,))
    return row["rank"] if row else None


async def staff_list():
    return await _all("SELECT * FROM staff ORDER BY rank DESC")


# ─────────────────────────── settings ─────────────────────────────────────────
async def get_setting(chat_id: int, key: str, default=None):
    row = await _one("SELECT value FROM settings WHERE chat_id=? AND key=?", (chat_id, key))
    return row["value"] if row else default


async def set_setting(chat_id: int, key: str, value):
    await _exec(
        "INSERT OR REPLACE INTO settings(chat_id,key,value) VALUES(?,?,?)",
        (chat_id, key, str(value)),
    )


async def all_settings(chat_id: int):
    return await _all("SELECT key,value FROM settings WHERE chat_id=?", (chat_id,))


async def reset_settings(chat_id: int):
    await _exec("DELETE FROM settings WHERE chat_id=?", (chat_id,))


# ─────────────────────────── reports ──────────────────────────────────────────
async def create_report(chat_id, user_id, kind, text, message_id=0) -> int:
    async with aiosqlite.connect(DB_PATH) as con:
        cur = await con.execute(
            "INSERT INTO reports(chat_id,user_id,kind,text,message_id,status,created_at)"
            " VALUES(?,?,?,?,?,'open',?)",
            (chat_id, user_id, kind, text, message_id, now_iso()),
        )
        await con.commit()
        return cur.lastrowid


async def list_reports(chat_id: int | None = None, status: str = "open"):
    if chat_id is None:
        return await _all("SELECT * FROM reports WHERE status=? ORDER BY id", (status,))
    return await _all(
        "SELECT * FROM reports WHERE chat_id=? AND status=? ORDER BY id", (chat_id, status)
    )


async def get_report(rid: int):
    return await _one("SELECT * FROM reports WHERE id=?", (rid,))


async def take_report(rid: int, admin_id: int) -> bool:
    row = await get_report(rid)
    if not row or row["status"] != "open":
        return False
    await _exec("UPDATE reports SET status='taken', admin_id=? WHERE id=?", (admin_id, rid))
    return True


async def close_report(rid: int, admin_id: int) -> bool:
    row = await get_report(rid)
    if not row:
        return False
    await _exec("UPDATE reports SET status='closed', admin_id=? WHERE id=?", (admin_id, rid))
    return True


# ─────────────────────────── logs ─────────────────────────────────────────────
async def add_log(chat_id, actor_id, action, target_id=None, reason=""):
    await _exec(
        "INSERT INTO logs(chat_id,actor_id,action,target_id,reason,created_at)"
        " VALUES(?,?,?,?,?,?)",
        (chat_id, actor_id, action, target_id, reason, now_iso()),
    )


async def last_logs(chat_id: int | None, limit: int = 20):
    if chat_id is None:
        return await _all("SELECT * FROM logs ORDER BY id DESC LIMIT ?", (limit,))
    return await _all(
        "SELECT * FROM logs WHERE chat_id=? ORDER BY id DESC LIMIT ?", (chat_id, limit)
    )


# ─────────────────────────── banwords ─────────────────────────────────────────
async def add_banword(word: str):
    await _exec("INSERT OR IGNORE INTO banwords(word) VALUES(?)", (word.lower(),))


async def del_banword(word: str) -> bool:
    async with aiosqlite.connect(DB_PATH) as con:
        cur = await con.execute("DELETE FROM banwords WHERE word=?", (word.lower(),))
        await con.commit()
        return cur.rowcount > 0


async def banwords():
    rows = await _all("SELECT word FROM banwords")
    return [r["word"] for r in rows]


# ─────────────────────────── pending ranks ────────────────────────────────────
async def add_pending(action: str, target_id: int, rank: int, actor_id: int) -> int:
    async with aiosqlite.connect(DB_PATH) as con:
        cur = await con.execute(
            "INSERT INTO pending_ranks(action,target_id,rank,actor_id,created_at)"
            " VALUES(?,?,?,?,?)",
            (action, target_id, rank, actor_id, now_iso()),
        )
        await con.commit()
        return cur.lastrowid


async def get_pending(pid: int):
    return await _one("SELECT * FROM pending_ranks WHERE id=?", (pid,))


async def del_pending(pid: int):
    await _exec("DELETE FROM pending_ranks WHERE id=?", (pid,))


# ─────────────────────────── cmd levels ───────────────────────────────────────
async def set_cmd_level(command: str, level: int):
    await _exec(
        "INSERT OR REPLACE INTO cmd_levels(command,level) VALUES(?,?)",
        (command.lstrip("/").lower(), level),
    )


async def get_cmd_level(command: str):
    row = await _one("SELECT level FROM cmd_levels WHERE command=?",
                     (command.lstrip("/").lower(),))
    return row["level"] if row else None


# ─────────────────────────── cache / обслуживание ─────────────────────────────
async def cache_set(key: str, value: str, ttl: int):
    await _exec(
        "INSERT OR REPLACE INTO cache(key,value,expires) VALUES(?,?,?)",
        (key, value, utc_ts() + ttl),
    )


async def cache_get(key: str):
    row = await _one("SELECT value FROM cache WHERE key=? AND expires>?", (key, utc_ts()))
    return row["value"] if row else None


async def clean_cache() -> int:
    """
    Техническая чистка: удаляем просроченный кэш и помечаем истёкшие
    баны/муты как неактивные. НАКАЗАНИЯ (записи) НЕ УДАЛЯЮТСЯ.
    """
    async with aiosqlite.connect(DB_PATH) as con:
        cur1 = await con.execute("DELETE FROM cache WHERE expires<=?", (utc_ts(),))
        await con.execute(
            "UPDATE bans SET active=0 WHERE active=1 AND until>0 AND until<=?", (utc_ts(),)
        )
        await con.execute(
            "UPDATE mutes SET active=0 WHERE active=1 AND until>0 AND until<=?", (utc_ts(),)
        )
        await con.commit()
        return cur1.rowcount


async def db_stats():
    stats = {}
    for table in ("users", "warns", "bans", "mutes", "pools", "staff",
                  "settings", "reports", "logs", "banwords", "cache"):
        row = await _one(f"SELECT COUNT(*) AS c FROM {table}")
        stats[table] = row["c"] if row else 0
    return stats