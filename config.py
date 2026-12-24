"""Bot sozlamalari. Hammasi muhit o'zgaruvchilaridan (Railway -> Variables) o'qiladi."""
import os
from dataclasses import dataclass

try:  # lokal ishga tushirishda .env faylini o'qish (Railway'da shart emas)
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass


def _int_list(value: str) -> list[int]:
    result: list[int] = []
    for part in (value or "").replace(";", ",").split(","):
        part = part.strip()
        if part.lstrip("-").isdigit():
            result.append(int(part))
    return result


def _str_list(value: str) -> list[str]:
    return [p.strip() for p in (value or "").replace(";", ",").split(",") if p.strip()]


def _bool(value: str, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "ha"}


def _default_db_path() -> str:
    # Railway Volume odatda /data ga ulanadi. Volume bo'lmasa baza har deployda o'chib ketadi!
    if os.path.isdir("/data"):
        return "/data/bot.db"
    return "bot.db"


@dataclass(frozen=True)
class Config:
    bot_token: str
    admin_ids: list[int]
    required_channels: list[str]  # majburiy obuna kanallari, masalan ["@rahim_deutsch"]
    storage_channel_id: int | None  # ombor kanal (ixtiyoriy): shu yerga tashlangan fayllar avtomatik qo'shiladi
    channel_autopublish: bool
    db_path: str
    timezone: str
    daily_hour: int
    admin_link: str
    per_page: int


def load_config() -> Config:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("BOT_TOKEN o'rnatilmagan. Railway -> Variables ga BOT_TOKEN qo'shing.")

    storage = os.getenv("STORAGE_CHANNEL_ID", "").strip()
    return Config(
        bot_token=token,
        admin_ids=_int_list(os.getenv("ADMIN_IDS", "")),
        required_channels=_str_list(os.getenv("REQUIRED_CHANNELS", "@rahim_deutsch")),
        storage_channel_id=int(storage) if storage.lstrip("-").isdigit() else None,
        channel_autopublish=_bool(os.getenv("CHANNEL_AUTOPUBLISH"), True),
        db_path=os.getenv("DB_PATH", "").strip() or _default_db_path(),
        timezone=os.getenv("TIMEZONE", "Asia/Tashkent").strip(),
        daily_hour=int(os.getenv("DAILY_HOUR", "9")),
        admin_link=os.getenv("ADMIN_LINK", "https://t.me/rahmatjonov").strip(),
        per_page=int(os.getenv("PER_PAGE", "8")),
    )
