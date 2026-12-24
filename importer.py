"""Eski botning (german-lms-bot) bazasidan foydalanuvchi, PDF va saqlanganlarni ko'chirish.

Takror ishga tushirsa ham xavfsiz: borlari qayta qo'shilmaydi. Fayllar file_id orqali ishlaydi,
shuning uchun yangi bot ESKI BOT TOKENI bilan ishlashi shart.
"""
import asyncio
import re
import sqlite3
from pathlib import Path
from typing import Any

from database import Database
from textsearch import normalize
from utils import LEVELS

REQUIRED_TABLES = {"users", "books", "categories", "user_progress", "saved_books"}
HEADING_RE = re.compile(r"^\W*\d+\s*-\s*BO\W?LIM\s*:\s*(.+)$", re.IGNORECASE)


class NotOldDatabase(Exception):
    """Fayl eski bot bazasi emas."""


def _read_old(path: str) -> dict[str, list[dict[str, Any]]]:
    conn = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro&immutable=1", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not REQUIRED_TABLES <= names:
            raise NotOldDatabase("kerakli jadvallar yo'q")
        return {t: [dict(r) for r in conn.execute(f"SELECT * FROM {t}")] for t in REQUIRED_TABLES}
    except sqlite3.DatabaseError as exc:
        raise NotOldDatabase(str(exc)) from exc
    finally:
        conn.close()


def book_title(title: str, caption: str) -> str:
    """'1-Dars' + '📚 1-BO'LIM: ALIFBO...' -> '1-Dars: ALIFBO...' (ro'yxatda mavzu ko'rinsin)."""
    first = (caption or "").strip().split("\n", 1)[0]
    match = HEADING_RE.match(first)
    return f"{title}: {match.group(1).strip()}"[:200] if match else title[:200]


async def import_old_database(db: Database, path: str) -> dict[str, int]:
    old = await asyncio.to_thread(_read_old, path)
    result = {"users": 0, "books": 0, "favorites": 0, "banned": 0}

    # --- foydalanuvchilar (darajasi: o'rganayotgan eng yuqori daraja)
    levels: dict[int, str] = {}
    for row in old["user_progress"]:
        level = row["level"]
        if level in LEVELS and LEVELS.index(level) >= LEVELS.index(levels.get(row["user_id"], "A1")):
            levels[row["user_id"]] = level
    known = {r["user_id"] for r in await db._all("SELECT user_id FROM users")}
    for user in old["users"]:
        uid = user["user_id"]
        result["users"] += uid not in known
        result["banned"] += uid not in known and bool(user["is_blocked"])
        await db.conn.execute(
            "INSERT INTO users(user_id, full_name, username, level, banned, joined_at, last_seen) "
            "VALUES (?,?,?,?,?,COALESCE(?, datetime('now')),COALESCE(?, datetime('now'))) "
            "ON CONFLICT(user_id) DO UPDATE SET level=COALESCE(users.level, excluded.level), "
            "joined_at=MIN(users.joined_at, excluded.joined_at)",
            (uid, user["full_name"], user["username"], levels.get(uid), 1 if user["is_blocked"] else 0,
             user["joined_at"], user["last_activity_date"]),
        )
    await db.conn.commit()

    # --- bo'limlar: Grammatika -> Darsliklar, qolgan asosiy bo'limlar o'z nomi bilan
    cats = {c["id"]: c for c in old["categories"]}

    def chain(cat_id: int | None) -> list[dict[str, Any]]:
        path_: list[dict[str, Any]] = []
        while cat_id in cats and len(path_) < 10:
            path_.insert(0, cats[cat_id])
            cat_id = cats[cat_id]["parent_id"]
        return path_

    async def new_category(root: dict[str, Any] | None) -> int | None:
        name = re.sub(r"^\W+", "", root["name"]).strip() if root else ""
        if name and normalize(name) != "grammatika":
            name = name[0].upper() + name[1:]
            slug = normalize(name).replace(" ", "-")
            found = await db.get_category_by_slug(slug)
            return found["id"] if found else await db.add_category("📖" if root["type"] == "lugat" else "🗣", name)
        found = await db.get_category_by_slug("darslik")
        return found["id"] if found else None

    # Ro'yxat yangi->eski tartibda chiqadi, shuning uchun teskari qo'shamiz: 1-dars birinchi turadi
    books = sorted(
        old["books"],
        key=lambda b: ([c["sort_order"] or 0 for c in chain(b["category_id"])], b["sort_order"] or 0, b["id"]),
        reverse=True,
    )
    new_ids: dict[int, int] = {}
    for book in books:
        if not book["file_id"]:
            continue
        existing = await db._one("SELECT id FROM items WHERE file_id=?", (book["file_id"],))
        if existing:
            new_ids[book["id"]] = existing["id"]
            continue
        path_ = chain(book["category_id"])
        item_id = await db.create_item(
            category_id=await new_category(path_[0] if path_ else None),
            kind="document",
            file_id=book["file_id"],
            title=book_title(book["title"] or "Nomsiz", book["caption"] or ""),
            caption=(book["caption"] or "").strip(),
            level=next((c["name"] for c in path_ if c["name"] in LEVELS), None),
            status="approved",
            source="import",
        )
        await db._run(
            "UPDATE items SET downloads=?, created_at=COALESCE(?, created_at) WHERE id=?",
            (book["views"] or 0, book["upload_date"], item_id),
        )
        new_ids[book["id"]] = item_id
        result["books"] += 1

    # --- saqlanganlar
    for row in old["saved_books"]:
        if row["book_id"] in new_ids:
            cur = await db.conn.execute(
                "INSERT OR IGNORE INTO favorites(user_id, item_id, created_at) VALUES (?,?,COALESCE(?, datetime('now')))",
                (row["user_id"], new_ids[row["book_id"]], row["saved_at"]),
            )
            result["favorites"] += cur.rowcount
    await db.conn.commit()
    return result
