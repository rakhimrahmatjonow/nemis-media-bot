"""Admin panel: kontent qo'shish/tahrirlash/o'chirish, taklif va so'rovlarni ko'rish, statistika, xabar yuborish."""
import asyncio
import io
import logging
import os
import re
import tempfile
from typing import Any

from aiogram import F, Router
from aiogram.filters import BaseFilter, Command, CommandObject, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardMarkup, Message

from config import Config
from database import Database
from keyboards import (
    _btn,
    admin_item_kb,
    admin_panel_kb,
    broadcast_confirm_kb,
    confirm_delete_kb,
    pagination_row,
    request_kb,
)
from importer import import_old_database
from parsing import URL_RE, clean_subtitle_text, extract_media, parse_caption, parse_link_text
from restore import count_content, database_kind, restore_backup
from services import VOLUME_WARNING, announce_item, backup_caption, backup_name, broadcast_copy, spawn
from subscription import forget_subscription
from utils import (
    KIND_EMOJI,
    STATUS_LABEL,
    build_admin_card,
    esc,
    pages_count,
    trim,
)

from .library import safe_edit

log = logging.getLogger(__name__)

MAX_TEXT_FILE = 2 * 1024 * 1024  # matn/subtitr fayli uchun limit
FIELD_LIMITS = {"title": 200, "caption": 3000, "tags": 300, "transcript": 400_000, "glossary": 20_000, "url": 500}
FIELD_PROMPTS = {
    "title": "✏️ Yangi nomni yuboring.",
    "caption": "📝 Yangi tavsifni (caption) yuboring. Bu matn ichidagi so'zlar ham qidiruvda topiladi.",
    "tags": "🏷 Teglarni probel bilan yozing, masalan: <code>kino komediya berlin</code>",
    "transcript": (
        "📃 Matn yoki subtitrni yuboring: oddiy xabar yoki <b>.txt / .srt</b> fayl (2 MB gacha).\n"
        "Matn ichidagi har bir so'z qidiruvda topiladi va foydalanuvchi «📃 Matn» tugmasi orqali ko'ra oladi."
    ),
    "glossary": (
        "🔤 Muhim so'zlar ro'yxatini yuboring, har qatorda bittadan:\n"
        "<code>der Kühlschrank - muzlatgich</code>\nBu so'zlar ham qidiruvda topiladi."
    ),
    "url": "🔗 Yangi havolani yuboring (https://…).",
}


class AdminEdit(StatesGroup):
    value = State()


class AdminBroadcast(StatesGroup):
    content = State()
    confirm = State()


class IsAdmin(BaseFilter):
    async def __call__(self, event: Message | CallbackQuery, config: Config) -> bool:
        return event.from_user is not None and event.from_user.id in config.admin_ids


router = Router(name="admin")
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())

ADMIN_HELP = (
    "❓ <b>Admin qo'llanmasi</b>\n\n"
    "<b>Kontent qo'shish</b>\n"
    "• Botga fayl yuboring (video, audio, PDF…) — caption'ning birinchi qatori nom bo'ladi.\n"
    "• <code>#A2</code> — daraja, <code>#kino #podcast #musiqa #darslik</code> — bo'lim, boshqa # lar — teglar.\n"
    "• Havola qo'shish uchun https://… yuboring (nom va #teglar bilan).\n"
    "• Ombor kanal ulangan bo'lsa, kanalga tashlangan fayl avtomatik qo'shiladi; caption'ni kanalda tahrirlasangiz botda ham yangilanadi.\n\n"
    "<b>Majburiy kanallar</b>\n"
    "Panel → 📢 Majburiy kanallar. Bot admin bo'lgan kanalda a'zolik tekshiriladi. "
    "Boshqa bot yoki begona havola har kimga bir marta ko'rsatiladi.\n\n"
    "<b>Qidiruv</b>\n"
    "Nom, caption, teglar, matn/subtitr va «So'zlar» ro'yxati ichidan qidiriladi. "
    "Foydalanuvchi «uber» yozsa «Über» ham topiladi.\n\n"
    "<b>Buyruqlar</b>\n"
    "/admin — panel\n/cats — bo'limlar\n/addcat 🎭 Teatr — bo'lim qo'shish\n/delcat 5 — bo'sh bo'limni o'chirish\n"
    "/autopublish on|off — yuklangan fayl darhol nashr bo'lsinmi\n/ban 123 · /unban 123 — foydalanuvchini bloklash"
)


