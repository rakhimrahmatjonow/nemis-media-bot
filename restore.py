"""Botning o'z zaxira faylidan (nemis_bot_*.db) hamma narsani tiklash.

Hammasi bitta tranzaksiyada: yo to'liq tiklanadi, yo hech narsa o'zgarmaydi. Joriy bazadagi yangi
ma'lumot o'chmaydi, takror yuborilsa ham hech narsa ikki marta qo'shilmaydi.
"""
import asyncio
import sqlite3
from pathlib import Path
from typing import Any

from database import Database, index_values
from importer import REQUIRED_TABLES as OLD_TABLES

BACKUP_TABLES = {"users", "items", "categories", "favorites", "settings"}


def _open_readonly(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro&immutable=1", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def database_kind(path: str) -> str | None:
    """'backup' - shu botning zaxirasi, 'old' - german-lms-bot bazasi, None - boshqa yoki buzilgan fayl."""
    conn = _open_readonly(path)
    try:
        if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            return None
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    except sqlite3.DatabaseError:
        return None
    finally:
        conn.close()
    if BACKUP_TABLES <= names:
        return "backup"
    return "old" if OLD_TABLES <= names else None


def count_content(path: str) -> tuple[int, int]:
    """(foydalanuvchilar, fayllar) soni; bizning baza bo'lmasa (0, 0)."""
    try:
        conn = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
        try:
            return tuple(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("users", "items"))
        finally:
            conn.close()
    except sqlite3.Error:
        return 0, 0


class _Restorer:
    def __init__(self, src: sqlite3.Connection, dst: sqlite3.Connection):
        self.src, self.dst = src, dst
        self.src_tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    def rows(self, table: str) -> list[dict[str, Any]]:
        """Zaxiradagi qatorlar, faqat hozirgi sxemada bor ustunlar bilan (eski versiya zaxirasi ham yaraydi)."""
        if table not in self.src_tables:
            return []
        known = {r[1] for r in self.dst.execute(f"PRAGMA table_info({table})")}
        return [{k: r[k] for k in r.keys() if k in known} for r in self.src.execute(f"SELECT * FROM {table}")]

    def insert(self, table: str, row: dict[str, Any], verb: str = "INSERT") -> sqlite3.Cursor:
        marks = ", ".join("?" for _ in row)
        return self.dst.execute(f"{verb} INTO {table}({', '.join(row)}) VALUES ({marks})", list(row.values()))

    def insert_keep_id(self, table: str, row: dict[str, Any]) -> int:
        """ID bo'sh bo'lsa o'zini saqlaymiz: tarqatilgan t.me/bot?start=i12 havolalari ishlashda davom etadi."""
        if self.dst.execute(f"SELECT 1 FROM {table} WHERE id=?", (row["id"],)).fetchone():
            row = {k: v for k, v in row.items() if k != "id"}
        return self.insert(table, row).lastrowid

    def find(self, sql: str, *params: Any) -> int | None:
        row = self.dst.execute(sql, params).fetchone()
        return row[0] if row else None

    # ------------------------------------------------------------------
    def run(self) -> dict[str, int]:
        # Baza yangi (faqat eski botdan ko'chirilganlar bor) bo'lsa, zaxiradagi tahrirlar ustun
        # Faqat birinchi marta: keyin admin kiritgan o'zgarishlarni takroriy zaxira bosib ketmasin
        rebuilt = (
            self.find("SELECT COUNT(*) FROM items WHERE source != 'import'") == 0
            and self.find("SELECT 1 FROM settings WHERE key='restored'") is None
        )
        result = {"users": 0, "items": 0, "updated": 0, "favorites": 0, "channels": 0}

        for user in self.rows("users"):
            if self.insert("users", user, "INSERT OR IGNORE").rowcount:
                result["users"] += 1
                continue
            self.dst.execute(
                "UPDATE users SET level=COALESCE(level, :level), notify=MIN(notify, :notify), banned=MAX(banned, :banned), "
                "joined_at=MIN(joined_at, :joined_at), last_seen=MAX(last_seen, :last_seen) WHERE user_id=:user_id",
                user,
            )

        cats: dict[int, int] = {}
        for cat in self.rows("categories"):
            cats[cat["id"]] = self.find("SELECT id FROM categories WHERE slug=?", cat["slug"]) or self.insert_keep_id("categories", cat)

        items: dict[int, int] = {}
        for item in self.rows("items"):
            old_id = item["id"]
            item["category_id"] = cats.get(item["category_id"])
            current = self.find(
                "SELECT id FROM items WHERE (file_id IS NOT NULL AND file_id=?) "
                "OR (file_unique_id IS NOT NULL AND file_unique_id=?) OR (kind='link' AND url IS NOT NULL AND url=?) "
                "OR (file_id IS NULL AND url IS NULL AND title=? AND created_at=?)",
                item["file_id"], item["file_unique_id"], item["url"], item["title"], item["created_at"],
            )
            if current is None:
                items[old_id] = self.insert_keep_id("items", item)
                result["items"] += 1
            else:
                items[old_id] = current
                if not rebuilt:
                    continue
                fields = {k: v for k, v in item.items() if k not in ("id", "downloads")}
                self.dst.execute(
                    f"UPDATE items SET {', '.join(f'{k}=?' for k in fields)}, downloads=MAX(downloads, ?) WHERE id=?",
                    [*fields.values(), item["downloads"], current],
                )
                result["updated"] += 1
            self.reindex(items[old_id])

        for table in ("favorites", "history", "ratings"):
            for row in self.rows(table):
                if row["item_id"] in items:
                    row["item_id"] = items[row["item_id"]]
                    added = self.insert(table, row, "INSERT OR IGNORE").rowcount
                    if table == "favorites":
                        result["favorites"] += added
        self.dst.execute(
            "UPDATE items SET rating_sum=(SELECT COALESCE(SUM(stars), 0) FROM ratings WHERE item_id=items.id), "
            "rating_count=(SELECT COUNT(*) FROM ratings WHERE item_id=items.id)"
        )

        for table in ("requests", "searches"):
            text = "text" if table == "requests" else "query"
            for row in self.rows(table):
                if not self.find(
                    f"SELECT id FROM {table} WHERE user_id=? AND {text}=? AND created_at=?",
                    row["user_id"], row[text], row["created_at"],
                ):
                    self.insert_keep_id(table, row)

        self.restore_channels(rebuilt, result)
        for row in self.rows("settings"):
            self.insert("settings", row, "INSERT OR REPLACE" if rebuilt else "INSERT OR IGNORE")
        self.insert("settings", {"key": "restored", "value": "1"}, "INSERT OR REPLACE")
        return result

    def restore_channels(self, rebuilt: bool, result: dict[str, int]) -> None:
        backup = self.rows("channels")
        if not backup and "channels" not in self.src_tables:
            return  # kanallar bo'limi paydo bo'lishidan oldingi zaxira: hozirgilar qoladi
        if rebuilt:
            # Qayta yaratilgan bazaga Railway'dagi ro'yxat tushib qolgan: zaxiradagi tanlov to'g'risi
            urls = {c["url"] for c in backup}
            for row in self.dst.execute("SELECT id, url FROM channels").fetchall():
                if row[1] not in urls:
                    self.dst.execute("DELETE FROM channel_acks WHERE channel_id=?", (row[0],))
                    self.dst.execute("DELETE FROM channels WHERE id=?", (row[0],))
        ids: dict[int, int] = {}
        for channel in backup:
            current = self.find("SELECT id FROM channels WHERE url=? OR (chat IS NOT NULL AND chat=?)", channel["url"], channel["chat"])
            if current is None:
                ids[channel["id"]] = self.insert_keep_id("channels", channel)
                result["channels"] += 1
            else:
                ids[channel["id"]] = current
                if rebuilt:
                    self.dst.execute(
                        "UPDATE channels SET title=?, active=? WHERE id=?", (channel["title"], channel["active"], current)
                    )
        for ack in self.rows("channel_acks"):
            if ack["channel_id"] in ids:
                self.insert("channel_acks", {**ack, "channel_id": ids[ack["channel_id"]]}, "INSERT OR IGNORE")

    def reindex(self, item_id: int) -> None:
        cur = self.dst.execute("SELECT * FROM items WHERE id=?", (item_id,))
        row = dict(zip([d[0] for d in cur.description], cur.fetchone()))
        values, blob = index_values(row)
        self.dst.execute("UPDATE items SET search_blob=? WHERE id=?", (blob, item_id))
        self.dst.execute("DELETE FROM items_fts WHERE rowid=?", (item_id,))
        self.dst.execute(
            "INSERT INTO items_fts(rowid, title, tags, caption, transcript, glossary) VALUES (?,?,?,?,?,?)", (item_id, *values)
        )


def _restore(live_path: str, backup_path: str) -> dict[str, int]:
    src = _open_readonly(backup_path)
    dst = sqlite3.connect(live_path, timeout=20, isolation_level=None)
    try:
        dst.execute("BEGIN IMMEDIATE")
        try:
            result = _Restorer(src, dst).run()
        except BaseException:
            dst.execute("ROLLBACK")
            raise
        dst.execute("COMMIT")
        return result
    finally:
        dst.close()
        src.close()


async def restore_backup(db: Database, backup_path: str) -> dict[str, int]:
    return await asyncio.to_thread(_restore, db.path, backup_path)
