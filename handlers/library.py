"""Kutubxona: kategoriyalar, ro'yxatlar, kontent kartochkasi, olish, saqlash, baho, matn va so'zlar."""
import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InaccessibleMessage, InlineKeyboardMarkup, Message

from config import Config
from database import Database
from keyboards import (
    _btn,
    categories_kb,
    file_kb,
    item_card_kb,
    level_filter_row,
    list_kb,
)
from services import send_item_card, send_item_file, send_long_text
from utils import LEVELS, esc, pages_count

log = logging.getLogger(__name__)
router = Router(name="library")

TOP_TITLES = {
    "new": "🆕 <b>Yangi qo'shilganlar</b>",
    "popular": "🔥 <b>Eng ko'p olinganlar</b>",
    "rating": "🏆 <b>Eng yuqori baholilar</b>",
}

EMPTY_TEXT = "Hozircha bu bo'limda kontent yo'q. Tez orada qo'shiladi 🙂"


async def safe_edit(message: Message, text: str, kb: InlineKeyboardMarkup | None = None) -> None:
    if isinstance(message, InaccessibleMessage):  # eski xabarni tahrirlab bo'lmaydi: yangisini yuboramiz
        await message.answer(text, reply_markup=kb)
        return
    try:
        await message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest as exc:
        if "not modified" not in str(exc):
            raise


# ---------------------------------------------------------------------- ro'yxat yasash (menu.py ham ishlatadi)
async def render_categories(db: Database) -> tuple[str, InlineKeyboardMarkup]:
    categories = await db.categories_with_counts()
    return "📚 <b>Kutubxona</b>\n\nBo'limni tanlang:", categories_kb(categories)


async def render_top(db: Database, config: Config, mode: str, page: int) -> tuple[str, InlineKeyboardMarkup | None]:
    per_page = config.per_page
    items, total = await db.list_items(order=mode, limit=per_page, offset=page * per_page)
    if not total:
        return EMPTY_TEXT, None
    pages = pages_count(total, per_page)
    if page >= pages:
        page = pages - 1
        items, total = await db.list_items(order=mode, limit=per_page, offset=page * per_page)
    text = f"{TOP_TITLES.get(mode, TOP_TITLES['new'])}\nJami: {total} ta"
    return text, list_kb(items, page, pages, lambda p: f"top:{mode}:{p}")


async def render_category(
    db: Database, config: Config, category_id: int, level_code: int, page: int
) -> tuple[str, InlineKeyboardMarkup | None]:
    category = await db.get_category(category_id)
    if not category:
        return "Bo'lim topilmadi.", None
    level = LEVELS[level_code - 1] if 1 <= level_code <= len(LEVELS) else None
    per_page = config.per_page
    items, total = await db.list_items(
        category_id=category_id, level=level, limit=per_page, offset=page * per_page
    )
    pages = pages_count(total, per_page)
    if page >= pages:
        page = pages - 1
        items, total = await db.list_items(
            category_id=category_id, level=level, limit=per_page, offset=page * per_page
        )
    suffix = f" · {level}" if level else ""
    text = f"{category['emoji']} <b>{esc(category['title'])}</b>{suffix}\nJami: {total} ta"
    if not total:
        text += f"\n\n{EMPTY_TEXT}"
    kb = list_kb(
        items,
        page,
        pages,
        lambda p: f"cat:{category_id}:{level_code}:{p}",
        top_rows=[level_filter_row(category_id, level_code)],
        bottom_rows=[[_btn("⬅️ Bo'limlar", "lib")]],
    )
    return text, kb


async def render_favorites(
    db: Database, config: Config, user_id: int, page: int
) -> tuple[str, InlineKeyboardMarkup | None]:
    per_page = config.per_page
    items, total = await db.list_favorites(user_id, per_page, page * per_page)
    if not total:
        return "⭐ Saqlanganlar ro'yxati bo'sh.\n\nKontent kartochkasidagi «☆ Saqlash» tugmasini bosing.", None
    pages = pages_count(total, per_page)
    if page >= pages:
        page = pages - 1
        items, total = await db.list_favorites(user_id, per_page, page * per_page)
    text = f"⭐ <b>Saqlanganlar</b>\nJami: {total} ta"
    kb = list_kb(
        items, page, pages, lambda p: f"fl:{p}",
        bottom_rows=[[_btn("🕒 Oxirgi ko'rganlarim", "hl:0")]],
    )
    return text, kb


async def render_history(
    db: Database, config: Config, user_id: int, page: int
) -> tuple[str, InlineKeyboardMarkup | None]:
    per_page = config.per_page
    items, total = await db.list_history(user_id, per_page, page * per_page)
    if not total:
        return "🕒 Hali hech narsa olmagansiz.", None
    pages = pages_count(total, per_page)
    if page >= pages:
        page = pages - 1
        items, total = await db.list_history(user_id, per_page, page * per_page)
    text = f"🕒 <b>Oxirgi ko'rganlarim</b>\nJami: {total} ta"
    return text, list_kb(items, page, pages, lambda p: f"hl:{p}")


# ---------------------------------------------------------------------- callbacklar
@router.callback_query(F.data == "noop")
async def cb_noop(call: CallbackQuery) -> None:
    await call.answer()


@router.callback_query(F.data == "lib")
async def cb_library(call: CallbackQuery, db: Database) -> None:
    text, kb = await render_categories(db)
    await safe_edit(call.message, text, kb)
    await call.answer()