# ---------------------------------------------------------------------- yordamchilar
async def send_admin_panel(message: Message, db: Database) -> None:
    auto = (await db.get_setting("autopublish", "0")) == "1"
    await message.answer("🛠 <b>Admin panel</b>", reply_markup=admin_panel_kb(auto))


async def show_admin_card(target: Message, db: Database, item_id: int) -> None:
    item = await db.get_item(item_id)
    if not item:
        await target.answer("Kontent topilmadi.")
        return
    categories = await db.list_categories()
    await target.answer(build_admin_card(item), reply_markup=admin_item_kb(item, categories))


async def refresh_card(call: CallbackQuery, db: Database, item_id: int) -> None:
    item = await db.get_item(item_id)
    if not item:
        await safe_edit(call.message, "Kontent topilmadi.", None)
        return
    categories = await db.list_categories()
    await safe_edit(call.message, build_admin_card(item), admin_item_kb(item, categories))


def admin_list_kb(items: list[dict[str, Any]], page: int, pages: int, prefix: str) -> InlineKeyboardMarkup:
    rows = []
    for item in items:
        mark = {"approved": "✅", "draft": "📝", "pending": "⏳"}.get(item["status"], "•")
        emoji = item.get("cat_emoji") or KIND_EMOJI.get(item["kind"], "📄")
        rows.append([_btn(f"{mark} {emoji} {trim(item['title'], 42)}", f"ad:open:{item['id']}")])
    if pages > 1:
        rows.append(pagination_row(page, pages, lambda p: f"{prefix}:{p}"))
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def create_item_from_message(message: Message, db: Database, config: Config, *, autopublish: bool) -> int | None:
    """Admin yuborgan fayldan kontent yaratadi. Dublikat bo'lsa None qaytaradi."""
    media = extract_media(message)
    if not media:
        return None
    parsed = parse_caption(message.caption, media)
    category = await db.get_category_by_slug(parsed["category_slug"])
    if not category:
        categories = await db.list_categories()
        category = categories[0] if categories else None
    return await db.create_item(
        category_id=category["id"] if category else None,
        kind=media["kind"],
        file_id=media["file_id"],
        file_unique_id=media["file_unique_id"],
        file_name=media["file_name"],
        file_size=media["file_size"],
        duration=media["duration"],
        title=parsed["title"],
        caption=parsed["caption"],
        tags=parsed["tags"],
        level=parsed["level"],
        status="approved" if autopublish else "draft",
        uploader_id=message.from_user.id if message.from_user else None,
        source="admin",
    )


def is_link_text(text: str) -> bool:
    return bool(URL_RE.search(text or "")) and not text.startswith("/")


def format_stats(stats: dict[str, Any]) -> str:
    users = stats["users"] or {}
    lines = [
        "📊 <b>Statistika</b>",
        "",
        f"👥 Foydalanuvchilar: <b>{users.get('total', 0)}</b>",
        f"   • 7 kunda faol: {users.get('week') or 0}",
        f"   • 24 soatda yangi: {users.get('today') or 0}",
        f"   • botni bloklagan: {users.get('blocked') or 0}",
        "",
        "📦 <b>Kontent</b>",
    ]
    for cat in stats["by_cat"]:
        lines.append(f"   {cat['emoji']} {esc(cat['title'])}: {cat['n']} ta · 📥 {cat['d']}")
    lines.append(f"   ⏳ Kutayotgan/qoralama: {stats['pending']}")
    lines.append(f"   🙋 Ochiq so'rovlar: {stats['open_requests']}")
    if stats["top_items"]:
        lines += ["", "🔥 <b>Eng ko'p olinganlar</b>"]
        for i, it in enumerate(stats["top_items"], 1):
            lines.append(f"   {i}. {esc(trim(it['title'], 40))} — {it['downloads']}")
    if stats["top_searches"]:
        lines += ["", "🔎 <b>Ko'p qidirilganlar (30 kun)</b>"]
        lines.append("   " + ", ".join(f"{esc(trim(s['norm'], 40))} ({s['n']})" for s in stats["top_searches"]))
    if stats["misses"]:
        lines += ["", "❓ <b>Topilmagan qidiruvlar (30 kun)</b> — shularni qo'shsangiz foydali bo'ladi:"]
        lines.append("   " + ", ".join(f"{esc(trim(s['norm'], 40))} ({s['n']})" for s in stats["misses"]))
    return "\n".join(lines)


