"""Handlerlar va scheduler uchun umumiy xizmatlar: fayl yuborish, obuna tekshirish, ommaviy yuborish."""
import asyncio
import logging
import os
from datetime import datetime
from typing import Any

import pytz
from aiogram import Bot
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.types import BufferedInputFile, InlineKeyboardMarkup

from config import Config
from database import Database
from keyboards import file_kb, item_card_kb
from restore import count_content
from utils import build_caption, build_card, chunk_text, esc

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------- adminlarga xabar
async def notify_admins(
    bot: Bot, config: Config, text: str, reply_markup: InlineKeyboardMarkup | None = None
) -> None:
    for admin_id in config.admin_ids:
        try:
            await bot.send_message(admin_id, text, reply_markup=reply_markup)
        except (TelegramBadRequest, TelegramForbiddenError) as exc:
            log.warning("Adminga (%s) xabar yuborib bo'lmadi: %s", admin_id, exc)


# ---------------------------------------------------------------------- baza saqlanishi
VOLUME_WARNING = (
    "🚨 <b>Railway'da Volume ulanmagan!</b> Keyingi deploy yoki qayta ishga tushishda baza yana o'chib ketadi.\n"
    "Loyiha ekrani → + Create → Volume → shu bot xizmati → mount path: <code>/data</code>"
)


def backup_name(config: Config) -> str:
    return f"nemis_bot_{datetime.now(pytz.timezone(config.timezone)):%Y-%m-%d}.db"


async def backup_caption(db: Database, title: str) -> str:
    users = len(await db.all_active_user_ids())
    _, items = await db.list_items(status=None, limit=1)
    return f"💾 {title}: {users} foydalanuvchi, {items} fayl\nTiklash uchun shu faylni botga yuboring."


async def storage_notice(bot: Bot, db: Database, config: Config) -> None:
    """Ishga tushganda: baza saqlanmaydigan joyda yoki bo'sh bo'lsa, adminga darhol aytamiz."""
    lines = [VOLUME_WARNING] if config.volume_missing else []
    _, items = await db.list_items(status=None, limit=1)
    if not items:
        lines.append("📭 <b>Bazada birorta ham fayl yo'q.</b> Zaxira bo'lsa, <code>.db</code> faylni shu yerga yuboring.")
        folder = os.path.dirname(os.path.abspath(config.db_path))
        for name in sorted(os.listdir(folder)):
            other = os.path.join(folder, name)
            if name.endswith(".db") and not os.path.samefile(other, config.db_path):
                found_users, found_items = await asyncio.to_thread(count_content, other)
                if found_items:
                    lines.append(
                        f"💡 Shu yerda boshqa baza topildi: {found_users} foydalanuvchi, {found_items} fayl. "
                        f"Qaytarish uchun Railway → Variables: <code>DB_PATH={esc(other)}</code>"
                    )
    if lines:
        await notify_admins(bot, config, "\n\n".join(lines))


# ---------------------------------------------------------------------- kontent yuborish
async def send_item_card(bot: Bot, chat_id: int, db: Database, item: dict[str, Any], user_id: int, is_admin: bool) -> None:
    fav = await db.is_favorite(user_id, item["id"])
    await bot.send_message(chat_id, build_card(item), reply_markup=item_card_kb(item, fav, is_admin))


async def send_item_file(bot: Bot, chat_id: int, db: Database, item: dict[str, Any], user_id: int) -> bool:
    """Faylni (yoki havolani) yuboradi, yuklab olishlar sonini oshiradi."""
    fav = await db.is_favorite(user_id, item["id"])
    kb = file_kb(item, fav)
    caption = build_caption(item)
    kind = item["kind"]
    try:
        if kind == "video":
            await bot.send_video(chat_id, item["file_id"], caption=caption, reply_markup=kb, supports_streaming=True)
        elif kind == "audio":
            await bot.send_audio(chat_id, item["file_id"], caption=caption, reply_markup=kb)
        elif kind == "voice":
            await bot.send_voice(chat_id, item["file_id"], caption=caption, reply_markup=kb)
        elif kind == "link":
            await bot.send_message(chat_id, caption, reply_markup=kb)
        else:
            await bot.send_document(chat_id, item["file_id"], caption=caption, reply_markup=kb)
    except TelegramBadRequest as exc:
        log.error("Fayl yuborilmadi (item %s): %s", item["id"], exc)
        return False
    await db.register_download(user_id, item["id"])
    return True


