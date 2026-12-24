"""/start, asosiy menyu tugmalari, sozlamalar, daraja tanlash va obunani tekshirish.

Menyu tugmalari ham, /cancel ham har qanday holatda (FSM) ishlaydi: avval holat tozalanadi.
"""
from aiogram import F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from config import Config
from database import Database
from keyboards import (
    BTN_ADMIN,
    BTN_FAVS,
    BTN_LIBRARY,
    BTN_NEW,
    BTN_POPULAR,
    BTN_RANDOM,
    BTN_REQUEST,
    BTN_SEARCH,
    BTN_SETTINGS,
    BTN_SUGGEST,
    level_pick_kb,
    main_menu,
    settings_kb,
    subscribe_kb,
)
from services import send_item_card
from subscription import GATE_TEXT, PENDING_ITEM, forget_subscription, missing_channels

from .admin import send_admin_panel
from .library import render_categories, render_favorites, render_top, safe_edit
from .requests import start_request, start_suggest
from utils import LEVELS, bot_username, esc, trim

router = Router(name="menu")

WELCOME = (
    "👋 Salom, <b>{name}</b>!\n\n"
    "Bu — nemis tili o'rganuvchilar uchun kutubxona: <b>darsliklar, kinolar, podcast va musiqalar</b>.\n\n"
    "🔎 Istalgan <b>nom yoki so'z</b>ni yozing — men sarlavha, tavsif (caption), teglar va matnlar ichidan qidiraman.\n"
    "📚 Yoki «Kutubxona» orqali bo'limlarni ko'ring."
)

HELP = (
    "ℹ️ <b>Yordam</b>\n\n"
    "🔎 <b>Qidiruv</b> — nom yoki so'z yozing. Umlautsiz ham topiladi: <i>uber</i> → Über, <i>strasse</i> → Straße.\n"
    "📚 <b>Kutubxona</b> — bo'limlar va daraja (A1–C1) bo'yicha filtr.\n"
    "⭐ <b>Saqlanganlar</b> — keyin ko'rish uchun belgilab qo'ying.\n"
    "📃 <b>Matn / 🔤 So'zlar</b> — ba'zi kontentlarda subtitr va muhim so'zlar bor.\n"
    "🙋 <b>So'rov</b> — topilmagan kontentni so'rang.\n"
    "📤 <b>Taklif</b> — o'zingizdagi foydali fayllarni yuboring, admin tekshirib qo'shadi.\n"
    "📨 Istalgan chatda <code>@bot_nomi so'z</code> yozib, kontentni do'stingizga ulashing.\n\n"
    "Bekor qilish: /cancel"
)


# ---------------------------------------------------------------------- /start, /help, /cancel
@router.message(CommandStart())
async def cmd_start(
    message: Message,
    command: CommandObject,
    state: FSMContext,
    db: Database,
    is_admin: bool,
    is_new_user: bool,
) -> None:
    await state.clear()
    payload = (command.args or "").strip()
    if payload.startswith("i") and payload[1:].isdigit():
        item = await db.get_item(int(payload[1:]))
        if item and (item["status"] == "approved" or is_admin):
            await message.answer("👇", reply_markup=main_menu(is_admin))
            await send_item_card(message.bot, message.chat.id, db, item, message.from_user.id, is_admin)
            return
    await message.answer(WELCOME.format(name=esc(message.from_user.first_name)), reply_markup=main_menu(is_admin))
    if is_new_user:
        await message.answer(
            "🎚 Nemis tili darajangizni tanlang — tavsiyalar shunga moslanadi (keyin sozlamalardan o'zgartirish mumkin):",
            reply_markup=level_pick_kb(None, with_skip=True),
        )


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(HELP.replace("@bot_nomi", f"@{bot_username()}"))


@router.message(Command("menu"))
async def cmd_menu(message: Message, state: FSMContext, is_admin: bool) -> None:
    await state.clear()
    await message.answer("Asosiy menyu 👇", reply_markup=main_menu(is_admin))


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext, is_admin: bool) -> None:
    current = await state.get_state()
    await state.clear()
    await message.answer(
        "❌ Bekor qilindi." if current else "Bekor qilinadigan narsa yo'q.", reply_markup=main_menu(is_admin)
    )


# ---------------------------------------------------------------------- menyu tugmalari
@router.message(F.text == BTN_SEARCH)
async def btn_search(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "🔎 Qidirmoqchi bo'lgan <b>nom yoki so'z</b>ni yozing.\n\n"
        "Masalan: <i>Menschen A1</i>, <i>Good Bye Lenin</i>, <i>Kühlschrank</i>"
    )


@router.message(F.text == BTN_LIBRARY)
async def btn_library(message: Message, state: FSMContext, db: Database) -> None:
    await state.clear()
    text, kb = await render_categories(db)
    await message.answer(text, reply_markup=kb)