# ---------------------------------------------------------------------- buyruqlar
@router.message(Command("admin"))
async def cmd_admin(message: Message, db: Database) -> None:
    await send_admin_panel(message, db)


@router.message(Command("cats"))
async def cmd_cats(message: Message, db: Database) -> None:
    categories = await db.categories_with_counts()
    lines = [f"{c['id']}. {c['emoji']} {esc(c['title'])} — {c['n']} ta" for c in categories]
    await message.answer("📁 <b>Bo'limlar</b>\n" + "\n".join(lines))


@router.message(Command("addcat"))
async def cmd_addcat(message: Message, command: CommandObject, db: Database) -> None:
    args = (command.args or "").strip()
    if not args:
        await message.answer("Foydalanish: <code>/addcat 🎭 Teatr</code>")
        return
    parts = args.split(maxsplit=1)
    if len(parts) == 2 and not parts[0][0].isalnum():
        emoji, title = parts[0], parts[1]
    else:
        emoji, title = "📁", args
    new_id = await db.add_category(emoji, title.strip())
    await message.answer("✅ Bo'lim qo'shildi." if new_id else "Bunday bo'lim allaqachon bor.")


@router.message(Command("delcat"))
async def cmd_delcat(message: Message, command: CommandObject, db: Database) -> None:
    arg = (command.args or "").strip()
    if not arg.isdigit():
        await message.answer("Foydalanish: <code>/delcat 5</code> (raqamni /cats dan oling)")
        return
    ok = await db.delete_category(int(arg))
    await message.answer("🗑 Bo'lim o'chirildi." if ok else "Bo'limda kontent bor — avval uni boshqa bo'limga ko'chiring.")


@router.message(Command("autopublish"))
async def cmd_autopublish(message: Message, command: CommandObject, db: Database) -> None:
    arg = (command.args or "").strip().lower()
    if arg not in {"on", "off"}:
        current = await db.get_setting("autopublish", "0")
        await message.answer(f"Avto-nashr hozir: {'ON' if current == '1' else 'OFF'}\nFoydalanish: /autopublish on yoki off")
        return
    await db.set_setting("autopublish", "1" if arg == "on" else "0")
    await message.answer(f"⚡ Avto-nashr: {arg.upper()}")


@router.message(Command("ban"))
async def cmd_ban(message: Message, command: CommandObject, db: Database, config: Config) -> None:
    arg = (command.args or "").strip()
    if not arg.isdigit() or int(arg) in config.admin_ids:
        await message.answer("Foydalanish: <code>/ban 123456789</code>")
        return
    await db.set_banned(int(arg), True)
    await message.answer(f"🚫 {arg} bloklandi.")


@router.message(Command("unban"))
async def cmd_unban(message: Message, command: CommandObject, db: Database) -> None:
    arg = (command.args or "").strip()
    if not arg.isdigit():
        await message.answer("Foydalanish: <code>/unban 123456789</code>")
        return
    await db.set_banned(int(arg), False)
    await message.answer(f"✅ {arg} blokdan chiqarildi.")