async def send_long_text(bot: Bot, chat_id: int, title: str, text: str, filename: str) -> None:
    """Qisqa matnni xabar sifatida, juda uzunini .txt fayl sifatida yuboradi."""
    text = text.strip()
    if len(text) > 12000:
        await bot.send_document(
            chat_id,
            BufferedInputFile(text.encode("utf-8"), filename=filename),
            caption=f"{esc(title)}",
        )
        return
    chunks = chunk_text(text)
    for index, chunk in enumerate(chunks):
        prefix = f"<b>{esc(title)}</b>\n\n" if index == 0 else ""
        await bot.send_message(chat_id, prefix + esc(chunk))


# ---------------------------------------------------------------------- ommaviy yuborish
async def _safe_call(coro_factory, db: Database, user_id: int) -> bool:
    """Bitta yuborishni bajaradi. Bloklagan foydalanuvchini faol emas deb belgilaydi."""
    for attempt in range(2):
        try:
            await coro_factory()
            return True
        except TelegramRetryAfter as exc:
            await asyncio.sleep(exc.retry_after + 1)
        except TelegramForbiddenError:
            await db.mark_inactive(user_id)
            return False
        except TelegramBadRequest as exc:
            log.warning("Yuborilmadi (%s): %s", user_id, exc)
            return False
    return False


async def broadcast_text(
    bot: Bot, db: Database, user_ids: list[int], text: str, reply_markup: InlineKeyboardMarkup | None = None
) -> tuple[int, int]:
    sent = failed = 0
    for user_id in user_ids:
        ok = await _safe_call(lambda uid=user_id: bot.send_message(uid, text, reply_markup=reply_markup), db, user_id)
        sent += 1 if ok else 0
        failed += 0 if ok else 1
        await asyncio.sleep(0.05)
    return sent, failed


async def broadcast_copy(
    bot: Bot, db: Database, user_ids: list[int], from_chat_id: int, message_id: int
) -> tuple[int, int]:
    sent = failed = 0
    for user_id in user_ids:
        ok = await _safe_call(
            lambda uid=user_id: bot.copy_message(uid, from_chat_id=from_chat_id, message_id=message_id), db, user_id
        )
        sent += 1 if ok else 0
        failed += 0 if ok else 1
        await asyncio.sleep(0.05)
    return sent, failed


# ---------------------------------------------------------------------- fon vazifalari
_BACKGROUND: set[asyncio.Task] = set()


def spawn(coro) -> asyncio.Task:
    """Fon vazifasini ishga tushiradi va uni axlat yig'uvchidan saqlab turadi."""
    task = asyncio.create_task(coro)
    _BACKGROUND.add(task)
    task.add_done_callback(_BACKGROUND.discard)
    return task


async def announce_item(bot: Bot, db: Database, item: dict[str, Any]) -> tuple[int, int]:
    """Yangi kontent haqida yangiliklarni yoqqan foydalanuvchilarga xabar beradi."""
    from keyboards import view_item_kb  # kech import: sikldan qochish uchun
    from utils import KIND_EMOJI, meta_line

    users = await db.notify_user_ids()
    emoji = KIND_EMOJI.get(item["kind"], "📄")
    text = f"🆕 <b>Yangi kontent</b>\n\n{emoji} <b>{esc(item['title'])}</b>"
    meta = meta_line(item)
    if meta:
        text += f"\n{meta}"
    return await broadcast_text(bot, db, [u["user_id"] for u in users], text, view_item_kb(item["id"]))
