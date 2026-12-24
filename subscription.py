"""Majburiy kanallar va havolalar.

Ikki xil ishlaydi va o'zi aniqlaydi:
- bot kanalda ADMIN bo'lsa, a'zolik har safar haqiqatan tekshiriladi;
- bot admin bo'lmasa (boshqa bot, begona kanal, sayt), havola bir marta ko'rsatiladi va
  foydalanuvchi «Obuna bo'ldim» desa, unga ishoniladi.
"""
import asyncio
import logging
import re
from typing import Any
from urllib.parse import parse_qs, urlsplit

from aiogram import Bot
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNotFound,
)
from aiogram.types import Message

from config import Config
from database import Database

log = logging.getLogger(__name__)

MAX_CHANNELS = 10
SUB_CACHE_TTL = 120.0  # obunasi tasdiqlangan odamni shuncha soniya qayta tekshirmaymiz
ADMIN_CACHE_TTL = 300.0  # bot kanalda adminmi

_SUB_CACHE: dict[int, float] = {}
_ADMIN_CACHE: dict[str, tuple[float, bool]] = {}

# Obuna bo'lmagan odam /start i12 bilan kelsa, obunadan keyin shu kontent ochiladi
PENDING_ITEM: dict[int, int] = {}

GATE_TEXT = (
    "📢 Botdan foydalanish uchun quyidagilarga obuna bo'ling, "
    "so'ng «✅ Obuna bo'ldim» tugmasini bosing:"
)

NO_ACCESS = (TelegramBadRequest, TelegramForbiddenError, TelegramNotFound)


# ---------------------------------------------------------------------- tekshiruv
async def bot_is_admin(bot: Bot, chat: str | None, fresh: bool = False) -> bool | None:
    """True/False: bot kanalda adminmi. None: Telegram vaqtincha javob bermadi."""
    if not chat:
        return False
    now = asyncio.get_running_loop().time()
    cached = _ADMIN_CACHE.get(chat)
    if cached and not fresh and now - cached[0] < ADMIN_CACHE_TTL:
        return cached[1]
    try:
        member = await bot.get_chat_member(chat_id=chat, user_id=bot.id)
        result = member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR)
    except NO_ACCESS:
        result = False
    except TelegramAPIError as exc:
        log.warning("Kanal holatini bilib bo'lmadi (%s): %s", chat, exc)
        return cached[1] if cached else None
    _ADMIN_CACHE[chat] = (now, result)
    return result


async def _is_member(bot: Bot, chat: str, user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id=chat, user_id=user_id)
    except TelegramAPIError as exc:
        # Telegram xatosi uchun foydalanuvchini to'smaymiz
        log.warning("Obunani tekshirib bo'lmadi (%s): %s", chat, exc)
        return True
    if member.status in (ChatMemberStatus.LEFT, ChatMemberStatus.KICKED):
        return False
    return member.status != ChatMemberStatus.RESTRICTED or getattr(member, "is_member", True)


async def missing_channels(bot: Bot, db: Database, user_id: int) -> list[dict[str, Any]]:
    """Foydalanuvchiga ko'rsatilishi kerak bo'lgan kanal/havolalar. Bo'sh ro'yxat: yo'l ochiq."""
    now = asyncio.get_running_loop().time()
    if now - _SUB_CACHE.get(user_id, -SUB_CACHE_TTL) < SUB_CACHE_TTL:
        return []
    channels = await db.list_channels(active_only=True)
    acked = await db.acked_channels(user_id) if channels else set()
    missing = []
    for channel in channels:
        is_admin = await bot_is_admin(bot, channel["chat"])
        if is_admin is None:
            continue
        if is_admin:
            if not await _is_member(bot, channel["chat"], user_id):
                missing.append({**channel, "trust": False})
        elif channel["id"] not in acked:
            missing.append({**channel, "trust": True})
    if not missing:
        if len(_SUB_CACHE) > 10_000:
            _SUB_CACHE.clear()
        _SUB_CACHE[user_id] = now
    return missing


def forget_subscription(user_id: int | None = None) -> None:
    """Bitta foydalanuvchi yoki (kanallar o'zgarganda) hamma uchun keshni tozalaydi."""
    if user_id is None:
        _SUB_CACHE.clear()
    else:
        _SUB_CACHE.pop(user_id, None)


# ---------------------------------------------------------------------- admin kiritgan havolani tushunish
USERNAME_RE = re.compile(r"[A-Za-z]\w{3,31}")
_ID_RE = re.compile(r"(?<!\S)-100\d{5,}(?!\S)")
_URL_RE = re.compile(r"(?<!\S)(?:https?://|(?:t|telegram)\.me/)[^\s<>\"]+", re.IGNORECASE)
_AT_RE = re.compile(r"(?<!\S)@([A-Za-z]\w{3,31})(?!\S)")


def _from_username(username: str) -> dict[str, Any]:
    is_bot = username.lower().endswith("bot")  # Telegram'da faqat botlar nomi "bot" bilan tugaydi
    return {"chat": None if is_bot else f"@{username}", "url": f"https://t.me/{username}", "title": f"@{username}"}