# ---------------------------------------------------------------------- bazani tiklash / eski bazani ko'chirish
@router.message(StateFilter(None), F.document.file_name.lower().endswith(".db"))
async def on_database_file(message: Message, db: Database, config: Config) -> None:
    if (message.document.file_size or 0) > 20 * 1024 * 1024:
        await message.answer("Fayl 20 MB dan katta, Telegram botga yuklab olishga ruxsat bermaydi.")
        return
    await message.answer("⏳ Baza tekshirilmoqda…")
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "upload.db")
        await message.bot.download(message.document, destination=path)
        kind = await asyncio.to_thread(database_kind, path)
        if kind is None:
            await message.answer("⚠️ Bu fayl na shu botning zaxirasi, na eski bot bazasi, yoki u buzilgan. Hech narsa o'zgarmadi.")
            return
        if kind == "old":
            old = await import_old_database(db, path)
            lines = [
                "✅ <b>Ko'chirildi</b> (eski bot bazasi)",
                f"👥 Yangi foydalanuvchi: {old['users']} (bloklangan: {old['banned']})",
                f"📄 Yangi fayl: {old['books']}",
                f"⭐ Saqlangan: {old['favorites']}",
            ]
        else:
            in_users, in_items = await asyncio.to_thread(count_content, path)
            done = await restore_backup(db, path)
            forget_subscription()
            lines = [
                "✅ <b>Zaxiradan tiklandi</b>",
                f"📦 Zaxirada: {in_users} foydalanuvchi, {in_items} fayl",
                f"👥 Qo'shildi: {done['users']} foydalanuvchi",
                f"📄 Qo'shildi: {done['items']} fayl, yangilandi: {done['updated']}",
                f"⭐ Saqlangan: {done['favorites']} · 📢 Kanal: {done['channels']}",
            ]
            if not in_items:
                lines.append("\n⚠️ Bu zaxirada birorta ham fayl yo'q. Undan oldingi kunlarnikini ham yuboring.")
    if config.volume_missing:
        lines.append("\n" + VOLUME_WARNING)
    else:
        lines.append("\nEndi bitta faylni ochib, «📥 Olish» ishlashini tekshiring.")
    await message.answer("\n".join(lines))


# ---------------------------------------------------------------------- kontent qo'shish
@router.message(StateFilter(None), F.video | F.audio | F.document | F.voice)
async def on_admin_upload(message: Message, db: Database, config: Config) -> None:
    media = extract_media(message)
    duplicate = await db.find_by_unique(media["file_unique_id"])
    if duplicate:
        await message.answer(
            f"⚠️ Bu fayl allaqachon bor: <b>{esc(trim(duplicate['title'], 80))}</b> ({STATUS_LABEL.get(duplicate['status'], '')})",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[_btn("🛠 Ochish", f"ad:open:{duplicate['id']}")]]),
        )
        return
    autopublish = (await db.get_setting("autopublish", "0")) == "1"
    item_id = await create_item_from_message(message, db, config, autopublish=autopublish)
    await show_admin_card(message, db, item_id)


@router.message(StateFilter(None), F.text, F.text.func(is_link_text))
async def on_admin_link(message: Message, db: Database) -> None:
    parsed = parse_link_text(message.text)
    category = await db.get_category_by_slug(parsed["category_slug"])
    autopublish = (await db.get_setting("autopublish", "0")) == "1"
    item_id = await db.create_item(
        category_id=category["id"] if category else None,
        kind="link", url=parsed["url"], title=parsed["title"], caption=parsed["caption"],
        tags=parsed["tags"], level=parsed["level"], status="approved" if autopublish else "draft",
        uploader_id=message.from_user.id, source="admin",
    )
    await show_admin_card(message, db, item_id)


# ---------------------------------------------------------------------- admin panel callbacklari
@router.callback_query(F.data == "adm:stats")
async def cb_stats(call: CallbackQuery, db: Database) -> None:
    await call.answer()
    await call.message.answer(format_stats(await db.stats()))


@router.callback_query(F.data == "adm:help")
async def cb_help(call: CallbackQuery) -> None:
    await call.answer()
    await call.message.answer(ADMIN_HELP)


@router.callback_query(F.data == "adm:auto")
async def cb_auto(call: CallbackQuery, db: Database) -> None:
    current = (await db.get_setting("autopublish", "0")) == "1"
    await db.set_setting("autopublish", "0" if current else "1")
    await call.answer(f"Avto-nashr: {'OFF' if current else 'ON'}")
    await safe_edit(call.message, "🛠 <b>Admin panel</b>", admin_panel_kb(not current))


