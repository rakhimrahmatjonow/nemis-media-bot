"""Admin panel: majburiy kanal va havolalarni botning o'zidan qo'shish, nomlash, to'xtatish va o'chirish."""
from typing import Any

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from database import Database
from keyboards import channel_card_kb, channel_delete_kb, channels_kb, subscribe_kb
from subscription import (
    GATE_TEXT,
    add_channel,
    bot_is_admin,
    forget_subscription,
    parse_channel_message,
)
from utils import esc, trim

from .admin import IsAdmin
from .library import safe_edit

router = Router(name="required")
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())

ADD_PROMPT = (
    "➕ <b>Kanal yoki havola qo'shish</b>\n\n"
    "Quyidagilardan birini yuboring:\n"
    "• <code>@kanal_nomi</code>\n"
    "• kanaldan istalgan postni forward qiling\n"
    "• bot yoki boshqa havola, yoniga tugma nomi bilan:\n"
    "<code>https://t.me/bot_nomi?start=ref Tugma nomi</code>\n\n"
    "Kanalda a'zolik tekshirilsin desangiz, avval botni o'sha kanalda admin qiling.\n"
    "Bekor qilish: /cancel"
)


class ChannelState(StatesGroup):
    add = State()
    rename = State()


def mode_text(is_admin: bool | None) -> str:
    if is_admin is None:
        return "⚠️ hozir aniqlab bo'lmadi"
    return "✅ a'zolik tekshiriladi" if is_admin else "🤝 bir marta ko'rsatiladi, so'ziga ishoniladi"


async def render_list(call_bot: Any, db: Database) -> tuple[str, Any]:
    channels = await db.list_channels()
    lines = ["📢 <b>Majburiy kanallar va havolalar</b>", ""]
    for number, channel in enumerate(channels, 1):
        state = mode_text(await bot_is_admin(call_bot, channel["chat"], fresh=True)) if channel["active"] else "⏸ to'xtatilgan"
        lines.append(f"{number}. <b>{esc(trim(channel['title'], 50))}</b>\n    {state}")
    if not channels:
        lines.append("Hozircha yo'q: botdan hamma erkin foydalanadi.")
    lines += ["", "Bot kanalda admin bo'lsa, a'zolikni o'zi tekshiradi. Admin bo'lmasa, havola har kimga bir marta chiqadi."]
    return "\n".join(lines), channels_kb(channels)


async def render_card(call_bot: Any, db: Database, channel: dict[str, Any]) -> tuple[str, Any]:
    is_admin = await bot_is_admin(call_bot, channel["chat"], fresh=True)
    text = f"📢 <b>{esc(channel['title'])}</b>\n{esc(channel['url'])}\n\n"
    text += mode_text(is_admin) if channel["active"] else "⏸ to'xtatilgan, foydalanuvchilarga chiqmaydi"
    if not is_admin:
        text += f"\n👥 «Obuna bo'ldim» deganlar: {await db.count_acks(channel['id'])}"
        if channel["chat"]:
            text += "\n\n💡 A'zolik haqiqatan tekshirilsin desangiz, botni shu kanalda admin qiling. Boshqa hech narsa o'zgartirish shart emas."
    return text, channel_card_kb(channel)


async def _channel(call: CallbackQuery, db: Database) -> dict[str, Any] | None:
    channel = await db.get_channel(int(call.data.split(":")[2]))
    if not channel:
        await call.answer("Bu havola o'chirilgan.", show_alert=True)
    return channel


# ---------------------------------------------------------------------- ko'rish
@router.callback_query(F.data == "adm:ch")
async def cb_list(call: CallbackQuery, state: FSMContext, db: Database) -> None:
    await state.clear()
    await call.answer()
    text, kb = await render_list(call.bot, db)
    if (getattr(call.message, "text", None) or "").startswith("📢"):
        await safe_edit(call.message, text, kb)
    else:
        await call.message.answer(text, reply_markup=kb)


@router.callback_query(F.data.startswith("ch:open:"))
async def cb_open(call: CallbackQuery, db: Database) -> None:
    if channel := await _channel(call, db):
        await call.answer()
        await safe_edit(call.message, *await render_card(call.bot, db, channel))


