import logging

from aiogram import Router
from aiogram.types import ErrorEvent

from . import admin, channel, inline, library, menu, requests, required, search


log = logging.getLogger(__name__)


async def on_error(event: ErrorEvent) -> bool:
    """Kutilmagan xato: logga yoziladi, foydalanuvchi javobsiz qolmaydi."""
    log.error("Handler xatosi", exc_info=event.exception)
    try:
        if event.update.callback_query:
            await event.update.callback_query.answer("⚠️ Xatolik yuz berdi. Qayta urinib ko'ring.", show_alert=True)
        elif event.update.message:
            await event.update.message.answer("⚠️ Xatolik yuz berdi. Qayta urinib ko'ring.")
    except Exception:  # noqa: BLE001
        log.warning("Xato haqida foydalanuvchiga xabar berilmadi")
    return True


def build_router() -> Router:
    """Routerlar tartibi muhim: menyu tugmalari avval, matn bo'yicha qidiruv (fallback) eng oxirida."""
    root = Router(name="root")
    root.errors.register(on_error)
    root.include_router(menu.router)
    root.include_router(requests.router)
    root.include_router(admin.router)
    root.include_router(required.router)
    root.include_router(channel.router)
    root.include_router(library.router)
    root.include_router(inline.router)
    root.include_router(search.router)
    return root