@router.callback_query(F.data == "adm:db")
async def cb_db(call: CallbackQuery, db: Database, config: Config) -> None:
    await call.answer("Tayyorlanmoqda…")
    path = os.path.join(tempfile.gettempdir(), "nemis_bot_backup.db")
    try:
        await db.backup_to(path)
        await call.message.answer_document(FSInputFile(path, filename=backup_name(config)), caption=await backup_caption(db, "Baza nusxasi"))
    finally:
        if os.path.exists(path):
            os.remove(path)


@router.callback_query(F.data.startswith("adm:items:"))
async def cb_items(call: CallbackQuery, db: Database, config: Config) -> None:
    page = int(call.data.split(":")[2])
    per_page = config.per_page
    items, total = await db.list_items(status=None, limit=per_page, offset=page * per_page)
    if not total:
        await call.answer("Hozircha kontent yo'q.", show_alert=True)
        return
    pages = pages_count(total, per_page)
    text = f"📦 <b>Kontent</b> — {total} ta\n✅ nashr · 📝 qoralama · ⏳ kutilmoqda"
    kb = admin_list_kb(items, page, pages, "adm:items")
    if (getattr(call.message, "text", None) or "").startswith("📦"):
        await safe_edit(call.message, text, kb)
    else:
        await call.message.answer(text, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("adm:pend:"))
async def cb_pending(call: CallbackQuery, db: Database, config: Config) -> None:
    page = int(call.data.split(":")[2])
    per_page = config.per_page
    rows_pending, total_pending = await db.list_items(status="pending", limit=per_page, offset=page * per_page)
    if total_pending:
        items, total, label = rows_pending, total_pending, "⏳ Foydalanuvchi takliflari"
    else:
        items, total = await db.list_items(status="draft", limit=per_page, offset=page * per_page)
        label = "📝 Qoralamalar"
    if not total:
        await call.answer("Kutayotgan kontent yo'q 🎉", show_alert=True)
        return
    pages = pages_count(total, per_page)
    kb = admin_list_kb(items, page, pages, "adm:pend")
    text = f"{label} — {total} ta"
    if (getattr(call.message, "text", None) or "").startswith(("⏳", "📝")):
        await safe_edit(call.message, text, kb)
    else:
        await call.message.answer(text, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("adm:req:"))
async def cb_requests(call: CallbackQuery, db: Database) -> None:
    rows, total = await db.list_open_requests(limit=8, offset=0)
    await call.answer()
    if not total:
        await call.message.answer("🙋 Ochiq so'rovlar yo'q.")
        return
    await call.message.answer(f"🙋 <b>Ochiq so'rovlar: {total} ta</b> (oxirgi {len(rows)} tasi)")
    for row in rows:
        who = esc(row.get("full_name") or str(row["user_id"]))
        await call.message.answer(
            f"<b>#{row['id']}</b> · {who}\n{esc(trim(row['text'], 300))}", reply_markup=request_kb(row["id"])
        )


# ---------------------------------------------------------------------- kontent tahrirlash callbacklari
@router.callback_query(F.data.startswith("ad:open:"))
async def cb_open(call: CallbackQuery, db: Database) -> None:
    item_id = int(call.data.split(":")[2])
    await call.answer()
    item = await db.get_item(item_id)
    if not item:
        await call.message.answer("Kontent topilmadi.")
        return
    categories = await db.list_categories()
    text, kb = build_admin_card(item), admin_item_kb(item, categories)
    if (getattr(call.message, "text", None) or "").startswith("🛠"):
        await safe_edit(call.message, text, kb)
    else:
        await call.message.answer(text, reply_markup=kb)


@router.callback_query(F.data.startswith("ad:cat:"))
async def cb_set_category(call: CallbackQuery, db: Database) -> None:
    _, _, item_id, category_id = call.data.split(":")
    await db.update_item(int(item_id), category_id=int(category_id))
    await call.answer("Bo'lim o'zgartirildi")
    await refresh_card(call, db, int(item_id))