@router.callback_query(F.data == "ch:preview")
async def cb_preview(call: CallbackQuery, db: Database) -> None:
    """Admin to'siqdan o'tkazilmaydi, shuning uchun foydalanuvchi ko'radigan xabarni alohida ko'rsatamiz."""
    channels = await db.list_channels(active_only=True)
    if not channels:
        await call.answer("Faol havola yo'q.", show_alert=True)
        return
    await call.answer()
    await call.message.answer(
        "👁 Yangi foydalanuvchi shuni ko'radi:\n\n" + GATE_TEXT,
        reply_markup=subscribe_kb([{**c, "trust": False} for c in channels]),
    )


# ---------------------------------------------------------------------- qo'shish
@router.callback_query(F.data == "ch:add")
async def cb_add(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(ChannelState.add)
    await call.answer()
    await call.message.answer(ADD_PROMPT)


@router.message(ChannelState.add)
async def on_add(message: Message, state: FSMContext, db: Database) -> None:
    parsed = parse_channel_message(message)
    if not parsed:
        await message.answer("Tushunmadim. <code>@kanal</code> yoki https://… havola yuboring, yoki /cancel bosing.")
        return
    channel, error = await add_channel(message.bot, db, parsed)
    if not channel:
        await message.answer(f"⚠️ {error}")
        return
    text, kb = await render_card(message.bot, db, channel)
    try:
        await message.answer("✅ Qo'shildi\n\n" + text, reply_markup=kb)
    except TelegramBadRequest:
        # Telegram tugmadagi havolani qabul qilmadi: qoldirsak, hamma foydalanuvchida to'siq xabari chiqmay qoladi
        await db.delete_channel(channel["id"])
        forget_subscription()
        await message.answer("⚠️ Telegram bu havolani qabul qilmadi. To'g'ri havola yuboring yoki /cancel bosing.")
        return
    await state.clear()


# ---------------------------------------------------------------------- o'zgartirish
@router.callback_query(F.data.startswith("ch:toggle:"))
async def cb_toggle(call: CallbackQuery, db: Database) -> None:
    if channel := await _channel(call, db):
        await db.update_channel(channel["id"], active=0 if channel["active"] else 1)
        forget_subscription()
        await call.answer("To'xtatildi" if channel["active"] else "Yoqildi")
        await safe_edit(call.message, *await render_card(call.bot, db, await db.get_channel(channel["id"])))


@router.callback_query(F.data.startswith("ch:name:"))
async def cb_rename(call: CallbackQuery, state: FSMContext, db: Database) -> None:
    if channel := await _channel(call, db):
        await state.set_state(ChannelState.rename)
        await state.update_data(channel_id=channel["id"])
        await call.answer()
        await call.message.answer("✏️ Tugmada ko'rinadigan yangi nomni yuboring. Bekor qilish: /cancel")


@router.message(ChannelState.rename, F.text, ~F.text.startswith("/"))
async def on_rename(message: Message, state: FSMContext, db: Database) -> None:
    channel_id = (await state.get_data())["channel_id"]
    await state.clear()
    await db.update_channel(channel_id, title=trim(message.text, 60))
    channel = await db.get_channel(channel_id)
    if not channel:
        await message.answer("Bu havola o'chirilgan.")
        return
    text, kb = await render_card(message.bot, db, channel)
    await message.answer(text, reply_markup=kb)


@router.callback_query(F.data.startswith("ch:del:"))
async def cb_delete(call: CallbackQuery, db: Database) -> None:
    if channel := await _channel(call, db):
        await call.answer()
        await safe_edit(
            call.message, f"📢 <b>{esc(channel['title'])}</b> ro'yxatdan o'chirilsinmi?", channel_delete_kb(channel["id"])
        )


@router.callback_query(F.data.startswith("ch:delok:"))
async def cb_delete_ok(call: CallbackQuery, db: Database) -> None:
    await db.delete_channel(int(call.data.split(":")[2]))
    forget_subscription()
    await call.answer("O'chirildi")
    await safe_edit(call.message, *await render_list(call.bot, db))
