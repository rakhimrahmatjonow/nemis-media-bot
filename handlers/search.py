"""Matn bo'yicha qidiruv. Sarlavha, caption, teg, matn (subtitr) va so'zlar ro'yxati ichidan qidiradi."""
import time

from aiogram import F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from config import Config
from database import Database
from .library import safe_edit
from keyboards import list_kb, no_results_kb, search_filter_rows
from textsearch import normalize
from utils import esc, pages_count, trim

router = Router(name="search")

# Foydalanuvchining oxirgi qidiruvi (sahifalash uchun). Bot qayta ishga tushsa tozalanadi.
LAST_QUERY: dict[int, tuple[str, float]] = {}
LAST_QUERY_MAX = 5000
MIN_QUERY_LEN = 2


def remember_query(user_id: int, query: str) -> None:
    if len(LAST_QUERY) > LAST_QUERY_MAX:
        for key, _ in sorted(LAST_QUERY.items(), key=lambda kv: kv[1][1])[: LAST_QUERY_MAX // 2]:
            LAST_QUERY.pop(key, None)
    LAST_QUERY[user_id] = (query, time.time())


async def build_results(
    db: Database, config: Config, query: str, category_id: int, page: int
) -> tuple[str, InlineKeyboardMarkup | None, int]:
    """Qidiruv natijasi matni va klaviaturasini yasaydi. Oxirgi qiymat - jami natijalar soni."""
    rows = await db.search(query)
    if not rows:
        return "", None, 0
    categories = await db.list_categories()
    counts: dict[int, int] = {}
    for row in rows:
        counts[row["category_id"]] = counts.get(row["category_id"], 0) + 1
    if category_id and counts.get(category_id, 0) == 0:
        category_id = 0
    filtered = [r for r in rows if not category_id or r["category_id"] == category_id]
    per_page = config.per_page
    pages = pages_count(len(filtered), per_page)
    page = max(0, min(page, pages - 1))
    chunk = filtered[page * per_page:(page + 1) * per_page]
    text = f"🔎 <b>«{esc(trim(query, 60))}»</b> bo'yicha {len(filtered)} ta natija:"
    kb = list_kb(
        chunk,
        page,
        pages,
        lambda p: f"sr:{category_id}:{p}",
        top_rows=search_filter_rows(counts, categories, category_id),
    )
    return text, kb, len(rows)


async def run_search(message: Message, db: Database, config: Config, query: str, user_id: int) -> None:
    query = query.strip()
    if len(normalize(query)) < MIN_QUERY_LEN:
        await message.answer("🔎 Kamida 2 ta harf yozing.")
        return
    remember_query(user_id, query)
    text, kb, total = await build_results(db, config, query, 0, 0)
    await db.log_search(user_id, query, total)
    if not total:
        suggestion = await db.suggest(query)
        await message.answer(
            f"😕 <b>«{esc(trim(query, 60))}»</b> bo'yicha hech narsa topilmadi.\n\n"
            "Boshqacha yozib ko'ring (nom, so'z yoki caption'dagi biror so'z). "
            "Yoki shuni qo'shishimizni so'rang 👇",
            reply_markup=no_results_kb(suggestion),
        )
        return
    await message.answer(text, reply_markup=kb)


@router.message(F.text, StateFilter(None), ~F.text.startswith("/"))
async def on_text(message: Message, db: Database, config: Config) -> None:
    await run_search(message, db, config, message.text, message.from_user.id)


@router.callback_query(F.data.startswith("sr:"))
async def cb_search_page(call: CallbackQuery, db: Database, config: Config) -> None:
    _, category_id, page = call.data.split(":")
    saved = LAST_QUERY.get(call.from_user.id)
    if not saved:
        await call.answer("Qidiruv eskirgan. Qaytadan yozing.", show_alert=True)
        return
    text, kb, total = await build_results(db, config, saved[0], int(category_id), int(page))
    if not total:
        await call.answer("Natija topilmadi.", show_alert=True)
        return
    await safe_edit(call.message, text, kb)
    await call.answer()


@router.callback_query(F.data.startswith("dym:"))
async def cb_did_you_mean(call: CallbackQuery, db: Database, config: Config) -> None:
    query = call.data.split(":", 1)[1]
    await call.answer()
    await run_search(call.message, db, config, query, call.from_user.id)


@router.message(F.text | F.photo | F.video | F.audio | F.document | F.voice | F.animation | F.video_note | F.sticker)
async def on_unhandled(message: Message, state: FSMContext) -> None:
    """Hech bir handler olmagan xabar: jim qolmasdan, nima qilish kerakligini aytamiz."""
    if await state.get_state():
        await message.answer("Bu bosqichda boshqa narsa kutilyapti. Yuqoridagi ko'rsatmaga qarang yoki /cancel bosing.")
    elif message.text:
        await message.answer("Bunday buyruq yo'q. /help — yordam")
    else:
        await message.answer("Fayl ulashmoqchi bo'lsangiz, «📤 Taklif» tugmasini bosing. Qidirish uchun nom yoki so'z yozing.")
