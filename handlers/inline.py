"""Inline rejim: istalgan chatda @bot_nomi so'z. Natijani bosganda kontentga olib boruvchi havola yuboriladi."""
from aiogram import Router
from aiogram.types import InlineQuery, InlineQueryResultArticle, InputTextMessageContent

from database import Database
from utils import KIND_EMOJI, deep_link, esc, trim

router = Router(name="inline")


@router.inline_query()
async def on_inline(query: InlineQuery, db: Database) -> None:
    text = (query.query or "").strip()
    if text:
        items = (await db.search(text, limit=30))
    else:
        items, _ = await db.list_items(order="new", limit=20)

    results = []
    for item in items[:30]:
        emoji = item.get("cat_emoji") or KIND_EMOJI.get(item["kind"], "📄")
        description_parts = []
        if item.get("level"):
            description_parts.append(item["level"])
        if item.get("caption"):
            description_parts.append(trim(item["caption"], 80))
        message_text = (
            f"{emoji} <b>{esc(trim(item['title'], 150))}</b>\n"
            f"{'🎚 ' + item['level'] + chr(10) if item.get('level') else ''}"
            f"\n👉 <a href=\"{deep_link(item['id'])}\">Botda ochish</a>"
        )
        results.append(
            InlineQueryResultArticle(
                id=str(item["id"]),
                title=f"{emoji} {trim(item['title'], 60)}",
                description=" · ".join(description_parts) or None,
                input_message_content=InputTextMessageContent(message_text=message_text, parse_mode="HTML"),
            )
        )
    await query.answer(results, cache_time=20, is_personal=False)
