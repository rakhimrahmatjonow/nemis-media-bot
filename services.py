"""Handlerlar va scheduler uchun umumiy xizmatlar: fayl yuborish, obuna tekshirish, ommaviy yuborish."""
import asyncio
import logging
from typing import Any

from aiogram import Bot
from aiogram.enums import ChatMemberStatus
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.types import BufferedInputFile, InlineKeyboardMarkup

from config import Config
from database import Database
from keyboards import file_kb, item_card_kb
from utils import build_caption, build_card, chunk_text, esc

log = logging.getLogger(__name__)

_SUB_CACHE: dict[int, tuple[float, bool]] = {}
SUB_CACHE_TTL = 120.0

# Obuna bo'lmagan odam /start i12 bilan kelsa, obunadan keyin shu kontent ochiladi
PENDING_ITEM: dict[int, int] = {}


# ---------------------------------------------------------------------- obuna
async def is_subscribed(bot: Bot, config: Config, user_id: int) -> tuple[bool, list[str]]:
    """Majburiy kanallarga obunani tekshiradi. Qaytaradi: (hammasiga obunami, obuna bo'lmagan kanallar)."""
    if not config.required_channels or user_id in config.admin_ids:
        return True, []
    loop = asyncio.get_running_loop()
    cached = _SUB_CACHE.get(user_id)
    if cached and loop.time() - cached[0] < SUB_CACHE_TTL and cached[1]:
        return True, []
    missing: list[str] = []
    for channel in config.required_channels:
        try:
            member = await bot.get_chat_member(chat_id=channel, user_id=user_id)
        except (TelegramBadRequest, TelegramForbiddenError) as exc:
            # Bot kanalda admin emas yoki kanal topilmadi: foydalanuvchini to'smaymiz, faqat log yozamiz.
            log.warning("Obunani tekshirib bo'lmadi (%s): %s", channel, exc)
            continue
        status = member.status
        if status in (ChatMemberStatus.LEFT, ChatMemberStatus.KICKED):
            missing.append(channel)
        elif status == ChatMemberStatus.RESTRICTED and not getattr(member, "is_member", True):
            missing.append(channel)
    ok = not missing
    _SUB_CACHE[user_id] = (loop.time(), ok)
    return ok, missing


def forget_subscription(user_id: int) -> None:
    _SUB_CACHE.pop(user_id, None)


# ---------------------------------------------------------------------- adminlarga xabar
async def check_channels(bot: Bot, config: Config) -> list[str]:
    """Bot a'zolikni tekshira olmaydigan kanallar (admin emas yoki nomi noto'g'ri)."""
    me = await bot.me()
    broken = []
    for channel in config.required_channels:
        try:
            member = await bot.get_chat_member(chat_id=channel, user_id=me.id)
            if member.status != ChatMemberStatus.ADMINISTRATOR:
                broken.append(channel)
        except (TelegramBadRequest, TelegramForbiddenError):
            broken.append(channel)
    return broken


async def notify_admins(
    bot: Bot, config: Config, text: str, reply_markup: InlineKeyboardMarkup | None = None
) -> None:
    for admin_id in config.admin_ids:
        try:
            await bot.send_message(admin_id, text, reply_markup=reply_markup)
        except (TelegramBadRequest, TelegramForbiddenError) as exc:
            log.warning("Adminga (%s) xabar yuborib bo'lmadi: %s", admin_id, exc)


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