@router.message(F.text == BTN_NEW)
async def btn_new(message: Message, state: FSMContext, db: Database, config: Config) -> None:
    await state.clear()
    text, kb = await render_top(db, config, "new", 0)
    await message.answer(text, reply_markup=kb)


@router.message(F.text == BTN_POPULAR)
async def btn_popular(message: Message, state: FSMContext, db: Database, config: Config) -> None:
    await state.clear()
    text, kb = await render_top(db, config, "popular", 0)
    await message.answer(text, reply_markup=kb)


@router.message(F.text == BTN_FAVS)
async def btn_favorites(message: Message, state: FSMContext, db: Database, config: Config) -> None:
    await state.clear()
    text, kb = await render_favorites(db, config, message.from_user.id, 0)
    await message.answer(text, reply_markup=kb)


@router.message(F.text == BTN_RANDOM)
async def btn_random(message: Message, state: FSMContext, db: Database, user: dict, is_admin: bool) -> None:
    await state.clear()
    item = await db.random_item(user.get("level"))
    if not item:
        await message.answer("Hozircha kontent yo'q.")
        return
    await send_item_card(message.bot, message.chat.id, db, item, message.from_user.id, is_admin)


@router.message(F.text == BTN_REQUEST)
async def btn_request(message: Message, state: FSMContext) -> None:
    await start_request(message, state)


@router.message(F.text == BTN_SUGGEST)
async def btn_suggest(message: Message, state: FSMContext, db: Database) -> None:
    await start_suggest(message, state, db)


@router.message(F.text == BTN_SETTINGS)
async def btn_settings(message: Message, state: FSMContext, db: Database, config: Config) -> None:
    await state.clear()
    user = await db.get_user(message.from_user.id)
    await message.answer("⚙️ <b>Sozlamalar</b>", reply_markup=settings_kb(user, config.admin_link))


@router.message(F.text == BTN_ADMIN)
async def btn_admin(message: Message, state: FSMContext, db: Database, is_admin: bool) -> None:
    await state.clear()
    if is_admin:
        await send_admin_panel(message, db)


# ---------------------------------------------------------------------- sozlamalar callbacklari
@router.callback_query(F.data == "ntf")
async def cb_notify(call: CallbackQuery, db: Database, config: Config) -> None:
    enabled = await db.toggle_notify(call.from_user.id)
    await call.answer("🔔 Yangiliklar yoqildi" if enabled else "🔕 Yangiliklar o'chirildi")
    user = await db.get_user(call.from_user.id)
    await safe_edit(call.message, "⚙️ <b>Sozlamalar</b>", settings_kb(user, config.admin_link))


@router.callback_query(F.data == "lvlmenu")
async def cb_level_menu(call: CallbackQuery, user: dict) -> None:
    await call.answer()
    await safe_edit(call.message, "🎚 Darajangizni tanlang:", level_pick_kb(user.get("level")))


@router.callback_query(F.data.startswith("lvl:"))
async def cb_set_level(call: CallbackQuery, db: Database, config: Config) -> None:
    value = call.data.split(":")[1]
    level = value if value in LEVELS else None
    await db.set_level(call.from_user.id, level)
    await call.answer("Saqlandi ✅")
    if level:
        await safe_edit(call.message, f"✅ Darajangiz: <b>{level}</b>. Tasodifiy tavsiyalar shunga moslanadi.", None)
    else:
        await safe_edit(call.message, "Daraja tanlanmadi. Istasangiz keyin ⚙️ Sozlamalardan tanlaysiz.", None)


@router.callback_query(F.data.startswith("check_sub"))
async def cb_check_subscription(call: CallbackQuery, db: Database, is_admin: bool) -> None:
    """«Obuna bo'ldim»: tekshirib bo'lmaydigan havolalarga ishonamiz, qolganlarini haqiqatan tekshiramiz."""
    user_id = call.from_user.id
    trusted = [int(x) for x in call.data.partition(":")[2].split(".") if x.isdigit()]
    if trusted and not is_admin:
        await db.ack_channels(user_id, trusted)
    forget_subscription(user_id)
    missing = [] if is_admin else await missing_channels(call.bot, db, user_id)
    if missing:
        names = ", ".join(trim(c["title"], 30) for c in missing)
        await call.answer(trim(f"Hali obuna bo'lmagansiz: {names}", 190), show_alert=True)
        await safe_edit(call.message, GATE_TEXT, subscribe_kb(missing))
        return
    await call.answer("Rahmat! ✅")
    try:
        await call.message.delete()
    except Exception:  # noqa: BLE001
        pass
    await call.message.answer(
        WELCOME.format(name=esc(call.from_user.first_name)), reply_markup=main_menu(is_admin)
    )
    item = await db.get_item(PENDING_ITEM.pop(call.from_user.id, 0))
    if item and item["status"] == "approved":
        await send_item_card(call.bot, call.message.chat.id, db, item, call.from_user.id, is_admin)
