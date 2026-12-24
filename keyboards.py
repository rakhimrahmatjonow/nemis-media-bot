"""Barcha klaviaturalar (reply va inline)."""
from typing import Any, Callable
from urllib.parse import quote

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

from utils import KIND_EMOJI, LEVELS, deep_link, trim

BTN_SEARCH = "🔎 Qidirish"
BTN_LIBRARY = "📚 Kutubxona"
BTN_NEW = "🆕 Yangilar"
BTN_POPULAR = "🔥 Mashhur"
BTN_FAVS = "⭐ Saqlanganlar"
BTN_RANDOM = "🎲 Tasodifiy"
BTN_REQUEST = "🙋 So'rov"
BTN_SUGGEST = "📤 Taklif"
BTN_SETTINGS = "⚙️ Sozlamalar"
BTN_ADMIN = "🛠 Admin panel"

MENU_BUTTONS = {
    BTN_SEARCH, BTN_LIBRARY, BTN_NEW, BTN_POPULAR, BTN_FAVS,
    BTN_RANDOM, BTN_REQUEST, BTN_SUGGEST, BTN_SETTINGS, BTN_ADMIN,
}

Markup = InlineKeyboardMarkup


def _btn(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def cut_bytes(text: str, limit: int) -> str:
    """Telegram callback_data limiti 64 BAYT: kirill harfi 2 bayt bo'lgani uchun baytda kesamiz."""
    return text.encode("utf-8")[:limit].decode("utf-8", errors="ignore")


def main_menu(is_admin: bool) -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text=BTN_SEARCH), KeyboardButton(text=BTN_LIBRARY)],
        [KeyboardButton(text=BTN_NEW), KeyboardButton(text=BTN_POPULAR)],
        [KeyboardButton(text=BTN_FAVS), KeyboardButton(text=BTN_RANDOM)],
        [KeyboardButton(text=BTN_REQUEST), KeyboardButton(text=BTN_SUGGEST)],
        [KeyboardButton(text=BTN_SETTINGS)],
    ]
    if is_admin:
        rows[-1].append(KeyboardButton(text=BTN_ADMIN))
    return ReplyKeyboardMarkup(
        keyboard=rows, resize_keyboard=True, input_field_placeholder="Nom yoki so'z yozing…"
    )


# ---------------------------------------------------------------------- umumiy
def pagination_row(page: int, pages: int, data_for: Callable[[int], str]) -> list[InlineKeyboardButton]:
    row: list[InlineKeyboardButton] = []
    if page > 0:
        row.append(_btn("◀️", data_for(page - 1)))
    row.append(_btn(f"{page + 1}/{pages}", "noop"))
    if page < pages - 1:
        row.append(_btn("▶️", data_for(page + 1)))
    return row


def item_buttons(items: list[dict[str, Any]]) -> list[list[InlineKeyboardButton]]:
    rows = []
    for item in items:
        emoji = item.get("cat_emoji") or KIND_EMOJI.get(item["kind"], "📄")
        label = f"{emoji} {trim(item['title'], 44)}"
        if item.get("level"):
            label += f" · {item['level']}"
        rows.append([_btn(label, f"it:{item['id']}")])
    return rows


def list_kb(
    items: list[dict[str, Any]],
    page: int,
    pages: int,
    data_for: Callable[[int], str],
    top_rows: list[list[InlineKeyboardButton]] | None = None,
    bottom_rows: list[list[InlineKeyboardButton]] | None = None,
) -> Markup:
    rows: list[list[InlineKeyboardButton]] = list(top_rows or [])
    rows.extend(item_buttons(items))
    if pages > 1:
        rows.append(pagination_row(page, pages, data_for))
    rows.extend(bottom_rows or [])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ---------------------------------------------------------------------- kutubxona