@router.callback_query(F.data.startswith("ad:lvl:"))
async def cb_set_level(call: CallbackQuery, db: Database) -> None:
    _, _, item_id, level = call.data.split(":")
    await db.update_item(int(item_id), level=None if level == "-" else level)
    await call.answer("Daraja o'zgartirildi")
    await refresh_card(call, db, int(item_id))


@router.callback_query(F.data.startswith("ad:pub:"))
async def cb_publish(call: CallbackQuery, db: Database) -> None:
    item_id = int(call.data.split(":")[2])
    await db.update_item(item_id, status="approved")
    await call.answer("✅ Nashr qilindi")
    await refresh_card(call, db, item_id)


@router.callback_query(F.data.startswith("ad:unp:"))
async def cb_unpublish(call: CallbackQuery, db: Database) -> None:
    item_id = int(call.data.split(":")[2])
    await db.update_item(item_id, status="draft")
    await call.answer("Yashirildi (qoralama)")
    await refresh_card(call, db, item_id)


@router.callback_query(F.data.startswith("ad:ok:"))
async def cb_accept_suggestion(call: CallbackQuery, db: Database) -> None:
    item_id = int(call.data.split(":")[2])
    item = await db.get_item(item_id)
    if not item:
        await call.answer("Topilmadi.", show_alert=True)
        return
    await db.update_item(item_id, status="approved")
    await call.answer("✅ Qabul qilindi")
    if item.get("uploader_id"):
        try:
            await call.bot.send_message(
                item["uploader_id"], f"✅ Taklifingiz qabul qilindi: <b>{esc(trim(item['title'], 80))}</b>. Rahmat!"
            )
        except Exception as exc:  # noqa: BLE001
            log.info("Taklif egasiga xabar ketmadi: %s", exc)
    await refresh_card(call, db, item_id)


@router.callback_query(F.data.startswith("ad:no:"))
async def cb_reject_suggestion(call: CallbackQuery, db: Database) -> None:
    item_id = int(call.data.split(":")[2])
    item = await db.get_item(item_id)
    if not item:
        await call.answer("Topilmadi.", show_alert=True)
        return
    await db.delete_item(item_id)
    await call.answer("Rad etildi")
    await safe_edit(call.message, "❌ Taklif rad etildi va o'chirildi.", None)
    if item.get("uploader_id"):
        try:
            await call.bot.send_message(
                item["uploader_id"],
                f"Taklifingiz uchun rahmat: «{esc(trim(item['title'], 80))}». Afsuski, hozircha kutubxonaga qo'sha olmadik.",
            )
        except Exception as exc:  # noqa: BLE001
            log.info("Taklif egasiga xabar ketmadi: %s", exc)


@router.callback_query(F.data.startswith("ad:del:"))
async def cb_delete_ask(call: CallbackQuery, db: Database) -> None:
    item_id = int(call.data.split(":")[2])
    item = await db.get_item(item_id)
    await call.answer()
    title = esc(trim(item["title"], 80)) if item else str(item_id)
    await safe_edit(
        call.message,
        f"🗑 <b>{title}</b> o'chirilsinmi?\nBu amalni qaytarib bo'lmaydi (saqlanganlar va baholar ham o'chadi).",
        confirm_delete_kb(item_id),
    )


@router.callback_query(F.data.startswith("ad:delok:"))
async def cb_delete_do(call: CallbackQuery, db: Database) -> None:
    item_id = int(call.data.split(":")[2])
    await db.delete_item(item_id)
    await call.answer("O'chirildi")
    await safe_edit(call.message, "🗑 Kontent o'chirildi.", None)


@router.callback_query(F.data.startswith("ad:ntf:"))
async def cb_announce(call: CallbackQuery, db: Database) -> None:
    item_id = int(call.data.split(":")[2])
    item = await db.get_item(item_id)
    if not item or item["status"] != "approved":
        await call.answer("Avval nashr qiling.", show_alert=True)
        return
    users = await db.notify_user_ids()
    await call.answer(f"{len(users)} ta foydalanuvchiga yuborilmoqda…", show_alert=True)

    async def job() -> None:
        sent, failed = await announce_item(call.bot, db, item)
        await call.message.answer(f"📣 Yuborildi: {sent} ta, yetib bormadi: {failed} ta.")

    spawn(job())


