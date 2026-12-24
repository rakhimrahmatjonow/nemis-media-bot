"""Foydalanuvchi so'rovlari (kino/darslik so'rash) va taklif (o'zi fayl yuborishi, admin tasdiqlaydi)."""
import logging

from aiogram import F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from config import Config
from database import Database
from keyboards import admin_item_kb, request_kb, suggest_category_kb
from parsing import extract_media, parse_caption, parse_link_text
from services import notify_admins
from utils import build_admin_card, esc, trim

from .search import LAST_QUERY

log = logging.getLogger(__name__)
router = Router(name="requests")

MAX_REQUESTS_PER_DAY = 5
MAX_PENDING_PER_USER = 5


class RequestState(StatesGroup):
    text = State()


class SuggestState(StatesGroup):
    category = State()
    content = State()


# ---------------------------------------------------------------------- so'rov
async def start_request(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(RequestState.text)
    await message.answer(
        "🙋 <b>So'rov</b>\n\nQaysi kino, podcast, qo'shiq yoki darslik kerak? Nomini (va bilsangiz darajasini) yozing.\n\n"
        "Bekor qilish: /cancel"
    )


async def create_request(message: Message, db: Database, config: Config, user_id: int, text: str) -> bool:
    if await db.count_requests_today(user_id) >= MAX_REQUESTS_PER_DAY:
        await message.answer("Bugun juda ko'p so'rov yubordingiz. Ertaga yana urinib ko'ring 🙂")
        return False
    request_id = await db.add_request(user_id, text)
    user = await db.get_user(user_id)
    who = esc(user["full_name"]) if user else str(user_id)
    username = f" @{user['username']}" if user and user.get("username") else ""
    await notify_admins(
        message.bot,
        config,
        f"🙋 <b>Yangi so'rov #{request_id}</b>\n👤 {who}{username} (<code>{user_id}</code>)\n\n{esc(trim(text, 400))}",
        reply_markup=request_kb(request_id),
    )
    return True


@router.message(RequestState.text, F.text)
async def on_request_text(message: Message, state: FSMContext, db: Database, config: Config) -> None:
    text = message.text.strip()
    if text.startswith("/"):
        await message.answer("So'rov nomini yozing yoki /cancel bosing.")
        return
    if len(text) < 3:
        await message.answer("Iltimos, to'liqroq yozing.")
        return
    await state.clear()
    if await create_request(message, db, config, message.from_user.id, text):
        await message.answer("✅ So'rovingiz adminga yuborildi. Kontent qo'shilganda xabar beramiz.")


@router.callback_query(F.data == "rq:new")
async def cb_request_from_search(call: CallbackQuery, state: FSMContext, db: Database, config: Config) -> None:
    saved = LAST_QUERY.get(call.from_user.id)
    await call.answer()
    if saved:
        if await create_request(call.message, db, config, call.from_user.id, saved[0]):
            await call.message.answer(f"✅ «{esc(trim(saved[0], 60))}» bo'yicha so'rovingiz adminga yuborildi.")
        return
    await start_request(call.message, state)


@router.callback_query(F.data.startswith("rq:done:"))
async def cb_request_done(call: CallbackQuery, db: Database, config: Config) -> None:
    if call.from_user.id not in config.admin_ids:
        await call.answer("Faqat admin uchun.", show_alert=True)
        return
    request_id = int(call.data.split(":")[2])
    request = await db.get_request(request_id)
    if not request:
        await call.answer("So'rov topilmadi.", show_alert=True)
        return
    await db.close_request(request_id)
    await call.answer("Bajarildi deb belgilandi")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:  # noqa: BLE001 - xabar eskirgan bo'lishi mumkin
        pass
    try:
        await call.bot.send_message(
            request["user_id"],
            f"✅ So'rovingiz bo'yicha yangilik: «{esc(trim(request['text'], 80))}».\n"
            "Botdan qidirib ko'ring 🔎",
        )
    except Exception as exc:  # noqa: BLE001 - foydalanuvchi botni bloklagan bo'lishi mumkin
        log.info("So'rov egasiga xabar ketmadi: %s", exc)


# ---------------------------------------------------------------------- taklif
async def start_suggest(message: Message, state: FSMContext, db: Database) -> None:
    await state.clear()
    if await db.count_pending_by_user(message.from_user.id) >= MAX_PENDING_PER_USER:
        await message.answer("Sizning oldingi takliflaringiz hali ko'rib chiqilmagan. Biroz kuting 🙂")
        return
    categories = await db.list_categories()
    await state.set_state(SuggestState.category)
    await message.answer(
        "📤 <b>Kontent taklif qilish</b>\n\nO'zingizda bor foydali darslik, kino, podcast yoki qo'shiqni yuboring — "
        "admin tekshirib, kutubxonaga qo'shadi.\n\nAvval bo'limni tanlang:",
        reply_markup=suggest_category_kb(categories),
    )


@router.callback_query(SuggestState.category, F.data.startswith("sgc:"))
async def cb_suggest_category(call: CallbackQuery, state: FSMContext) -> None:
    category_id = int(call.data.split(":")[1])
    await state.update_data(category_id=category_id)
    await state.set_state(SuggestState.content)
    await call.answer()
    await call.message.answer(
        "Endi faylni yuboring (video, audio, PDF…) yoki havola (YouTube va h.k.) yuboring.\n\n"
        "💡 Caption'ning <b>birinchi qatori — nom</b>, #A2 kabi teg — daraja bo'lsin.\n"
        "Bekor qilish: /cancel"
    )


@router.message(SuggestState.content, F.video | F.audio | F.document | F.voice | F.text)
async def on_suggest_content(message: Message, state: FSMContext, db: Database, config: Config) -> None:
    data = await state.get_data()
    category_id = data.get("category_id")
    media = extract_media(message)
    fields: dict = {}
    if media:
        duplicate = await db.find_by_unique(media["file_unique_id"])
        if duplicate:
            await state.clear()
            await message.answer("Bu fayl kutubxonada allaqachon bor 👍 Qidirib ko'ring.")
            return
        parsed = parse_caption(message.caption, media)
        fields = {
            "kind": media["kind"], "file_id": media["file_id"], "file_unique_id": media["file_unique_id"],
            "file_name": media["file_name"], "file_size": media["file_size"], "duration": media["duration"],
        }
    else:
        text = (message.text or "").strip()
        if text.startswith("/"):
            await message.answer("Fayl yoki havola yuboring, yoki /cancel bosing.")
            return
        parsed = parse_link_text(text)
        if not parsed:
            await message.answer("Fayl yoki havola (https://…) yuboring, yoki /cancel bosing.")
            return
        fields = {"kind": "link", "url": parsed["url"]}

    item_id = await db.create_item(
        category_id=category_id,
        title=parsed["title"], caption=parsed["caption"], tags=parsed["tags"], level=parsed["level"],
        status="pending", uploader_id=message.from_user.id, source="user", **fields,
    )
    await state.clear()
    await message.answer("✅ Rahmat! Taklifingiz adminga yuborildi. Tasdiqlansa, sizga xabar beramiz.")
    item = await db.get_item(item_id)
    categories = await db.list_categories()
    await notify_admins(
        message.bot, config, "📤 <b>Yangi taklif</b>\n\n" + build_admin_card(item), admin_item_kb(item, categories)
    )