def _from_url(url: str) -> dict[str, Any]:
    if not url.lower().startswith("http"):
        url = f"https://{url}"
    parts = urlsplit(url)
    host = parts.netloc.lower().removeprefix("www.")
    if host not in ("t.me", "telegram.me"):
        return {"chat": None, "url": url, "title": host}
    segments = [s for s in parts.path.split("/") if s]
    if segments and segments[0] == "s":  # t.me/s/kanal - veb ko'rinish
        segments = segments[1:]
    if len(segments) >= 2 and segments[0] == "c" and segments[1].isdigit():  # yopiq kanal posti
        return {"chat": f"-100{segments[1]}", "url": None, "title": ""}
    if not segments or not USERNAME_RE.fullmatch(segments[0]) or segments[0].lower() in ("joinchat", "addlist"):
        return {"chat": None, "url": url, "title": "Telegram kanal"}
    result = _from_username(segments[0])
    if result["chat"] is None or parse_qs(parts.query, keep_blank_values=True):
        # bot yoki referal havola: ?start=... qismi yo'qolmasin
        result["url"] = url
    return result


def parse_channel_input(text: str) -> dict[str, Any] | None:
    """'@kanal', 't.me/kanal', 't.me/bot?start=ref Nomi', '-100123 https://t.me/+abc' ko'rinishlarini tushunadi."""
    text = (text or "").strip()
    rest = text
    result: dict[str, Any] | None = None
    if match := _URL_RE.search(rest):
        result = _from_url(match.group(0).rstrip(".,;)"))
        rest = rest.replace(match.group(0), " ", 1)
    elif match := _AT_RE.search(rest):
        result = _from_username(match.group(1))
        rest = rest.replace(match.group(0), " ", 1)
    if match := _ID_RE.search(rest):
        result = {**(result or {"url": None, "title": ""}), "chat": match.group(0)}
        rest = rest.replace(match.group(0), " ", 1)
    if result is None:
        return None
    custom = re.sub(r"\s+", " ", rest).strip(" -–—|:")
    return {**result, "custom_title": custom[:60]}


def parse_channel_message(message: Message) -> dict[str, Any] | None:
    """Kanaldan forward qilingan post yoki matn."""
    origin = message.forward_origin
    chat = getattr(origin, "chat", None)
    if chat is not None:
        url = f"https://t.me/{chat.username}" if chat.username else None
        return {"chat": str(chat.id), "url": url, "title": chat.title or "", "custom_title": ""}
    sender = getattr(origin, "sender_user", None)
    if sender is not None and sender.is_bot and sender.username:
        return {**_from_username(sender.username), "chat": None, "custom_title": ""}
    return parse_channel_input(message.text or message.caption or "")


async def add_channel(bot: Bot, db: Database, parsed: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """Kanalni bazaga qo'shadi. Qaytaradi: (kanal, '') yoki (None, xato matni)."""
    chat, url, title = parsed["chat"], parsed["url"], parsed["title"]
    if chat:
        try:
            info = await bot.get_chat(chat)
            if info.type == ChatType.PRIVATE:
                chat = None
            else:
                chat, title = str(info.id), info.title or title
                if not url:
                    url = f"https://t.me/{info.username}" if info.username else info.invite_link
                if not url:
                    url = (await bot.create_chat_invite_link(chat, name="Majburiy obuna")).invite_link
        except TelegramAPIError as exc:
            log.info("Kanal ma'lumoti olinmadi (%s): %s", chat, exc)
    if not url:
        return None, (
            "Bu yopiq kanal, havolasini topa olmadim. ID va taklif havolasini birga yuboring:\n"
            "<code>-1001234567890 https://t.me/+AbCdEf</code>"
        )
    existing = await db.list_channels()
    if any(c["url"] == url or (chat and c["chat"] == chat) for c in existing):
        return None, "Bu havola ro'yxatda allaqachon bor."
    if len(existing) >= MAX_CHANNELS:
        return None, f"Ko'pi bilan {MAX_CHANNELS} ta havola qo'shish mumkin. Avval bittasini o'chiring."
    channel_id = await db.add_channel(chat, url, parsed.get("custom_title") or title or "Kanal")
    forget_subscription()
    return await db.get_channel(channel_id), ""


async def seed_channels(bot: Bot, db: Database, config: Config) -> None:
    """REQUIRED_CHANNELS faqat birinchi marta bazaga o'tadi. Keyin hammasi admin paneldan boshqariladi."""
    if await db.get_setting("channels_seeded") == "1":
        return
    for raw in config.required_channels:
        parsed = parse_channel_input(raw if raw.startswith(("@", "-", "http")) or "/" in raw else f"@{raw}")
        if not parsed:
            log.warning("REQUIRED_CHANNELS ichida tushunarsiz qiymat: %s", raw)
            continue
        _, error = await add_channel(bot, db, parsed)
        if error:
            log.warning("Kanal qo'shilmadi (%s): %s", raw, error)
    await db.set_setting("channels_seeded", "1")