# ---------------------------------------------------------------------- maydonni tahrirlash
@router.callback_query(F.data.startswith("ad:ed:"))
async def cb_edit_field(call: CallbackQuery, state: FSMContext) -> None:
    _, _, item_id, field = call.data.split(":")
    if field not in FIELD_PROMPTS:
        await call.answer("Noma'lum maydon.", show_alert=True)
        return
    await state.set_state(AdminEdit.value)
    await state.update_data(item_id=int(item_id), field=field)
    await call.answer()
    await call.message.answer(f"{FIELD_PROMPTS[field]}\n\n<code>-</code> yuborsangiz maydon tozalanadi. Bekor qilish: /cancel")


@router.message(AdminEdit.value, F.text | F.document)
async def on_edit_value(message: Message, state: FSMContext, db: Database) -> None:
    data = await state.get_data()
    item_id, field = data["item_id"], data["field"]

    if message.document:
        if (message.document.file_size or 0) > MAX_TEXT_FILE:
            await message.answer("Fayl juda katta (2 MB gacha bo'lishi kerak).")
            return
        buffer = io.BytesIO()
        await message.bot.download(message.document, destination=buffer)
        raw = buffer.getvalue()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1251", errors="replace") if b"\xd0" in raw else raw.decode("latin-1", errors="replace")
        text = clean_subtitle_text(text, message.document.file_name)
    else:
        text = message.text or ""
        if text.startswith("/"):
            await message.answer("Qiymat yuboring yoki /cancel bosing.")
            return

    text = text.strip()
    value = "" if text == "-" else text
    if field == "title" and not value:
        await message.answer("Nom bo'sh bo'lishi mumkin emas.")
        return
    if field == "tags":
        value = " ".join(dict.fromkeys(re.findall(r"\w+", value.lower().replace("#", " "))))
    if field == "url" and value and not URL_RE.match(value):
        await message.answer("Havola https:// bilan boshlanishi kerak.")
        return
    value = value[: FIELD_LIMITS[field]]

    await db.update_item(item_id, **{field: value})
    await state.clear()
    await message.answer("✅ Saqlandi.")
    await show_admin_card(message, db, item_id)


# ---------------------------------------------------------------------- hammaga xabar
@router.callback_query(F.data == "adm:bc")
async def cb_broadcast_start(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdminBroadcast.content)
    await call.answer()
    await call.message.answer(
        "📣 Hammaga yuboriladigan xabarni yuboring (matn, rasm, video — istalgani).\nBekor qilish: /cancel"
    )


@router.message(AdminBroadcast.content)
async def on_broadcast_content(message: Message, state: FSMContext, db: Database) -> None:
    if message.text and message.text.startswith("/"):
        await message.answer("Xabarni yuboring yoki /cancel bosing.")
        return
    users = await db.all_active_user_ids()
    await state.set_state(AdminBroadcast.confirm)
    await state.update_data(chat_id=message.chat.id, message_id=message.message_id)
    await message.answer(
        f"Shu xabar <b>{len(users)}</b> ta foydalanuvchiga yuboriladi. Tasdiqlaysizmi?",
        reply_markup=broadcast_confirm_kb(),
    )


@router.callback_query(AdminBroadcast.confirm, F.data == "bc:go")
async def cb_broadcast_go(call: CallbackQuery, state: FSMContext, db: Database) -> None:
    data = await state.get_data()
    await state.clear()
    users = await db.all_active_user_ids()
    await call.answer("Yuborish boshlandi")
    await safe_edit(call.message, f"📣 Yuborilmoqda… ({len(users)} ta)", None)

    async def job() -> None:
        sent, failed = await broadcast_copy(call.bot, db, users, data["chat_id"], data["message_id"])
        await call.message.answer(f"📣 Tayyor. Yuborildi: {sent} ta, yetib bormadi: {failed} ta.")

    spawn(job())


@router.callback_query(F.data == "bc:cancel")
async def cb_broadcast_cancel(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await call.answer("Bekor qilindi")
    await safe_edit(call.message, "❌ Bekor qilindi.", None)
