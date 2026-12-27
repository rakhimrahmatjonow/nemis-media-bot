"""Rejali vazifalar: kunlik tavsiya va baza zaxira nusxasi."""
import logging
import os
import tempfile
from collections import defaultdict

import pytz
from aiogram import Bot
from aiogram.types import FSInputFile
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from config import Config
from database import Database
from keyboards import view_item_kb
from services import backup_caption, backup_name, broadcast_text
from utils import KIND_EMOJI, esc, meta_line, trim

log = logging.getLogger(__name__)


async def daily_pick(bot: Bot, db: Database) -> None:
    """Har kuni foydalanuvchining darajasiga mos bitta tasodifiy kontentni tavsiya qiladi."""
    users = await db.notify_user_ids(seen_days=7)  # uzoq kirmaganlarni bezovta qilmaymiz
    if not users:
        return
    groups: dict[str | None, list[int]] = defaultdict(list)
    for user in users:
        groups[user["level"]].append(user["user_id"])
    for level, user_ids in groups.items():
        item = await db.random_item(level)
        if not item:
            continue
        emoji = KIND_EMOJI.get(item["kind"], "📄")
        text = f"🎁 <b>Bugungi tavsiya</b>\n\n{emoji} <b>{esc(trim(item['title'], 150))}</b>"
        meta = meta_line(item)
        if meta:
            text += f"\n{meta}"
        sent, failed = await broadcast_text(bot, db, user_ids, text, view_item_kb(item["id"], "👁 Ko'rish"))
        log.info("Kunlik tavsiya (daraja=%s): yuborildi=%s, xato=%s", level, sent, failed)


async def send_backup(bot: Bot, db: Database, config: Config) -> None:
    """Bazaning nusxasini adminlarga yuboradi (Railway Volume yo'qolsa, tiklash uchun)."""
    _, total = await db.list_items(status=None, limit=1)
    if not total:
        log.warning("Baza bo'sh, zaxira yuborilmadi: yaxshi zaxiralar orasida adashtirmasin")
        return
    path = os.path.join(tempfile.gettempdir(), "nemis_bot_backup.db")
    caption = await backup_caption(db, "Kunlik zaxira")
    try:
        await db.backup_to(path)
        for admin_id in config.admin_ids:
            try:
                await bot.send_document(admin_id, FSInputFile(path, filename=backup_name(config)), caption=caption)
            except Exception as exc:  # noqa: BLE001
                log.warning("Zaxira adminga (%s) yuborilmadi: %s", admin_id, exc)
    finally:
        if os.path.exists(path):
            os.remove(path)


def setup_scheduler(bot: Bot, db: Database, config: Config) -> AsyncIOScheduler:
    tz = pytz.timezone(config.timezone)
    scheduler = AsyncIOScheduler(timezone=tz)
    scheduler.add_job(
        daily_pick, CronTrigger(hour=config.daily_hour, minute=0, timezone=tz),
        args=[bot, db], id="daily_pick", replace_existing=True, misfire_grace_time=3600,
    )
    scheduler.add_job(
        send_backup, CronTrigger(hour=3, minute=30, timezone=tz),
        args=[bot, db, config], id="backup", replace_existing=True, misfire_grace_time=3600,
    )
    return scheduler
