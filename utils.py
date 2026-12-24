"""Umumiy yordamchi funksiyalar: matn tayyorlash, kartochka, sahifalash."""
import html
from typing import Any

LEVELS = ["A1", "A2", "B1", "B2", "C1"]
KIND_EMOJI = {"video": "🎬", "audio": "🎧", "document": "📄", "voice": "🎙", "link": "🔗"}
KIND_NAME = {"video": "video", "audio": "audio", "document": "fayl", "voice": "ovozli xabar", "link": "havola"}

_BOT_USERNAME = ""


def set_bot_username(username: str) -> None:
    global _BOT_USERNAME
    _BOT_USERNAME = username or ""


def bot_username() -> str:
    return _BOT_USERNAME


def deep_link(item_id: int) -> str:
    return f"https://t.me/{_BOT_USERNAME}?start=i{item_id}"


def esc(text: str | None) -> str:
    return html.escape(text or "", quote=False)


def trim(text: str | None, limit: int) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def rating_text(item: dict[str, Any]) -> str:
    count = item.get("rating_count") or 0
    if not count:
        return ""
    return f"⭐ {item['rating_sum'] / count:.1f} ({count})"


def human_size(size: int | None) -> str:
    if not size:
        return ""
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit in ("B", "KB") else f"{value:.1f} {unit}"
        value /= 1024
    return ""


def human_duration(seconds: int | None) -> str:
    if not seconds:
        return ""
    h, rem = divmod(int(seconds), 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def tag_line(item: dict[str, Any]) -> str:
    words = [w for w in (item.get("tags") or "").split() if w]
    return " ".join(f"#{esc(w)}" for w in words[:8])


def meta_line(item: dict[str, Any]) -> str:
    parts = []
    if item.get("cat_title"):
        parts.append(f"{item.get('cat_emoji') or '📁'} {esc(item['cat_title'])}")
    if item.get("level"):
        parts.append(f"🎚 {item['level']}")
    rt = rating_text(item)
    if rt:
        parts.append(rt)
    if item.get("downloads"):
        parts.append(f"📥 {item['downloads']}")
    return " · ".join(parts)


def build_caption(item: dict[str, Any], limit: int = 1000) -> str:
    """Fayl ostiga yoziladigan caption (Telegram limiti 1024). Escape dan keyin ham sig'adi."""
    emoji = KIND_EMOJI.get(item["kind"], "📄")
    head = f"{emoji} <b>{esc(trim(item['title'], 150))}</b>"
    meta = meta_line(item)
    if meta:
        head += f"\n{meta}"
    budget = 700
    while budget >= 0:
        body = trim(item.get("caption"), budget)
        text = head + (f"\n\n{esc(body)}" if body else "")
        if item["kind"] == "link" and item.get("url"):
            text += f"\n\n🔗 {esc(item['url'])}"
        if len(text) <= limit:
            return text
        budget -= 100
    return head[:limit]


def build_card(item: dict[str, Any]) -> str:
    """Ro'yxatdan bosilganda chiqadigan kartochka (4096 limit)."""
    emoji = KIND_EMOJI.get(item["kind"], "📄")
    lines = [f"{emoji} <b>{esc(trim(item['title'], 200))}</b>"]
    meta = meta_line(item)
    if meta:
        lines.append(meta)
    extra = []
    size = human_size(item.get("file_size"))
    if size:
        extra.append(f"📦 {size}")
    dur = human_duration(item.get("duration"))
    if dur:
        extra.append(f"⏱ {dur}")
    if extra:
        lines.append(" · ".join(extra))
    tags = tag_line(item)
    if tags:
        lines.append(f"🏷 {tags}")
    if item.get("caption"):
        lines.append("")
        lines.append(esc(trim(item["caption"], 1500)))
    if item["kind"] == "link" and item.get("url"):
        lines.append("")
        lines.append(f"🔗 {esc(item['url'])}")
    return "\n".join(lines)


STATUS_LABEL = {"approved": "✅ nashr qilingan", "draft": "📝 qoralama", "pending": "⏳ kutilmoqda"}


def build_admin_card(item: dict[str, Any]) -> str:
    emoji = KIND_EMOJI.get(item["kind"], "📄")
    lines = [
        f"🛠 <b>#{item['id']}</b> · {STATUS_LABEL.get(item['status'], item['status'])}",
        f"{emoji} <b>{esc(trim(item['title'], 200))}</b>",
    ]
    meta = []
    if item.get("cat_title"):
        meta.append(f"{item.get('cat_emoji') or '📁'} {esc(item['cat_title'])}")
    meta.append(f"🎚 {item['level']}" if item.get("level") else "🎚 daraja yo'q")
    meta.append(f"🧩 {KIND_NAME.get(item['kind'], item['kind'])}")
    size = human_size(item.get("file_size"))
    if size:
        meta.append(f"📦 {size}")
    dur = human_duration(item.get("duration"))
    if dur:
        meta.append(f"⏱ {dur}")
    lines.append(" · ".join(meta))
    tags = tag_line(item)
    lines.append(f"🏷 {tags}" if tags else "🏷 teg yo'q")
    if item.get("caption"):
        lines.append(f"📝 <i>{esc(trim(item['caption'], 300))}</i>")
    else:
        lines.append("📝 tavsif yo'q")
    transcript_len = len(item.get("transcript") or "")
    glossary_lines = len([l for l in (item.get("glossary") or "").splitlines() if l.strip()])
    lines.append(f"📃 Matn: {transcript_len} belgi · 🔤 So'zlar: {glossary_lines} qator")
    if item.get("uploader_id") and item.get("source") == "user":
        lines.append(f"👤 Yuklagan: <code>{item['uploader_id']}</code>")
    return "\n".join(lines)


def chunk_text(text: str, size: int = 3500) -> list[str]:
    """Uzun matnni qatorlar bo'yicha bo'laklarga ajratadi."""
    chunks: list[str] = []
    current = ""
    for line in text.splitlines(keepends=True):
        while len(line) > size:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:size])
            line = line[size:]
        if len(current) + len(line) > size:
            chunks.append(current)
            current = ""
        current += line
    if current.strip():
        chunks.append(current)
    return chunks


def pages_count(total: int, per_page: int) -> int:
    return max(1, (total + per_page - 1) // per_page)
