"""Foydalanuvchini ro'yxatga olish, bloklanganlarni to'sish va majburiy obuna tekshiruvi."""
import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.enums import ChatType
from aiogram.types import CallbackQuery, Message, TelegramObject

from config import Config
from database import Database
from keyboards import subscribe_kb
from subscription import GATE_TEXT, PENDING_ITEM, missing_channels

log = logging.getLogger(__name__)


class UserMiddleware(BaseMiddleware):
    def __init__(self, db: Database, config: Config):
        self.db = db
        self.config = config

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        # Bot faqat shaxsiy chatda ishlaydi. Bu tekshiruv birinchi turishi shart: anonim admin va kanal
        # nomidan yozilgan guruh xabarlarida from_user.is_bot=True bo'ladi.
        message = event.message if isinstance(event, CallbackQuery) else event
        chat = getattr(message, "chat", None)
        if chat is not None and chat.type != ChatType.PRIVATE:
            if isinstance(event, CallbackQuery):
                await event.answer("Botdan shaxsiy chatda foydalaning.", show_alert=True)
            return None
        user = getattr(event, "from_user", None)
        if user is None or user.is_bot:
            return None

        is_admin = user.id in self.config.admin_ids
        is_new = await self.db.upsert_user(user.id, user.full_name, user.username)
        row = await self.db.get_user(user.id)
        data["user"] = row
        data["is_new_user"] = is_new
        data["is_admin"] = is_admin

        if row and row["banned"] and not is_admin:
            if isinstance(event, CallbackQuery):
                await event.answer("Siz bloklangansiz.", show_alert=True)
            elif isinstance(event, Message):
                await event.answer("Siz bloklangansiz.")
            return None

        if not is_admin:
            if isinstance(event, CallbackQuery) and (event.data or "").startswith("check_sub"):
                return await handler(event, data)
            missing = await missing_channels(data["bot"], self.db, user.id)
            if missing:
                kb = subscribe_kb(missing)
                if isinstance(event, CallbackQuery):
                    await event.answer("Avval obuna bo'ling", show_alert=True)
                    if event.message:
                        await event.message.answer(GATE_TEXT, reply_markup=kb)
                elif isinstance(event, Message):
                    payload = (event.text or "").removeprefix("/start i")
                    if (event.text or "").startswith("/start i") and payload.isdigit():
                        PENDING_ITEM[user.id] = int(payload)
                    await event.answer(GATE_TEXT, reply_markup=kb)
                return None

        return await handler(event, data)
