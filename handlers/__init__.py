from aiogram import Router

from . import admin, channel, inline, library, menu, requests, search


def build_router() -> Router:
    """Routerlar tartibi muhim: menyu tugmalari avval, matn bo'yicha qidiruv (fallback) eng oxirida."""
    root = Router(name="root")
    root.include_router(menu.router)
    root.include_router(requests.router)
    root.include_router(admin.router)
    root.include_router(channel.router)
    root.include_router(library.router)
    root.include_router(inline.router)
    root.include_router(search.router)
    return root
