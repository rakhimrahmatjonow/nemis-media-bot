"""SQLite (aiosqlite) + FTS5 qidiruv. Barcha so'rovlar shu faylda."""
import asyncio
import os
import sqlite3
from typing import Any

import aiosqlite

from textsearch import build_blob, build_match, did_you_mean, like_patterns, normalize, with_folded

ITEM_FIELDS = {
    "category_id", "kind", "file_id", "file_unique_id", "file_name", "file_size", "duration",
    "url", "title", "caption", "tags", "level", "transcript", "glossary", "status",
    "uploader_id", "source", "channel_msg_id",
}

# items + kategoriya nomi/emojisi
ITEM_SELECT = (
    "SELECT i.*, c.title AS cat_title, c.emoji AS cat_emoji, c.slug AS cat_slug "
    "FROM items i LEFT JOIN categories c ON c.id = i.category_id"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id   INTEGER PRIMARY KEY,
    full_name TEXT,
    username  TEXT,
    level     TEXT,
    notify    INTEGER NOT NULL DEFAULT 1,
    active    INTEGER NOT NULL DEFAULT 1,
    banned    INTEGER NOT NULL DEFAULT 0,
    joined_at TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS categories (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    slug     TEXT UNIQUE,
    title    TEXT NOT NULL,
    emoji    TEXT NOT NULL DEFAULT '📁',
    position INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS items (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    category_id     INTEGER,
    kind            TEXT NOT NULL DEFAULT 'document',
    file_id         TEXT,
    file_unique_id  TEXT,
    file_name       TEXT,
    file_size       INTEGER,
    duration        INTEGER,
    url             TEXT,
    title           TEXT NOT NULL,
    caption         TEXT NOT NULL DEFAULT '',
    tags            TEXT NOT NULL DEFAULT '',
    level           TEXT,
    transcript      TEXT NOT NULL DEFAULT '',
    glossary        TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'draft',
    uploader_id     INTEGER,
    source          TEXT NOT NULL DEFAULT 'admin',
    channel_msg_id  INTEGER,
    downloads       INTEGER NOT NULL DEFAULT 0,
    rating_sum      INTEGER NOT NULL DEFAULT 0,
    rating_count    INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    search_blob     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_items_status_cat ON items(status, category_id);
CREATE INDEX IF NOT EXISTS idx_items_unique ON items(file_unique_id);
CREATE INDEX IF NOT EXISTS idx_items_channel_msg ON items(channel_msg_id);

CREATE TABLE IF NOT EXISTS favorites (
    user_id    INTEGER NOT NULL,
    item_id    INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, item_id)
);

CREATE TABLE IF NOT EXISTS history (
    user_id   INTEGER NOT NULL,
    item_id   INTEGER NOT NULL,
    viewed_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, item_id)
);

CREATE TABLE IF NOT EXISTS ratings (
    user_id INTEGER NOT NULL,
    item_id INTEGER NOT NULL,
    stars   INTEGER NOT NULL,
    PRIMARY KEY (user_id, item_id)
);

CREATE TABLE IF NOT EXISTS requests (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    text       TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS searches (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    query      TEXT NOT NULL,
    norm       TEXT NOT NULL,
    results    INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS channels (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    chat     TEXT,                       -- a'zolikni tekshirish uchun ID/@nom; bot yoki sayt bo'lsa NULL
    url      TEXT NOT NULL,
    title    TEXT NOT NULL,
    active   INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS channel_acks (  -- «Obuna bo'ldim» deganlar (bot tekshira olmaydigan havolalar)
    user_id    INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, channel_id)
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
    title, tags, caption, transcript, glossary, tokenize = 'unicode61'
);
"""

DEFAULT_CATEGORIES = [
    ("darslik", "Darsliklar", "📚", 1),
    ("kino", "Kinolar", "🎬", 2),
    ("podcast", "Podcastlar", "🎙", 3),
    ("musiqa", "Musiqalar", "🎵", 4),
]

ORDERS = {
    "new": "i.id DESC",
    "popular": "i.downloads DESC, i.id DESC",
    "rating": "CASE WHEN i.rating_count = 0 THEN 0 ELSE 1.0 * i.rating_sum / i.rating_count END DESC, i.id DESC",
}


class Database:
    def __init__(self, path: str):
        self.path = path
        self.conn: aiosqlite.Connection | None = None

    # ------------------------------------------------------------------ tayyorgarlik
    async def connect(self) -> None:
        folder = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(folder, exist_ok=True)
        self.conn = await aiosqlite.connect(self.path)
        self.conn.row_factory = aiosqlite.Row
        await self.conn.execute("PRAGMA journal_mode=WAL")
        await self.conn.execute("PRAGMA synchronous=NORMAL")
        await self.conn.executescript(SCHEMA)
        row = await self._one("SELECT COUNT(*) AS n FROM categories")
        if row and row["n"] == 0:
            await self.conn.executemany(
                "INSERT INTO categories(slug, title, emoji, position) VALUES (?,?,?,?)",
                DEFAULT_CATEGORIES,
            )
        await self.conn.commit()

    async def close(self) -> None:
        if self.conn is not None:
            await self.conn.close()
            self.conn = None

    async def _all(self, sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
        async with self.conn.execute(sql, params) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def _one(self, sql: str, params: tuple | list = ()) -> dict[str, Any] | None:
        async with self.conn.execute(sql, params) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    async def _run(self, sql: str, params: tuple | list = ()) -> int:
        cur = await self.conn.execute(sql, params)
        await self.conn.commit()
        return cur.lastrowid

    # ------------------------------------------------------------------ sozlamalar (kalit-qiymat)
    async def get_setting(self, key: str, default: str = "") -> str:
        row = await self._one("SELECT value FROM settings WHERE key=?", (key,))
        return row["value"] if row and row["value"] is not None else default

    async def set_setting(self, key: str, value: str) -> None:
        await self._run(
            "INSERT INTO settings(key, value) VALUES (?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )

    # ------------------------------------------------------------------ foydalanuvchilar
    async def upsert_user(self, user_id: int, full_name: str, username: str | None) -> bool:
        existing = await self._one("SELECT user_id FROM users WHERE user_id=?", (user_id,))
        if existing:
            await self._run(
                "UPDATE users SET full_name=?, username=?, active=1, last_seen=datetime('now') WHERE user_id=?",
                (full_name, username, user_id),
            )
            return False
        await self._run(
            "INSERT INTO users(user_id, full_name, username) VALUES (?,?,?)",
            (user_id, full_name, username),
        )
        return True

    async def get_user(self, user_id: int) -> dict[str, Any] | None:
        return await self._one("SELECT * FROM users WHERE user_id=?", (user_id,))

    async def set_level(self, user_id: int, level: str | None) -> None:
        await self._run("UPDATE users SET level=? WHERE user_id=?", (level, user_id))

    async def toggle_notify(self, user_id: int) -> bool:
        await self._run("UPDATE users SET notify = 1 - notify WHERE user_id=?", (user_id,))
        row = await self.get_user(user_id)
        return bool(row and row["notify"])

    async def set_banned(self, user_id: int, banned: bool) -> None:
        await self._run("UPDATE users SET banned=? WHERE user_id=?", (1 if banned else 0, user_id))

    async def mark_inactive(self, user_id: int) -> None:
        await self._run("UPDATE users SET active=0 WHERE user_id=?", (user_id,))

    async def all_active_user_ids(self) -> list[int]:
        rows = await self._all("SELECT user_id FROM users WHERE active=1 AND banned=0")
        return [r["user_id"] for r in rows]

    async def notify_user_ids(self, seen_days: int | None = None) -> list[dict[str, Any]]:
        """Xabarnoma yoqqanlar. seen_days berilsa, faqat shu kunlar ichida botga kirganlar."""
        sql = "SELECT user_id, level FROM users WHERE active=1 AND banned=0 AND notify=1"
        if seen_days is None:
            return await self._all(sql)
        return await self._all(sql + " AND last_seen >= datetime('now', ?)", (f"-{seen_days} days",))

    # ------------------------------------------------------------------ majburiy kanallar
    async def list_channels(self, active_only: bool = False) -> list[dict[str, Any]]:
        return await self._all(f"SELECT * FROM channels{' WHERE active=1' if active_only else ''} ORDER BY id")

    async def get_channel(self, channel_id: int) -> dict[str, Any] | None:
        return await self._one("SELECT * FROM channels WHERE id=?", (channel_id,))

    async def add_channel(self, chat: str | None, url: str, title: str) -> int:
        return await self._run("INSERT INTO channels(chat, url, title) VALUES (?,?,?)", (chat, url, title))

    async def update_channel(self, channel_id: int, *, title: str | None = None, active: int | None = None) -> None:
        await self._run(
            "UPDATE channels SET title=COALESCE(?, title), active=COALESCE(?, active) WHERE id=?",
            (title, active, channel_id),
        )

    async def delete_channel(self, channel_id: int) -> None:
        await self.conn.execute("DELETE FROM channel_acks WHERE channel_id=?", (channel_id,))
        await self._run("DELETE FROM channels WHERE id=?", (channel_id,))

    async def acked_channels(self, user_id: int) -> set[int]:
        rows = await self._all("SELECT channel_id FROM channel_acks WHERE user_id=?", (user_id,))
        return {r["channel_id"] for r in rows}

    async def ack_channels(self, user_id: int, channel_ids: list[int]) -> None:
        await self.conn.executemany(
            "INSERT OR IGNORE INTO channel_acks(user_id, channel_id) SELECT ?, id FROM channels WHERE id=?",
            [(user_id, cid) for cid in channel_ids],
        )
        await self.conn.commit()

    async def count_acks(self, channel_id: int) -> int:
        row = await self._one("SELECT COUNT(*) AS n FROM channel_acks WHERE channel_id=?", (channel_id,))
        return row["n"]

    # ------------------------------------------------------------------ kategoriyalar
    async def list_categories(self) -> list[dict[str, Any]]:
        return await self._all("SELECT * FROM categories ORDER BY position, id")

    async def categories_with_counts(self) -> list[dict[str, Any]]:
        return await self._all(
            "SELECT c.*, (SELECT COUNT(*) FROM items i WHERE i.category_id=c.id AND i.status='approved') AS n "
            "FROM categories c ORDER BY c.position, c.id"
        )

    async def get_category(self, category_id: int) -> dict[str, Any] | None:
        return await self._one("SELECT * FROM categories WHERE id=?", (category_id,))

    async def get_category_by_slug(self, slug: str) -> dict[str, Any] | None:
        return await self._one("SELECT * FROM categories WHERE slug=?", (slug,))

    async def add_category(self, emoji: str, title: str) -> int | None:
        """Yangi bo'lim ID si, bunday bo'lim bor bo'lsa None."""
        row = await self._one("SELECT COALESCE(MAX(position), 0) + 1 AS p FROM categories")
        slug = normalize(title).replace(" ", "-") or f"cat{row['p']}"
        if await self.get_category_by_slug(slug):
            return None
        return await self._run(
            "INSERT INTO categories(slug, title, emoji, position) VALUES (?,?,?,?)",
            (slug, title, emoji, row["p"]),
        )

    async def delete_category(self, category_id: int) -> bool:
        used = await self._one("SELECT COUNT(*) AS n FROM items WHERE category_id=?", (category_id,))
        if used and used["n"] > 0:
            return False
        await self._run("DELETE FROM categories WHERE id=?", (category_id,))
        return True

    # ------------------------------------------------------------------ kontent (items)
    async def _reindex(self, item_id: int) -> None:
        row = await self._one("SELECT * FROM items WHERE id=?", (item_id,))
        if not row:
            return
        stem = os.path.splitext(row["file_name"] or "")[0]
        title = with_folded(normalize(row["title"]))
        tags = with_folded(normalize(row["tags"]))
        caption = with_folded(normalize(f"{row['caption']} {stem}"))
        transcript = with_folded(normalize(row["transcript"]))
        glossary = with_folded(normalize(row["glossary"]))
        blob = build_blob(row["title"], row["tags"], row["caption"], stem, row["transcript"], row["glossary"])
        await self.conn.execute("UPDATE items SET search_blob=? WHERE id=?", (blob, item_id))
        await self.conn.execute("DELETE FROM items_fts WHERE rowid=?", (item_id,))
        await self.conn.execute(
            "INSERT INTO items_fts(rowid, title, tags, caption, transcript, glossary) VALUES (?,?,?,?,?,?)",
            (item_id, title, tags, caption, transcript, glossary),
        )

    async def create_item(self, **fields: Any) -> int:
        cols = [k for k in fields if k in ITEM_FIELDS]
        sql = f"INSERT INTO items({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})"
        cur = await self.conn.execute(sql, [fields[c] for c in cols])
        item_id = cur.lastrowid
        await self._reindex(item_id)
        await self.conn.commit()
        return item_id

    async def update_item(self, item_id: int, **fields: Any) -> None:
        cols = [k for k in fields if k in ITEM_FIELDS]
        if not cols:
            return
        sets = ", ".join(f"{c}=?" for c in cols)
        await self.conn.execute(f"UPDATE items SET {sets} WHERE id=?", [fields[c] for c in cols] + [item_id])
        await self._reindex(item_id)
        await self.conn.commit()

    async def delete_item(self, item_id: int) -> None:
        await self.conn.execute("DELETE FROM items_fts WHERE rowid=?", (item_id,))
        await self.conn.execute("DELETE FROM favorites WHERE item_id=?", (item_id,))
        await self.conn.execute("DELETE FROM history WHERE item_id=?", (item_id,))
        await self.conn.execute("DELETE FROM ratings WHERE item_id=?", (item_id,))
        await self.conn.execute("DELETE FROM items WHERE id=?", (item_id,))
        await self.conn.commit()

    async def get_item(self, item_id: int) -> dict[str, Any] | None:
        return await self._one(f"{ITEM_SELECT} WHERE i.id=?", (item_id,))

    async def find_by_unique(self, file_unique_id: str) -> dict[str, Any] | None:
        return await self._one(f"{ITEM_SELECT} WHERE i.file_unique_id=? LIMIT 1", (file_unique_id,))

    async def find_by_channel_msg(self, channel_msg_id: int) -> dict[str, Any] | None:
        return await self._one(f"{ITEM_SELECT} WHERE i.channel_msg_id=? LIMIT 1", (channel_msg_id,))

    async def list_items(
        self,
        *,
        category_id: int | None = None,
        level: str | None = None,
        order: str = "new",
        status: str | None = "approved",
        limit: int = 8,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        where: list[str] = []
        params: list[Any] = []
        if status:
            where.append("i.status=?")
            params.append(status)
        if category_id:
            where.append("i.category_id=?")
            params.append(category_id)
        if level:
            where.append("i.level=?")
            params.append(level)
        where_sql = f" WHERE {' AND '.join(where)}" if where else ""
        total_row = await self._one(f"SELECT COUNT(*) AS n FROM items i{where_sql}", params)
        rows = await self._all(
            f"{ITEM_SELECT}{where_sql} ORDER BY {ORDERS.get(order, ORDERS['new'])} LIMIT ? OFFSET ?",
            params + [limit, offset],
        )
        return rows, (total_row["n"] if total_row else 0)

    async def random_item(self, level: str | None = None) -> dict[str, Any] | None:
        if level:
            row = await self._one(
                f"{ITEM_SELECT} WHERE i.status='approved' AND i.level=? ORDER BY RANDOM() LIMIT 1", (level,)
            )
            if row:
                return row
        return await self._one(f"{ITEM_SELECT} WHERE i.status='approved' ORDER BY RANDOM() LIMIT 1")

    async def register_download(self, user_id: int, item_id: int) -> None:
        await self.conn.execute("UPDATE items SET downloads = downloads + 1 WHERE id=?", (item_id,))
        await self.conn.execute(
            "INSERT INTO history(user_id, item_id) VALUES (?,?) "
            "ON CONFLICT(user_id, item_id) DO UPDATE SET viewed_at=datetime('now')",
            (user_id, item_id),
        )
        await self.conn.commit()

    # ------------------------------------------------------------------ qidiruv
    async def _fts(self, match: str, limit: int) -> list[dict[str, Any]]:
        if not match:
            return []
        sql = (
            "SELECT i.*, c.title AS cat_title, c.emoji AS cat_emoji, c.slug AS cat_slug, "
            "bm25(items_fts, 10.0, 6.0, 2.0, 1.0, 2.0) AS score "
            "FROM items_fts "
            "JOIN items i ON i.id = items_fts.rowid "
            "LEFT JOIN categories c ON c.id = i.category_id "
            "WHERE items_fts MATCH ? AND i.status='approved' "
            "ORDER BY score LIMIT ?"
        )
        try:
            return await self._all(sql, (match, limit))
        except sqlite3.OperationalError:
            return []

    async def _like(self, norm: str, limit: int) -> list[dict[str, Any]]:
        patterns = like_patterns(norm)
        if not patterns:
            return []
        cond = " AND ".join("i.search_blob LIKE ?" for _ in patterns)
        return await self._all(
            f"{ITEM_SELECT} WHERE i.status='approved' AND {cond} ORDER BY i.downloads DESC, i.id DESC LIMIT ?",
            list(patterns) + [limit],
        )

    async def search(self, query: str, limit: int = 100) -> list[dict[str, Any]]:
        """Sarlavha, teg, caption, matn va so'zlar ichidan qidiradi.

        1) FTS5 (hamma so'z, prefiks)  2) qismiy moslik (LIKE)  3) hech bo'lmasa istalgan so'z (OR).
        """
        norm = normalize(query)
        if not norm:
            return []
        results = await self._fts(build_match(norm, "and"), limit)
        seen = {r["id"] for r in results}
        for row in await self._like(norm, limit):
            if row["id"] not in seen:
                results.append(row)
                seen.add(row["id"])
        if not results and len(norm.split()) > 1:
            results = await self._fts(build_match(norm, "or"), limit)
        return results[:limit]

    async def suggest(self, query: str) -> str | None:
        norm = normalize(query)
        rows = await self._all("SELECT title, tags, substr(caption, 1, 600) AS caption FROM items WHERE status='approved'")
        vocabulary: set[str] = set()
        for r in rows:
            for word in normalize(f"{r['title']} {r['tags']} {r['caption']}").split():
                if len(word) >= 3:
                    vocabulary.add(word)
        return did_you_mean(norm, vocabulary)

    async def log_search(self, user_id: int, query: str, results: int) -> None:
        await self._run(
            "INSERT INTO searches(user_id, query, norm, results) VALUES (?,?,?,?)",
            (user_id, query[:200], normalize(query)[:200], results),
        )

    # ------------------------------------------------------------------ saqlanganlar, tarix, baho
    async def is_favorite(self, user_id: int, item_id: int) -> bool:
        return bool(await self._one("SELECT 1 FROM favorites WHERE user_id=? AND item_id=?", (user_id, item_id)))

    async def toggle_favorite(self, user_id: int, item_id: int) -> bool:
        if await self.is_favorite(user_id, item_id):
            await self._run("DELETE FROM favorites WHERE user_id=? AND item_id=?", (user_id, item_id))
            return False
        await self._run("INSERT INTO favorites(user_id, item_id) VALUES (?,?)", (user_id, item_id))
        return True

    async def list_favorites(self, user_id: int, limit: int, offset: int) -> tuple[list[dict[str, Any]], int]:
        total = await self._one(
            "SELECT COUNT(*) AS n FROM favorites f JOIN items i ON i.id=f.item_id "
            "WHERE f.user_id=? AND i.status='approved'",
            (user_id,),
        )
        rows = await self._all(
            f"{ITEM_SELECT} JOIN favorites f ON f.item_id=i.id "
            "WHERE f.user_id=? AND i.status='approved' ORDER BY f.created_at DESC, i.id DESC LIMIT ? OFFSET ?",
            (user_id, limit, offset),
        )
        return rows, total["n"] if total else 0

    async def list_history(self, user_id: int, limit: int, offset: int) -> tuple[list[dict[str, Any]], int]:
        total = await self._one(
            "SELECT COUNT(*) AS n FROM history h JOIN items i ON i.id=h.item_id "
            "WHERE h.user_id=? AND i.status='approved'",
            (user_id,),
        )
        rows = await self._all(
            f"{ITEM_SELECT} JOIN history h ON h.item_id=i.id "
            "WHERE h.user_id=? AND i.status='approved' ORDER BY h.viewed_at DESC, i.id DESC LIMIT ? OFFSET ?",
            (user_id, limit, offset),
        )
        return rows, total["n"] if total else 0

    async def set_rating(self, user_id: int, item_id: int, stars: int) -> dict[str, Any] | None:
        await self.conn.execute(
            "INSERT INTO ratings(user_id, item_id, stars) VALUES (?,?,?) "
            "ON CONFLICT(user_id, item_id) DO UPDATE SET stars=excluded.stars",
            (user_id, item_id, stars),
        )
        agg = await self._one(
            "SELECT COALESCE(SUM(stars), 0) AS s, COUNT(*) AS n FROM ratings WHERE item_id=?", (item_id,)
        )
        await self.conn.execute(
            "UPDATE items SET rating_sum=?, rating_count=? WHERE id=?", (agg["s"], agg["n"], item_id)
        )
        await self.conn.commit()
        return agg

    # ------------------------------------------------------------------ so'rovlar
    async def add_request(self, user_id: int, text: str) -> int:
        return await self._run("INSERT INTO requests(user_id, text) VALUES (?,?)", (user_id, text[:500]))

    async def count_requests_today(self, user_id: int) -> int:
        row = await self._one(
            "SELECT COUNT(*) AS n FROM requests WHERE user_id=? AND created_at >= datetime('now','-1 day')",
            (user_id,),
        )
        return row["n"] if row else 0

    async def count_pending_by_user(self, user_id: int) -> int:
        row = await self._one(
            "SELECT COUNT(*) AS n FROM items WHERE uploader_id=? AND status='pending'", (user_id,)
        )
        return row["n"] if row else 0

    async def list_open_requests(self, limit: int, offset: int) -> tuple[list[dict[str, Any]], int]:
        total = await self._one("SELECT COUNT(*) AS n FROM requests WHERE status='open'")
        rows = await self._all(
            "SELECT r.*, u.full_name, u.username FROM requests r LEFT JOIN users u ON u.user_id=r.user_id "
            "WHERE r.status='open' ORDER BY r.id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return rows, total["n"] if total else 0

    async def get_request(self, request_id: int) -> dict[str, Any] | None:
        return await self._one("SELECT * FROM requests WHERE id=?", (request_id,))

    async def close_request(self, request_id: int) -> None:
        await self._run("UPDATE requests SET status='done' WHERE id=?", (request_id,))

    # ------------------------------------------------------------------ statistika
    async def stats(self) -> dict[str, Any]:
        users = await self._one(
            "SELECT COUNT(*) AS total, "
            "SUM(CASE WHEN last_seen >= datetime('now','-7 days') THEN 1 ELSE 0 END) AS week, "
            "SUM(CASE WHEN joined_at >= datetime('now','-1 day') THEN 1 ELSE 0 END) AS today, "
            "SUM(CASE WHEN active=0 THEN 1 ELSE 0 END) AS blocked FROM users"
        )
        by_cat = await self._all(
            "SELECT c.emoji, c.title, COUNT(i.id) AS n, COALESCE(SUM(i.downloads), 0) AS d "
            "FROM categories c LEFT JOIN items i ON i.category_id=c.id AND i.status='approved' "
            "GROUP BY c.id ORDER BY c.position, c.id"
        )
        top_items = await self._all(
            "SELECT id, title, downloads FROM items WHERE status='approved' AND downloads>0 "
            "ORDER BY downloads DESC LIMIT 10"
        )
        top_searches = await self._all(
            "SELECT norm, COUNT(*) AS n FROM searches WHERE results>0 AND created_at >= datetime('now','-30 days') "
            "GROUP BY norm ORDER BY n DESC LIMIT 10"
        )
        misses = await self._all(
            "SELECT norm, COUNT(*) AS n FROM searches WHERE results=0 AND created_at >= datetime('now','-30 days') "
            "GROUP BY norm ORDER BY n DESC LIMIT 10"
        )
        pending = await self._one("SELECT COUNT(*) AS n FROM items WHERE status IN ('pending','draft')")
        reqs = await self._one("SELECT COUNT(*) AS n FROM requests WHERE status='open'")
        return {
            "users": users,
            "by_cat": by_cat,
            "top_items": top_items,
            "top_searches": top_searches,
            "misses": misses,
            "pending": pending["n"] if pending else 0,
            "open_requests": reqs["n"] if reqs else 0,
        }

    # ------------------------------------------------------------------ zaxira nusxa
    async def backup_to(self, path: str) -> None:
        if os.path.exists(path):
            os.remove(path)
        # Alohida ulanish: WAL rejimida oxirgi tasdiqlangan holat o'qiladi va botning ishiga xalaqit bermaydi
        await asyncio.to_thread(self._copy_db, path)

    def _copy_db(self, path: str) -> None:
        source = sqlite3.connect(self.path)
        target = sqlite3.connect(path)
        try:
            source.backup(target)
        finally:
            target.close()
            source.close()