@router.callback_query(F.data.startswith("cat:"))
async def cb_category(call: CallbackQuery, db: Database, config: Config) -> None:
    _, cat_id, level_code, page = call.data.split(":")
    text, kb = await render_category(db, config, int(cat_id), int(level_code), int(page))
    await safe_edit(call.message, text, kb)
    await call.answer()


@router.callback_query(F.data.startswith("top:"))
async def cb_top(call: CallbackQuery, db: Database, config: Config) -> None:
    _, mode, page = call.data.split(":")
    text, kb = await render_top(db, config, mode, int(page))
    await safe_edit(call.message, text, kb)
    await call.answer()


@router.callback_query(F.data.startswith("fl:"))
async def cb_favorites(call: CallbackQuery, db: Database, config: Config) -> None:
    text, kb = await render_favorites(db, config, call.from_user.id, int(call.data.split(":")[1]))
    await safe_edit(call.message, text, kb)
    await call.answer()


@router.callback_query(F.data.startswith("hl:"))
async def cb_history(call: CallbackQuery, db: Database, config: Config) -> None:
    text, kb = await render_history(db, config, call.from_user.id, int(call.data.split(":")[1]))
    if (getattr(call.message, "text", None) or "").startswith("🕒"):
        await safe_edit(call.message, text, kb)  # tarix ichida sahifalash
    else:
        await call.message.answer(text, reply_markup=kb)  # sozlamalar/saqlanganlardan yangi xabar
    await call.answer()


async def _get_visible_item(db: Database, item_id: int, is_admin: bool):
    item = await db.get_item(item_id)
    if not item or (item["status"] != "approved" and not is_admin):
        return None
    return item


@router.callback_query(F.data.startswith("it:"))
async def cb_item(call: CallbackQuery, db: Database, is_admin: bool) -> None:
    item = await _get_visible_item(db, int(call.data.split(":")[1]), is_admin)
    if not item:
        await call.answer("Bu kontent topilmadi yoki o'chirilgan.", show_alert=True)
        return
    await send_item_card(call.bot, call.message.chat.id, db, item, call.from_user.id, is_admin)
    await call.answer()


@router.callback_query(F.data.startswith("get:"))
async def cb_get(call: CallbackQuery, db: Database, is_admin: bool) -> None:
    item = await _get_visible_item(db, int(call.data.split(":")[1]), is_admin)
    if not item:
        await call.answer("Bu kontent topilmadi.", show_alert=True)
        return
    await call.answer("Yuborilmoqda…")
    ok = await send_item_file(call.bot, call.message.chat.id, db, item, call.from_user.id)
    if not ok:
        await call.message.answer("⚠️ Faylni yuborib bo'lmadi. Admin bilan bog'laning yoki keyinroq urinib ko'ring.")


@router.callback_query(F.data.startswith("fv:"))
async def cb_favorite(call: CallbackQuery, db: Database, is_admin: bool) -> None:
    item = await _get_visible_item(db, int(call.data.split(":")[1]), is_admin)
    if not item:
        await call.answer("Topilmadi.", show_alert=True)
        return
    now_fav = await db.toggle_favorite(call.from_user.id, item["id"])
    await call.answer("⭐ Saqlandi" if now_fav else "Saqlanganlardan olib tashlandi")
    # xabar turiga qarab klaviaturani yangilaymiz (kartochka yoki fayl)
    if isinstance(call.message, InaccessibleMessage):
        return
    is_card = False
    if call.message.reply_markup:
        for row in call.message.reply_markup.inline_keyboard:
            for button in row:
                if button.callback_data and button.callback_data.startswith("get:"):
                    is_card = True
    kb = item_card_kb(item, now_fav, is_admin) if is_card else file_kb(item, now_fav)
    try:
        await call.message.edit_reply_markup(reply_markup=kb)
    except TelegramBadRequest:
        pass


@router.callback_query(F.data.startswith("rate:"))
async def cb_rate(call: CallbackQuery, db: Database) -> None:
    _, item_id, stars = call.data.split(":")
    item = await db.get_item(int(item_id))
    if not item or item["status"] != "approved":
        await call.answer("Topilmadi.", show_alert=True)
        return
    agg = await db.set_rating(call.from_user.id, item["id"], int(stars))
    average = agg["s"] / agg["n"] if agg["n"] else 0
    await call.answer(f"Rahmat! Baho: {stars}⭐ (o'rtacha {average:.1f}, {agg['n']} ta ovoz)", show_alert=False)


@router.callback_query(F.data.startswith("tr:"))
async def cb_transcript(call: CallbackQuery, db: Database, is_admin: bool) -> None:
    item = await _get_visible_item(db, int(call.data.split(":")[1]), is_admin)
    if not item or not item.get("transcript"):
        await call.answer("Matn mavjud emas.", show_alert=True)
        return
    await call.answer()
    await send_long_text(call.bot, call.message.chat.id, f"📃 {item['title']}", item["transcript"], f"matn_{item['id']}.txt")


@router.callback_query(F.data.startswith("gl:"))
async def cb_glossary(call: CallbackQuery, db: Database, is_admin: bool) -> None:
    item = await _get_visible_item(db, int(call.data.split(":")[1]), is_admin)
    if not item or not item.get("glossary"):
        await call.answer("So'zlar ro'yxati mavjud emas.", show_alert=True)
        return
    await call.answer()
    await send_long_text(call.bot, call.message.chat.id, f"🔤 {item['title']} — so'zlar", item["glossary"], f"sozlar_{item['id']}.txt")
