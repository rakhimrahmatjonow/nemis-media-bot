"""Nemis tili media-kutubxona boti: kirish nuqtasi."""
import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BotCommand,
    BotCommandScopeAllChatAdministrators,
    BotCommandScopeAllGroupChats,
    BotCommandScopeAllPrivateChats,
    BotCommandScopeDefault,
)

from config import Config, load_config
from database import Database
from handlers import build_router
from middlewares import UserMiddleware
from scheduler import setup_scheduler
from services import storage_notice
from subscription import seed_channels
from utils import set_bot_username

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
log = logging.getLogger("main")


async def main() -> None:
    config = load_config()
    if not config.admin_ids:
        log.warning("ADMIN_IDS bo'sh! Admin panel ishlamaydi. Railway Variables'ga ADMIN_IDS qo'shing.")

    db = Database(config.db_path)
    await db.connect()
    log.info("Baza: %s", config.db_path)
    try:
        await run(config, db)
    finally:
        # Baza yopilmasa jarayon osilib qoladi va Railway botni qayta ishga tushira olmaydi
        await db.close()


async def run(config: Config, db: Database) -> None:
    bot = Bot(token=config.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    me = await bot.get_me()
    set_bot_username(me.username)
    log.info("Bot: @%s", me.username)

    await bot.set_my_commands([
        BotCommand(command="start", description="Botni boshlash"),
        BotCommand(command="menu", description="Asosiy menyu"),
        BotCommand(command="help", description="Yordam"),
        BotCommand(command="cancel", description="Bekor qilish"),
    ], scope=BotCommandScopeAllPrivateChats())
    # Guruhlarda «/» menyusida bot buyruqlari chiqmasin (eski bot qoldirganlari ham tozalanadi)
    for scope in (BotCommandScopeDefault(), BotCommandScopeAllGroupChats(), BotCommandScopeAllChatAdministrators()):
        await bot.delete_my_commands(scope=scope)
    await seed_channels(bot, db, config)
    if config.volume_missing:
        log.error("Volume ulanmagan: baza keyingi deployda o'chib ketadi!")
    await storage_notice(bot, db, config)

    dp = Dispatcher(storage=MemoryStorage(), db=db, config=config)
    middleware = UserMiddleware(db, config)
    dp.message.outer_middleware(middleware)
    dp.callback_query.outer_middleware(middleware)
    dp.include_router(build_router())

    scheduler = setup_scheduler(bot, db, config)
    scheduler.start()

    try:
        await bot.delete_webhook(drop_pending_updates=False)  # deploy paytida kelgan xabar/kanal postlari yo'qolmasin
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        scheduler.shutdown(wait=False)
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        log.info("To'xtatildi.")
