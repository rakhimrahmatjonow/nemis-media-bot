"""Ombor kanal: bot admin bo'lgan kanalga tashlangan fayllar avtomatik kutubxonaga qo'shiladi.
Kanaldagi postning caption'ini tahrirlasangiz, botdagi ma'lumot ham yangilanadi."""
import logging

from aiogram import F, Router
from aiogram.filters import BaseFilter
from aiogram.types import Message

from config import Config
from database import Database
from keyboards import admin_item_kb
from parsing import extract_media, parse_caption
from services import notify_admins
from utils import build_admin_card

log = logging.getLogger(__name__)


class IsStorageChannel(BaseFilter):
    async def __call__(self, message: Message, config: Config) -> bool:
        return config.storage_channel_id is not None and message.chat.id == config.storage_channel_id


router = Router(name="channel")
router.channel_post.filter(IsStorageChannel())
router.edited_channel_post.filter(IsStorageChannel())


@router.channel_post(F.video | F.audio | F.document | F.voice)
async def on_channel_post(message: Message, db: Database, config: Config) -> None:
    media = extract_media(message)
    if await db.find_by_unique(media["file_unique_id"]) or await db.find_by_channel_msg(message.message_id):
        return
    parsed = parse_caption(message.caption, media)
    category = await db.get_category_by_slug(parsed["category_slug"])
    if not category:
        categories = await db.list_categories()
        category = categories[0] if categories else None
    item_id = await db.create_item(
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
        status="approved" if config.channel_autopublish else "draft",
        source="channel",
        channel_msg_id=message.message_id,
    )
    item = await db.get_item(item_id)
    categories = await db.list_categories()
    await notify_admins(
        message.bot,
        config,
        "📡 <b>Ombor kanaldan yangi kontent</b>\n\n" + build_admin_card(item),
        admin_item_kb(item, categories),
    )


@router.edited_channel_post(F.video | F.audio | F.document | F.voice)
async def on_channel_edit(message: Message, db: Database) -> None:
    item = await db.find_by_channel_msg(message.message_id)
    if not item:
        return
    media = extract_media(message)
    parsed = parse_caption(message.caption, media)
    fields = {"title": parsed["title"], "caption": parsed["caption"], "tags": parsed["tags"]}
    if parsed["level"]:
        fields["level"] = parsed["level"]
    # kanalda caption'ga aniq bo'lim teg'i yozilgan bo'lsa, bo'limni ham yangilaymiz
    category = await db.get_category_by_slug(parsed["category_slug"])
    if category and message.caption and any(
        t in (message.caption or "").lower() for t in ("#kino", "#film", "#podcast", "#musiqa", "#music", "#darslik", "#kitob")
    ):
        fields["category_id"] = category["id"]
    await db.update_item(item["id"], **fields)
