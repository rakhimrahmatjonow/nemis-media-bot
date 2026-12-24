"""Foydalanuvchini ro'yxatga olish, bloklanganlarni to'sish va majburiy obuna tekshiruvi."""
import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Bot
from aiogram.types import CallbackQuery, Message, TelegramObject

from config import Config
from database import Database
from keyboards import subscribe_kb
from services import PENDING_ITEM, is_subscribed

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
        user = getattr(event, "from_user", None)
        if user is None or user.is_bot:
            return await handler(event, data)
        if isinstance(event, Message) and event.chat.type != "private":
            return None  # guruhlarda ishlamaymiz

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

        if not is_admin and self.config.required_channels:
            if isinstance(event, CallbackQuery) and event.data == "check_sub":
                return await handler(event, data)
            bot: Bot = data["bot"]
            ok, missing = await is_subscribed(bot, self.config, user.id)
            if not ok:
                text = (
                    "📢 Botdan foydalanish uchun quyidagi kanallarga obuna bo'ling, "
                    "so'ng «Tekshirish» tugmasini bosing:"
                )
                if isinstance(event, CallbackQuery):
                    await event.answer("Avval kanallarga obuna bo'ling", show_alert=True)
                    if event.message:
                        await event.message.answer(text, reply_markup=subscribe_kb(missing))
                elif isinstance(event, Message):
                    payload = (event.text or "").removeprefix("/start i")
                    if (event.text or "").startswith("/start i") and payload.isdigit():
                        PENDING_ITEM[user.id] = int(payload)
                    await event.answer(text, reply_markup=subscribe_kb(missing))
                return None

        return await handler(event, data)
