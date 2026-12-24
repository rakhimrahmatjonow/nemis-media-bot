"""Admin yuborgan fayl va caption'dan sarlavha, daraja, kategoriya, teglarni ajratib olish."""
import os
import re
from typing import Any

from aiogram.types import Message

LEVEL_RE = re.compile(r"^(a1|a2|b1|b2|c1)$", re.IGNORECASE)

CATEGORY_ALIASES = {
    "darslik": "darslik", "kitob": "darslik", "book": "darslik", "lehrbuch": "darslik", "pdf": "darslik",
    "kino": "kino", "film": "kino", "movie": "kino", "serial": "kino", "multfilm": "kino",
    "podcast": "podcast", "podkast": "podcast",
    "musiqa": "musiqa", "music": "musiqa", "qoshiq": "musiqa", "lied": "musiqa", "song": "musiqa",
}

VIDEO_EXT = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v"}
AUDIO_EXT = {".mp3", ".m4a", ".ogg", ".wav", ".flac", ".opus"}
BOOK_EXT = {".pdf", ".epub", ".doc", ".docx", ".djvu", ".txt", ".zip", ".rar"}

SRT_TIME_RE = re.compile(r"^\d{2}:\d{2}:\d{2}[,.]\d{3}\s+-->\s+\d{2}:\d{2}:\d{2}[,.]\d{3}")


def extract_media(message: Message) -> dict[str, Any] | None:
    """Xabardagi faylni (video/audio/document/voice) bir xil lug'at ko'rinishiga keltiradi."""
    if message.video:
        obj, kind = message.video, "video"
    elif message.audio:
        obj, kind = message.audio, "audio"
    elif message.document:
        obj, kind = message.document, "document"
    elif message.voice:
        obj, kind = message.voice, "voice"
    else:
        return None
    return {
        "kind": kind,
        "file_id": obj.file_id,
        "file_unique_id": obj.file_unique_id,
        "file_name": getattr(obj, "file_name", None),
        "file_size": getattr(obj, "file_size", None),
        "duration": getattr(obj, "duration", None),
        "mime": getattr(obj, "mime_type", None) or "",
        "audio_title": getattr(obj, "title", None),
        "audio_performer": getattr(obj, "performer", None),
    }


def guess_category_slug(media: dict[str, Any] | None, hashtags: list[str]) -> str:
    for tag in hashtags:
        slug = CATEGORY_ALIASES.get(tag.lower())
        if slug:
            return slug
    if not media:
        return "kino"
    ext = os.path.splitext(media.get("file_name") or "")[1].lower()
    mime = media.get("mime") or ""
    if media["kind"] == "video" or ext in VIDEO_EXT or mime.startswith("video/"):
        return "kino"
    if media["kind"] in ("audio", "voice") or ext in AUDIO_EXT or mime.startswith("audio/"):
        return "musiqa"
    if ext in BOOK_EXT or mime == "application/pdf":
        return "darslik"
    return "darslik"


def parse_caption(caption: str | None, media: dict[str, Any] | None) -> dict[str, Any]:
    """Birinchi qator - sarlavha, qolgani - tavsif. #A2 - daraja, #kino/#podcast/... - kategoriya, boshqa # - teglar."""
    caption = (caption or "").strip()
    hashtags = re.findall(r"(?<!\S)#(\w+)", caption)

    level = None
    category_slug_hint = None
    tags: list[str] = []
    for tag in hashtags:
        if LEVEL_RE.match(tag):
            level = tag.upper()
        elif tag.lower() in CATEGORY_ALIASES:
            category_slug_hint = CATEGORY_ALIASES[tag.lower()]
        else:
            tags.append(tag.lower())

    # hashtaglarni matndan olib tashlaymiz (ular alohida saqlanadi)
    cleaned = re.sub(r"(?<!\S)#\w+", "", caption)  # qator chegaralari saqlanadi
    lines = [line.strip() for line in cleaned.splitlines()]
    non_empty = [line for line in lines if line]

    title = ""
    body = ""
    if non_empty:
        title = re.sub(r"\s+", " ", non_empty[0])
        first_index = lines.index(non_empty[0])
        body = "\n".join(lines[first_index + 1:]).strip()
    if not title and media:
        performer = media.get("audio_performer")
        audio_title = media.get("audio_title")
        if audio_title:
            title = f"{performer} - {audio_title}" if performer else audio_title
        elif media.get("file_name"):
            title = os.path.splitext(media["file_name"])[0].replace("_", " ").replace(".", " ").strip()
    if not title:
        title = "Nomsiz"

    slug = category_slug_hint or guess_category_slug(media, hashtags)
    return {
        "title": title[:200],
        "caption": body[:3000],
        "tags": " ".join(dict.fromkeys(tags)),
        "level": level,
        "category_slug": slug,
    }


def clean_subtitle_text(text: str, filename: str | None = None) -> str:
    """.srt faylidan raqam va vaqt qatorlarini olib tashlab, sof matn qoldiradi."""
    is_srt = (filename or "").lower().endswith((".srt", ".vtt"))
    if not is_srt and not SRT_TIME_RE.search(text):
        return text.strip()
    out: list[str] = []
    for line in text.splitlines():
        s = line.strip().lstrip("\ufeff")
        if not s or s.isdigit() or s.upper() == "WEBVTT" or SRT_TIME_RE.match(s):
            continue
        s = re.sub(r"<[^>]+>", "", s)
        if s:
            out.append(s)
    return "\n".join(out)


URL_RE = re.compile(r"https?://[^\s<>\"]+")


def parse_link_text(text: str) -> dict[str, Any] | None:
    """Matndan havolani ajratadi: havoladan oldingi/keyingi matn - nom va tavsif."""
    match = URL_RE.search(text or "")
    if not match:
        return None
    url = match.group(0)
    rest = (text.replace(url, " ")).strip()
    parsed = parse_caption(rest, None)
    if parsed["title"] == "Nomsiz":
        parsed["title"] = re.sub(r"^https?://(www\.)?", "", url).split("/")[0]
    parsed["url"] = url
    return parsed