def categories_kb(categories: list[dict[str, Any]]) -> Markup:
    rows = [
        [_btn(f"{c['emoji']} {c['title']} ({c['n']})", f"cat:{c['id']}:0:0")] for c in categories
    ]
    rows.append([_btn("🆕 Yangilar", "top:new:0"), _btn("🔥 Mashhur", "top:popular:0")])
    rows.append([_btn("🏆 Eng yuqori baholilar", "top:rating:0")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def level_filter_row(category_id: int, current_code: int) -> list[InlineKeyboardButton]:
    """current_code: 0 = hammasi, 1..5 = A1..C1"""
    row = [_btn(("• " if current_code == 0 else "") + "Hammasi", f"cat:{category_id}:0:0")]
    for idx, level in enumerate(LEVELS, start=1):
        row.append(_btn(("• " if current_code == idx else "") + level, f"cat:{category_id}:{idx}:0"))
    return row


def search_filter_rows(counts: dict[int, int], categories: list[dict[str, Any]], current: int) -> list[list[InlineKeyboardButton]]:
    total = sum(counts.values())
    row = [_btn(("• " if current == 0 else "") + f"Hammasi {total}", "sr:0:0")]
    for cat in categories:
        n = counts.get(cat["id"], 0)
        if n:
            row.append(_btn(("• " if current == cat["id"] else "") + f"{cat['emoji']} {n}", f"sr:{cat['id']}:0"))
    return [row] if len(row) > 2 else []


# ---------------------------------------------------------------------- kontent kartochkasi
def item_card_kb(item: dict[str, Any], is_fav: bool, is_admin: bool) -> Markup:
    item_id = item["id"]
    rows: list[list[InlineKeyboardButton]] = []
    if item["kind"] == "link":
        rows.append([_btn("🔗 Havolani olish", f"get:{item_id}")])
    else:
        rows.append([_btn("📥 Olish", f"get:{item_id}")])
    second = [_btn("⭐ Saqlangan" if is_fav else "☆ Saqlash", f"fv:{item_id}")]
    if item.get("transcript"):
        second.append(_btn("📃 Matn", f"tr:{item_id}"))
    if item.get("glossary"):
        second.append(_btn("🔤 So'zlar", f"gl:{item_id}"))
    rows.append(second)
    if is_admin:
        rows.append([_btn("🛠 Tahrirlash", f"ad:open:{item_id}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def file_kb(item: dict[str, Any], is_fav: bool) -> Markup:
    item_id = item["id"]
    row1 = [_btn("⭐ Saqlangan" if is_fav else "☆ Saqlash", f"fv:{item_id}")]
    if item.get("transcript"):
        row1.append(_btn("📃 Matn", f"tr:{item_id}"))
    if item.get("glossary"):
        row1.append(_btn("🔤 So'zlar", f"gl:{item_id}"))
    rating_row = [_btn(f"{n}⭐", f"rate:{item_id}:{n}") for n in range(1, 6)]
    # Oddiy havola: BotFather'da inline rejim yoqilmagan bo'lsa ham ishlaydi
    share_url = f"https://t.me/share/url?url={quote(deep_link(item_id), safe='')}&text={quote(trim(item['title'], 80))}"
    share = [InlineKeyboardButton(text="📨 Ulashish", url=share_url)]
    return InlineKeyboardMarkup(inline_keyboard=[row1, rating_row, share])


# ---------------------------------------------------------------------- sozlamalar
def level_pick_kb(current: str | None, with_skip: bool = False) -> Markup:
    row = [_btn(("✅ " if current == lv else "") + lv, f"lvl:{lv}") for lv in LEVELS]
    rows = [row]
    if with_skip:
        rows.append([_btn("Keyinroq", "lvl:-")])
    else:
        rows.append([_btn("🚫 Darajani tozalash", "lvl:-")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def settings_kb(user: dict[str, Any], admin_link: str) -> Markup:
    notify = "🔔 Yangiliklar: yoqilgan" if user.get("notify") else "🔕 Yangiliklar: o'chirilgan"
    rows = [
        [_btn(notify, "ntf")],
        [_btn(f"🎚 Darajam: {user.get('level') or 'tanlanmagan'}", "lvlmenu")],
        [_btn("🕒 Oxirgi ko'rganlarim", "hl:0")],
        [InlineKeyboardButton(text="📩 Admin bilan aloqa", url=admin_link)],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def channel_icon(url: str) -> str:
    if not url.startswith("https://t.me/"):
        return "🔗"
    name = url.removeprefix("https://t.me/").split("?")[0].split("/")[0]
    return "🤖" if name.lower().endswith("bot") else "📢"


def subscribe_kb(channels: list[dict[str, Any]]) -> Markup:
    rows = [
        [InlineKeyboardButton(text=f"{channel_icon(c['url'])} {trim(c['title'], 50)}", url=c["url"])] for c in channels
    ]
    # Bot tekshira olmaydigan, aynan shu xabarda ko'rsatilgan havolalar: bosilganda ularga ishonamiz
    trusted = ".".join(str(c["id"]) for c in channels if c["trust"])
    rows.append([_btn("✅ Obuna bo'ldim", f"check_sub:{trusted}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def channels_kb(channels: list[dict[str, Any]]) -> Markup:
    rows = [
        [_btn(f"{channel_icon(c['url']) if c['active'] else '⏸'} {trim(c['title'], 40)}", f"ch:open:{c['id']}")]
        for c in channels
    ]
    rows.append([_btn("➕ Qo'shish", "ch:add"), _btn("👁 Ko'rib chiqish", "ch:preview")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def channel_card_kb(channel: dict[str, Any]) -> Markup:
    cid = channel["id"]
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔗 Havolani ochish", url=channel["url"])],
        [_btn("✏️ Nomi", f"ch:name:{cid}"), _btn("⏸ To'xtatish" if channel["active"] else "▶️ Yoqish", f"ch:toggle:{cid}")],
        [_btn("🗑 O'chirish", f"ch:del:{cid}"), _btn("⬅️ Ro'yxat", "adm:ch")],
    ])


def channel_delete_kb(channel_id: int) -> Markup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [_btn("🗑 Ha, o'chirilsin", f"ch:delok:{channel_id}"), _btn("↩️ Bekor", f"ch:open:{channel_id}")]
    ])


def no_results_kb(suggestion: str | None) -> Markup:
    rows = []
    if suggestion:
        rows.append([_btn(f"🔁 «{trim(suggestion, 40)}»", "dym:" + cut_bytes(suggestion, 60))])
    rows.append([_btn("🙋 Shuni so'rab yuborish", "rq:new")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def suggest_category_kb(categories: list[dict[str, Any]]) -> Markup:
    rows = [[_btn(f"{c['emoji']} {c['title']}", f"sgc:{c['id']}")] for c in categories]
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ---------------------------------------------------------------------- admin
def admin_panel_kb(autopublish: bool) -> Markup:
    rows = [
        [_btn("📊 Statistika", "adm:stats"), _btn("📦 Kontent", "adm:items:0")],
        [_btn("🙋 So'rovlar", "adm:req:0"), _btn("⏳ Kutayotganlar", "adm:pend:0")],
        [_btn("📣 Hammaga xabar", "adm:bc"), _btn("💾 Bazani olish", "adm:db")],
        [_btn("📢 Majburiy kanallar", "adm:ch")],
        [_btn(f"⚡ Avto-nashr: {'ON' if autopublish else 'OFF'}", "adm:auto")],
        [_btn("❓ Qo'llanma", "adm:help")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_item_kb(item: dict[str, Any], categories: list[dict[str, Any]]) -> Markup:
    item_id = item["id"]
    rows: list[list[InlineKeyboardButton]] = []
    cat_buttons = [
        _btn(("✓ " if c["id"] == item.get("category_id") else "") + f"{c['emoji']} {c['title']}", f"ad:cat:{item_id}:{c['id']}")
        for c in categories
    ]
    for i in range(0, len(cat_buttons), 2):
        rows.append(cat_buttons[i:i + 2])
    level_row = [
        _btn(("✓ " if item.get("level") == lv else "") + lv, f"ad:lvl:{item_id}:{lv}") for lv in LEVELS
    ]
    level_row.append(_btn("✖️", f"ad:lvl:{item_id}:-"))
    rows.append(level_row)
    rows.append([
        _btn("✏️ Nom", f"ad:ed:{item_id}:title"),
        _btn("📝 Tavsif", f"ad:ed:{item_id}:caption"),
        _btn("🏷 Teglar", f"ad:ed:{item_id}:tags"),
    ])
    rows.append([
        _btn("📃 Matn/subtitr", f"ad:ed:{item_id}:transcript"),
        _btn("🔤 So'zlar", f"ad:ed:{item_id}:glossary"),
    ])
    if item["kind"] == "link":
        rows.append([_btn("🔗 Havola", f"ad:ed:{item_id}:url")])
    if item["status"] == "approved":
        rows.append([_btn("⏸ Yashirish", f"ad:unp:{item_id}"), _btn("📣 Xabar yuborish", f"ad:ntf:{item_id}")])
    elif item["status"] == "pending":
        rows.append([_btn("✅ Qabul qilish", f"ad:ok:{item_id}"), _btn("❌ Rad etish", f"ad:no:{item_id}")])
    else:
        rows.append([_btn("✅ Nashr qilish", f"ad:pub:{item_id}")])
    rows.append([_btn("👁 Ko'rish", f"it:{item_id}"), _btn("🗑 O'chirish", f"ad:del:{item_id}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def confirm_delete_kb(item_id: int) -> Markup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[_btn("🗑 Ha, o'chirilsin", f"ad:delok:{item_id}"), _btn("↩️ Bekor", f"ad:open:{item_id}")]]
    )


def request_kb(request_id: int) -> Markup:
    return InlineKeyboardMarkup(inline_keyboard=[[_btn("✅ Bajarildi", f"rq:done:{request_id}")]])


def broadcast_confirm_kb() -> Markup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[_btn("✅ Yuborish", "bc:go"), _btn("❌ Bekor", "bc:cancel")]]
    )


def view_item_kb(item_id: int, text: str = "👁 Ko'rish") -> Markup:
    return InlineKeyboardMarkup(inline_keyboard=[[_btn(text, f"it:{item_id}")]])
