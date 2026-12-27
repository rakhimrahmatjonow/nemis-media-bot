"""Soxta Telegram sessiyasi bilan butun botni sinash (tarmoqsiz)."""
import asyncio, os, sys, tempfile, time, io
sys.path.insert(0, ""+os.path.dirname(os.path.dirname(os.path.abspath(__file__)))+"")
os.environ["BOT_TOKEN"] = "1:test"

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import (GetMe, SendMessage, GetChatMember, GetFile)
from aiogram.types import Message, User, Chat, ChatMemberMember, ChatMemberLeft, ChatMemberAdministrator, ChatFullInfo, File, MessageId
from aiogram.exceptions import TelegramBadRequest

from config import Config
from database import Database
from handlers import build_router
from middlewares import UserMiddleware
from utils import set_bot_username
import keyboards as K

ADMIN, USER, CH = 111, 222, -1001

class FakeSession(BaseSession):
    def __init__(self):
        super().__init__(); self.calls = []; self.file_bytes = b""; self.left = set(); self.admin_in = set(); self.chats = {}; self.bad_url = None; self.mid = 1000
    async def close(self): pass
    async def stream_content(self, url, headers=None, timeout=30, chunk_size=65536, raise_for_status=True):
        yield self.file_bytes
    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        name = type(method).__name__
        self.mid += 1
        if name == "GetMe": return User(id=999, is_bot=True, first_name="bot", username="testbot")
        if name == "GetChatMember" and method.user_id == 1:  # botning o'zi
            if str(method.chat_id) not in self.admin_in: raise TelegramBadRequest(method=method, message="member list is inaccessible")
            return ChatMemberAdministrator.model_construct(status="administrator")
        if name == "GetChat":
            if str(method.chat_id) not in self.chats: raise TelegramBadRequest(method=method, message="chat not found")
            return ChatFullInfo.model_construct(**{"username": None, "invite_link": None, "type": "channel", **self.chats[str(method.chat_id)]})
        if name == "GetChatMember":
            if method.user_id in self.left: return ChatMemberLeft(user=User(id=method.user_id, is_bot=False, first_name="x"))
            return ChatMemberMember(user=User(id=method.user_id, is_bot=False, first_name="x"))
        if name == "GetFile": return File(file_id=method.file_id, file_unique_id="u", file_path="p")
        if self.bad_url and self.bad_url in str(getattr(method, "reply_markup", "")): raise TelegramBadRequest(method=method, message="BUTTON_URL_INVALID")
        if name == "CopyMessage": return MessageId(message_id=self.mid)
        if name.startswith(("Send", "Edit")) and name not in ("EditMessageReplyMarkup",):
            return Message(message_id=self.mid, date=int(time.time()), chat=Chat(id=getattr(method, "chat_id", 1), type="private"))
        if name == "EditMessageReplyMarkup":
            return Message(message_id=self.mid, date=int(time.time()), chat=Chat(id=1, type="private"))
        return True
    def of(self, name): return [c for c in self.calls if type(c).__name__ == name]
    def clear(self): self.calls.clear()

uid = 0
def user_dict(i): return {"id": i, "is_bot": False, "first_name": f"U{i}", "username": f"u{i}"}
def msg(chat_id, from_id, **extra):
    global uid; uid += 1
    d = {"message_id": uid + 5000, "date": int(time.time()), "chat": {"id": chat_id, "type": "private"}, "from": user_dict(from_id)}
    d.update(extra); return {"update_id": uid, "message": d}
def text(i, t):
    extra = {"text": t}
    if t.startswith("/"):
        cmd = t.split()[0]; extra["entities"] = [{"type": "bot_command", "offset": 0, "length": len(cmd)}]
    return msg(i, i, **extra)
def media(i, kind, fid, caption=None, name=None, size=1000):
    obj = {"file_id": fid, "file_unique_id": "uq_" + fid, "file_size": size}
    if kind == "video": obj.update(width=1, height=1, duration=100)
    if kind == "document": obj.update(file_name=name or "x.pdf", mime_type="application/pdf")
    if kind == "audio": obj.update(duration=60, title="Song", performer="Band")
    extra = {kind: obj}
    if caption: extra["caption"] = caption
    return msg(i, i, **extra)
def cb(i, data, message_text="x", markup=None):
    global uid; uid += 1
    m = {"message_id": uid + 9000, "date": int(time.time()), "chat": {"id": i, "type": "private"}, "text": message_text, "from": {"id": 999, "is_bot": True, "first_name": "bot"}}
    return {"update_id": uid, "callback_query": {"id": str(uid), "from": user_dict(i), "chat_instance": "ci", "message": m, "data": data}}

fails = 0
def check(name, cond, info=""):
    global fails
    print(("OK   " if cond else "FAIL ") + name + (f"  [{info}]" if (info and not cond) else ""))
    fails += (not cond)

def texts(s, name="SendMessage"): return [getattr(c, "text", "") or "" for c in s.of(name)]
def buttons(c):
    rm = getattr(c, "reply_markup", None)
    if not rm or not hasattr(rm, "inline_keyboard"): return []
    return [b.callback_data or b.url or b.switch_inline_query for row in rm.inline_keyboard for b in row]

async def main():
    path = os.path.join(tempfile.mkdtemp(), "t.db")
    config = Config(bot_token="1:test", admin_ids=[ADMIN], required_channels=[], storage_channel_id=CH,
                    channel_autopublish=True, db_path=path, timezone="Asia/Tashkent", daily_hour=9,
                    admin_link="https://t.me/rahmatjonov", per_page=8)
    db = Database(path); await db.connect()
    session = FakeSession()
    bot = Bot("1:test", session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    set_bot_username("testbot")
    dp = Dispatcher(storage=MemoryStorage(), db=db, config=config)
    mw = UserMiddleware(db, config)
    dp.message.outer_middleware(mw); dp.callback_query.outer_middleware(mw)
    dp.include_router(build_router())
    feed = lambda u: dp.feed_raw_update(bot, u)
    print("used updates:", sorted(dp.resolve_used_update_types()))

    # 1. /start
    await feed(text(USER, "/start"))
    check("start: welcome + level picker", len(session.of("SendMessage")) == 2 and any("lvl:A1" in b for b in buttons(session.of("SendMessage")[1]) if b), texts(session))
    await feed(cb(USER, "lvl:B1")); check("level saved", (await db.get_user(USER))["level"] == "B1")

    # 2. admin upload video -> draft card
    session.clear()
    await feed(media(ADMIN, "video", "vid1", "Good Bye Lenin\n#kino #B1 #ddr\nBerlinda oila haqida film, Straßenbahn"))
    items, total = await db.list_items(status=None)
    check("admin upload creates draft", total == 1 and items[0]["status"] == "draft" and items[0]["level"] == "B1" and items[0]["cat_slug"] == "kino", items)
    check("admin card has publish button", any("ad:pub:1" in b for c in session.of("SendMessage") for b in buttons(c) if b))
    await feed(cb(ADMIN, "ad:pub:1", "🛠 card")); check("publish", (await db.get_item(1))["status"] == "approved")
    # duplicate upload
    session.clear(); await feed(media(ADMIN, "video", "vid1", "again")); check("duplicate detected", any("allaqachon" in t for t in texts(session)))
    # pdf with autopublish on
    await feed(text(ADMIN, "/autopublish on"))
    await feed(media(ADMIN, "document", "pdf1", "Menschen A1 Kursbuch\n#A1\nKühlschrank, Staubsauger va boshqa uy so'zlari", name="menschen.pdf"))
    it2 = await db.get_item(2); check("autopublish doc -> darslik approved", it2 and it2["status"] == "approved" and it2["cat_slug"] == "darslik", it2)
    await feed(media(ADMIN, "audio", "aud1", None))
    it3 = await db.get_item(3); check("audio no caption -> title from tags, musiqa", it3 and it3["title"] == "Band - Song" and it3["cat_slug"] == "musiqa", it3)
    await feed(text(ADMIN, "Easy German Podcast #podcast #A2 https://youtu.be/xyz"))
    it4 = await db.get_item(4); check("admin link item", it4 and it4["kind"] == "link" and it4["cat_slug"] == "podcast" and it4["status"] == "approved", it4)

    # 3. user search
    session.clear(); await feed(text(USER, "kuhlschrank"))
    sm = session.of("SendMessage"); check("search finds caption word", sm and "it:2" in buttons(sm[-1]), texts(session))
    session.clear(); await feed(text(USER, "strassenbahn"))
    check("search straßenbahn via caption", "it:1" in buttons(session.of("SendMessage")[-1]))
    session.clear(); await feed(text(USER, "Lenin"))
    check("search title", "it:1" in buttons(session.of("SendMessage")[-1]))
    session.clear(); await feed(text(USER, "Lenn"))
    check("search typo -> suggestion button", any(b and b.startswith("dym:") for c in session.of("SendMessage") for b in buttons(c)), texts(session))
    session.clear(); await feed(text(USER, "qwertyuiop"))
    check("no result + request button", any("rq:new" in (b or "") for c in session.of("SendMessage") for b in buttons(c)))
    await feed(cb(USER, "rq:new"))
    check("request created + admin notified", (await db.list_open_requests(5, 0))[1] == 1 and any(c.chat_id == ADMIN for c in session.of("SendMessage")))
    await feed(cb(ADMIN, "rq:done:1")); check("request done notifies user", any(c.chat_id == USER and "yangilik" in c.text for c in session.of("SendMessage")))

    # 4. open item, get file, fav, rate
    session.clear(); await feed(cb(USER, "it:1"))
    check("card sent with get button", any("get:1" in b for c in session.of("SendMessage") for b in buttons(c) if b))
    session.clear(); await feed(cb(USER, "get:1"))
    check("video sent", len(session.of("SendVideo")) == 1 and (await db.get_item(1))["downloads"] == 1)
    await feed(cb(USER, "get:2")); check("document sent", len(session.of("SendDocument")) == 1)
    await feed(cb(USER, "get:3")); check("audio sent", len(session.of("SendAudio")) == 1)
    session.clear(); await feed(cb(USER, "get:4")); check("link sent as message", any("youtu.be" in t for t in texts(session)))
    await feed(cb(USER, "fv:1")); check("favorite toggled on", await db.is_favorite(USER, 1))
    await feed(cb(USER, "rate:1:5")); check("rating saved", (await db.get_item(1))["rating_count"] == 1)
    session.clear(); await feed(text(USER, K.BTN_FAVS)); check("favorites list", any("it:1" in b for c in session.of("SendMessage") for b in buttons(c) if b))
    session.clear(); await feed(text(USER, K.BTN_LIBRARY)); check("library categories", any("cat:1:0:0" in b for c in session.of("SendMessage") for b in buttons(c) if b))
    session.clear(); await feed(cb(USER, "cat:2:0:0")); check("category listing edits message", session.of("EditMessageText") and "it:1" in buttons(session.of("EditMessageText")[-1]))
    session.clear(); await feed(cb(USER, "cat:2:3:0")); check("category + level filter", session.of("EditMessageText") and "it:1" in buttons(session.of("EditMessageText")[-1]))
    session.clear(); await feed(text(USER, K.BTN_RANDOM)); check("random item", len(session.of("SendMessage")) == 1)
    session.clear(); await feed(text(USER, K.BTN_NEW)); check("new list", "it:4" in buttons(session.of("SendMessage")[-1]))

    # 5. deep link
    session.clear(); await feed(text(USER, "/start i2")); check("deep link opens card", any("get:2" in b for c in session.of("SendMessage") for b in buttons(c) if b))

    # 6. edit transcript via srt document by admin
    session.clear(); await feed(cb(ADMIN, "ad:ed:1:transcript"))
    session.file_bytes = "1\n00:00:01,000 --> 00:00:03,000\nIch brauche hunderttausend Mark\n".encode()
    await feed(media(ADMIN, "document", "srt1", None, name="lenin.srt", size=100))
    check("transcript saved from srt", "hunderttausend" in (await db.get_item(1))["transcript"] and "-->" not in (await db.get_item(1))["transcript"], (await db.get_item(1))["transcript"])
    session.clear(); await feed(text(USER, "hunderttausend")); check("search in transcript", "it:1" in buttons(session.of("SendMessage")[-1]))
    session.clear(); await feed(cb(USER, "tr:1")); check("transcript button sends text", any("hunderttausend" in t for t in texts(session)))
    # edit tags/title
    await feed(cb(ADMIN, "ad:ed:1:tags")); await feed(text(ADMIN, "#Komodie  Berlin")); check("tags normalized", (await db.get_item(1))["tags"] == "komodie berlin", (await db.get_item(1))["tags"])
    await feed(cb(ADMIN, "ad:ed:1:glossary")); await feed(text(ADMIN, "die Mauer - devor\nder Osten - sharq"))
    session.clear(); await feed(text(USER, "devor")); check("search glossary", "it:1" in buttons(session.of("SendMessage")[-1]))
    await feed(cb(ADMIN, "ad:cat:1:3")); check("category change", (await db.get_item(1))["category_id"] == 3)
    await feed(cb(ADMIN, "ad:lvl:1:-")); check("level cleared", (await db.get_item(1))["level"] is None)

    # 7. suggestion flow
    session.clear(); await feed(text(USER, K.BTN_SUGGEST)); check("suggest shows categories", any("sgc:2" in b for c in session.of("SendMessage") for b in buttons(c) if b))
    await feed(cb(USER, "sgc:2"))
    await feed(media(USER, "video", "uvid1", "Lola rennt\n#A2"))
    pend = await db.list_items(status="pending")
    check("suggestion pending", pend[1] == 1 and pend[0][0]["uploader_id"] == USER and pend[0][0]["cat_slug"] == "kino", pend)
    check("admin notified of suggestion", any(c.chat_id == ADMIN and any(b and b.startswith("ad:ok:") for b in buttons(c)) for c in session.of("SendMessage")))
    pid = pend[0][0]["id"]
    session.clear(); await feed(text(USER, "lola")); check("pending hidden from search", "it:" not in "".join(b or "" for c in session.of("SendMessage") for b in buttons(c)))
    session.clear(); await feed(cb(ADMIN, f"ad:ok:{pid}")); check("accepted -> approved, uploader notified", (await db.get_item(pid))["status"] == "approved" and any(c.chat_id == USER for c in session.of("SendMessage")))
    session.clear(); await feed(text(USER, "lola")); check("approved visible", f"it:{pid}" in "".join(b or "" for c in session.of("SendMessage") for b in buttons(c)))
    # reject flow
    await feed(text(USER, K.BTN_SUGGEST)); await feed(cb(USER, "sgc:1")); await feed(text(USER, "https://example.com/book Schöne Bücher #B1"))
    rid = (await db.list_items(status="pending"))[0][0]["id"]; await feed(cb(ADMIN, f"ad:no:{rid}")); check("rejected -> deleted", await db.get_item(rid) is None)

    # 8. menu button escapes FSM state
    await feed(text(USER, K.BTN_REQUEST)); session.clear(); await feed(text(USER, K.BTN_LIBRARY))
    check("menu button works inside state", any("cat:1:0:0" in b for c in session.of("SendMessage") for b in buttons(c) if b))
    session.clear(); await feed(text(USER, "oddiy qidiruv matni")); check("after escape plain text = search (not request)", (await db.list_open_requests(5, 0))[1] == 0)

    # 9. inline
    session.clear()
    await feed({"update_id": 99001, "inline_query": {"id": "q1", "from": user_dict(USER), "query": "lenin", "offset": ""}})
    ans = session.of("AnswerInlineQuery"); check("inline answers 1 result", ans and len(ans[0].results) == 1 and "start=i1" in ans[0].results[0].input_message_content.message_text, ans)

    # 10. channel posts
    session.clear()
    await feed({"update_id": 99002, "channel_post": {"message_id": 77, "date": int(time.time()), "chat": {"id": CH, "type": "channel", "title": "ST"},
                "video": {"file_id": "cv1", "file_unique_id": "uq_cv1", "width": 1, "height": 1, "duration": 5}, "caption": "Dark #serial #B2\nQorong'u serial"}})
    ci = await db.find_by_channel_msg(77); check("channel post indexed + approved", ci and ci["status"] == "approved" and ci["level"] == "B2" and ci["cat_slug"] == "kino", ci)
    check("admin notified about channel item", any(c.chat_id == ADMIN for c in session.of("SendMessage")))
    await feed({"update_id": 99003, "edited_channel_post": {"message_id": 77, "date": int(time.time()), "edit_date": int(time.time()), "chat": {"id": CH, "type": "channel", "title": "ST"},
                "video": {"file_id": "cv1", "file_unique_id": "uq_cv1", "width": 1, "height": 1, "duration": 5}, "caption": "Dark Staffel 1 #B2\nYangilangan tavsif"}})
    ci = await db.find_by_channel_msg(77); check("channel edit updates title", ci["title"] == "Dark Staffel 1" and "Yangilangan" in ci["caption"], ci)
    # other channel ignored
    await feed({"update_id": 99004, "channel_post": {"message_id": 78, "date": int(time.time()), "chat": {"id": -555, "type": "channel", "title": "O"}, "video": {"file_id": "cv2", "file_unique_id": "uq_cv2", "width": 1, "height": 1, "duration": 5}, "caption": "x"}})
    check("other channel ignored", await db.find_by_channel_msg(78) is None)

    # 11. broadcast
    session.clear()
    await feed(cb(ADMIN, "adm:bc")); await feed(text(ADMIN, "Salom hammaga")); await feed(cb(ADMIN, "bc:go"))
    await asyncio.sleep(0.5)
    check("broadcast copy calls", len(session.of("CopyMessage")) == 2, len(session.of("CopyMessage")))

    # 12. non-admin cannot use admin things
    session.clear(); await feed(cb(USER, "ad:del:1")); check("non-admin admin-callback ignored", (await db.get_item(1)) is not None and not session.of("EditMessageText"))
    await feed(media(USER, "video", "hack1", "hack")); check("non-admin upload ignored", await db.find_by_unique("uq_hack1") is None)
    await feed(text(USER, "/admin")); 
    # 13. stats / panel
    session.clear(); await feed(text(ADMIN, K.BTN_ADMIN)); check("admin panel opens", any("adm:stats" in b for c in session.of("SendMessage") for b in buttons(c) if b))
    session.clear(); await feed(cb(ADMIN, "adm:stats")); check("stats", any("Statistika" in t for t in texts(session)) and any("qwertyuiop" in t for t in texts(session)), texts(session))
    session.clear(); await feed(cb(ADMIN, "adm:items:0", "📦 x")); check("admin items list", session.of("SendMessage") or session.of("EditMessageText"))
    session.clear(); await feed(cb(ADMIN, "adm:db")); check("db backup sent", len(session.of("SendDocument")) == 1)
    # delete
    await feed(cb(ADMIN, "ad:delok:3")); check("delete item", await db.get_item(3) is None)

    # 14. subscription gate
    import subscription as SUB
    session.admin_in = {"-1009"}; session.chats = {"@rahim_deutsch": {"id": -1009, "title": "Rahim Deutsch", "username": "rahim_deutsch"}}
    seeded = Config(**{**config.__dict__, "required_channels": ["@rahim_deutsch"]})
    await SUB.seed_channels(bot, db, seeded); await SUB.seed_channels(bot, db, seeded)
    rd = await db.list_channels(); check("env channel seeded once", len(rd) == 1 and rd[0]["chat"] == "-1009" and rd[0]["title"] == "Rahim Deutsch", rd)
    session.left.add(333); session.clear()
    await feed(text(333, "salom"))
    check("unsubscribed user gets gate", any("obuna" in t for t in texts(session)) and not any("natija" in t for t in texts(session)), texts(session))

    session.left.discard(333); session.clear(); await feed(cb(333, "check_sub"))
    check("check_sub passes after joining", any("Salom" in t for t in texts(session)) , texts(session))
    await db.update_channel(1, active=0); SUB.forget_subscription()
    # 15. scheduler jobs
    import scheduler
    session.clear(); await scheduler.daily_pick(bot, db); check("daily pick sends", len(session.of("SendMessage")) >= 1)
    session.clear(); await scheduler.send_backup(bot, db, config); check("backup sends", len(session.of("SendDocument")) == 1)

    # 16. regressiyalar
    from parsing import parse_caption
    from aiogram.types import InaccessibleMessage
    p = parse_caption("Nom\n#A2 Tavsif matni", {"kind": "video"})
    check("tag line keeps title/body apart", p["title"] == "Nom" and p["caption"] == "Tavsif matni", p)
    kb = K.no_results_kb("о" * 60); check("callback_data <= 64 bytes", len(kb.inline_keyboard[0][0].callback_data.encode()) <= 64)
    u = cb(USER, "cat:2:0:0"); u["callback_query"]["message"] = {"chat": {"id": USER, "type": "private"}, "message_id": 5, "date": 0}
    session.clear(); await feed(u); check("old message button sends new list", len(session.of("SendMessage")) == 1 and not any("Xatolik" in t for t in texts(session)), texts(session))
    for data in ("hl:0", "fv:1", "lvlmenu", "sr:0:0", "check_sub"):
        u = cb(USER, data); u["callback_query"]["message"] = {"chat": {"id": USER, "type": "private"}, "message_id": 5, "date": 0}
        session.clear(); await feed(u); check(f"old message {data}", not any("Xatolik" in (getattr(c, "text", "") or "") for c in session.calls))
    for data in ("ad:open:1", "adm:items:0", "ad:lvl:1:A1"):
        u = cb(ADMIN, data); u["callback_query"]["message"] = {"chat": {"id": ADMIN, "type": "private"}, "message_id": 5, "date": 0}
        session.clear(); await feed(u); check(f"old message {data}", not any("Xatolik" in (getattr(c, "text", "") or "") for c in session.calls))
    check("duplicate category -> None", await db.add_category("🎭", "Teatr") and await db.add_category("🎭", "Teatr") is None)
    ue = await db.create_item(kind="video", title="Ueberraschung", status="approved")
    check("über finds ue-spelling", [r["id"] for r in await db.search("Überraschung")] == [ue])
    await db.conn.execute("INSERT INTO settings VALUES('a','b')")
    await db.backup_to(path + ".bak"); await db.conn.commit()
    import sqlite3
    check("backup during write is a valid db", sqlite3.connect(path + ".bak").execute("select count(*) from items").fetchone()[0] > 0)
    await db.update_channel(1, active=1); SUB.forget_subscription(); session.left.add(444); await feed(text(444, "/start i1")); session.left.discard(444); session.clear()
    await feed(cb(444, "check_sub")); await db.update_channel(1, active=0); SUB.forget_subscription()
    check("deep link survives subscription gate", any("get:1" in (b or "") for c in session.of("SendMessage") for b in buttons(c)))
    session.clear(); await feed(media(USER, "video", "h2", "x")); check("stray file gets hint", any("Taklif" in t for t in texts(session)))
    await feed(text(USER, K.BTN_REQUEST)); session.clear(); await feed(media(USER, "video", "h3", "x")); check("wrong step gets hint", any("/cancel" in t for t in texts(session)))
    orig = db.get_item
    async def boom(*a): raise RuntimeError("test")
    db.get_item = boom; session.clear(); await feed(cb(USER, "it:1")); db.get_item = orig
    check("handler error is reported to user", any("Xatolik" in (c.text or "") for c in session.of("AnswerCallbackQuery")))

    # 17. eski bazadan ko'chirish (sun'iy ma'lumot)
    import sqlite3 as sq
    old = path + ".old.db"; o = sq.connect(old)
    o.executescript("""
    CREATE TABLE users(user_id INTEGER, full_name TEXT, username TEXT, is_blocked INTEGER, last_activity_date TEXT, joined_at TEXT);
    CREATE TABLE categories(id INTEGER, name TEXT, parent_id INTEGER, type TEXT, sort_order INTEGER);
    CREATE TABLE books(id INTEGER, category_id INTEGER, title TEXT, file_id TEXT, caption TEXT, upload_date TEXT, views INTEGER, sort_order INTEGER);
    CREATE TABLE user_progress(user_id INTEGER, level TEXT); CREATE TABLE saved_books(user_id INTEGER, book_id INTEGER, saved_at TEXT);
    INSERT INTO users VALUES(901,'Ali','ali',0,'2020-01-01','2020-01-01 10:00:00'),(902,'Vali',NULL,1,'2020-01-01','2020-01-01 10:00:00');
    INSERT INTO categories VALUES(1,'📚 Grammatika',NULL,'darslik',1),(2,'A1',1,'darslik',1),(3,'1-dars',2,'darslik',1),(4,'2-dars',2,'darslik',2),(5,'sprechen mavzulari',NULL,'darslik',2);
    INSERT INTO books VALUES(1,3,'1-Dars','old1','📚 1-BO’LIM: ALIFBO\n\nTovushlar','2026-11-24',272,0),(2,4,'2-Dars','old2','x','2026-11-24',5,0),(3,5,'Telc','old3','y','2026-11-24',1,0);
    INSERT INTO user_progress VALUES(901,'B1'),(901,'A1'); INSERT INTO saved_books VALUES(901,1,'2026-11-25');
    """); o.commit(); o.close()
    session.file_bytes = open(old, "rb").read(); session.clear()
    await feed(media(ADMIN, "document", "olddb", None, name="bot_old.db"))
    lst = {r["file_id"]: r for r in (await db.list_items(limit=99))[0]}
    check("import: report", any("Ko'chirildi" in t for t in texts(session)), texts(session))
    check("import: title, level, category, views", lst["old1"]["title"] == "1-Dars: ALIFBO" and lst["old1"]["level"] == "A1" and lst["old1"]["cat_slug"] == "darslik" and lst["old1"]["downloads"] == 272, lst["old1"])
    check("import: order and own category", lst["old1"]["id"] > lst["old2"]["id"] and lst["old3"]["cat_title"] == "Sprechen mavzulari")
    check("import: user level, ban, favorite", (await db.get_user(901))["level"] == "B1" and (await db.get_user(902))["banned"] == 1 and await db.is_favorite(901, lst["old1"]["id"]))
    check("import: idle user skipped by daily pick, reached by broadcast", 901 not in [u["user_id"] for u in await db.notify_user_ids(7)] and 901 in await db.all_active_user_ids())
    n = (await db.list_items())[1]; await feed(media(ADMIN, "document", "olddb", None, name="bot_old.db"))
    check("import: repeat adds nothing", (await db.list_items())[1] == n and (await db.get_item(lst["old1"]["id"]))["downloads"] == 272)
    session.file_bytes = b"not a database"; session.clear(); await feed(media(ADMIN, "document", "bad", None, name="x.db"))
    check("import: wrong file refused", any("buzilgan" in t for t in texts(session)), texts(session))
    session.clear(); await feed(media(USER, "document", "bad2", None, name="x.db")); check("import: admin only", not any("ko'chiril" in t for t in texts(session)))

    # 17b. guruhlarda bot jim turadi
    def group(frm, txt, **extra):
        u = msg(-10055, 1, text=txt, **extra); u["message"]["chat"] = {"id": -10055, "type": "supergroup", "title": "G"}; u["message"]["from"] = frm
        if txt.startswith("/"): u["message"]["entities"] = [{"type": "bot_command", "offset": 0, "length": len(txt)}]
        return u
    anon = {"id": 1087968824, "is_bot": True, "first_name": "Group", "username": "GroupAnonymousBot"}
    chan = {"id": 136817688, "is_bot": True, "first_name": "Channel", "username": "Channel_Bot"}
    for who, frm in (("member", user_dict(USER)), ("admin", user_dict(ADMIN)), ("anonymous admin", anon), ("channel identity", chan)):
        session.clear()
        for t in ("Lenin", "/start", "/help", K.BTN_LIBRARY): await feed(group(frm, t))
        check(f"group: silent for {who}", not session.calls, [type(c).__name__ for c in session.calls])
    u = cb(USER, "it:2"); u["callback_query"]["message"]["chat"] = {"id": -10055, "type": "supergroup", "title": "G"}
    session.clear(); await feed(u); check("group: button sends nothing to group", not session.of("SendMessage") and len(session.of("AnswerCallbackQuery")) == 1)
    await feed(text(USER, "/cancel"))  # yuqoridagi test so'rov bosqichida qoldirgan
    session.clear(); await feed(text(USER, "Menschen")); check("private chat still works", "it:2" in [b for c in session.of("SendMessage") for b in buttons(c)], texts(session))

    # 18. majburiy kanallar admin paneldan
    P = SUB.parse_channel_input
    check("parse @channel", P("@my_kanal") == {"chat": "@my_kanal", "url": "https://t.me/my_kanal", "title": "@my_kanal", "custom_title": ""}, P("@my_kanal"))
    r = P("https://t.me/prufling_bot?start=ref_5 Prüfling – imtihon"); check("parse bot referral keeps link and name", r["chat"] is None and r["url"] == "https://t.me/prufling_bot?start=ref_5" and r["custom_title"] == "Prüfling – imtihon", r)
    check("parse without https", P("t.me/kanal_x")["url"] == "https://t.me/kanal_x"); check("parse post link", P("https://t.me/kanal_x/15")["url"] == "https://t.me/kanal_x")
    r = P("-1001234567 https://t.me/+AbC_d"); check("parse private id + invite", r["chat"] == "-1001234567" and r["url"] == "https://t.me/+AbC_d", r)
    check("parse website", P("https://instagram.com/rahim.deutsch")["chat"] is None); check("parse garbage", P("salom") is None and P("") is None)

    async def gate(i):
        session.clear(); await feed(text(i, K.BTN_LIBRARY)); m = session.of("SendMessage")
        return next((b for c in m for b in buttons(c) if b and b.startswith("check_sub")), None), [b for c in m for b in buttons(c) if b]
    session.clear(); await feed(text(ADMIN, K.BTN_ADMIN)); check("panel has channels button", any("adm:ch" == b for c in session.of("SendMessage") for b in buttons(c)))
    await feed(cb(ADMIN, "adm:ch")); await feed(cb(ADMIN, "ch:add")); await feed(text(ADMIN, "https://t.me/prufling_bot?start=ref_5 Prüfling"))
    bot_ch = (await db.list_channels())[-1]; check("bot link added", bot_ch["title"] == "Prüfling" and bot_ch["chat"] is None, bot_ch)
    data, bs = await gate(501); check("trust link shown", "https://t.me/prufling_bot?start=ref_5" in bs and data == f"check_sub:{bot_ch['id']}", bs)
    data2, _ = await gate(501); check("still gated until pressed", data2 == data)
    session.clear(); await feed(cb(501, data)); check("user's word is trusted", any("Salom" in t for t in texts(session)), texts(session))
    SUB.forget_subscription(); check("trust link shown only once", (await gate(501))[0] is None); check("ack counted", await db.count_acks(bot_ch["id"]) == 1)
    check("other user still sees it", (await gate(502))[0] == data)
    # aralash: tekshiriladigan kanal + ishonch havolasi
    await feed(cb(ADMIN, "ch:toggle:1")); check("toggle on", (await db.get_channel(1))["active"] == 1); session.left.add(503)
    data, bs = await gate(503); check("mixed gate shows both", data == f"check_sub:{bot_ch['id']}" and "https://t.me/rahim_deutsch" in bs, bs)
    session.clear(); await feed(cb(503, data)); al = session.of("AnswerCallbackQuery")[-1]; ed = session.of("EditMessageText")[-1]
    check("real channel is not taken on trust", "Rahim Deutsch" in al.text and "https://t.me/rahim_deutsch" in buttons(ed) and not any("prufling" in (b or "") for b in buttons(ed)), al)
    session.left.discard(503); session.clear(); await feed(cb(503, "check_sub:")); check("passes after really joining", any("Salom" in t for t in texts(session)))
    session.left.add(503); SUB.forget_subscription(); check("leaving a checked channel gates again", (await gate(503))[0] == "check_sub:")
    # bot adminlikdan chiqsa: bir martalik ishonch, qaytsa: tekshiruv
    session.admin_in.clear(); SUB._ADMIN_CACHE.clear(); SUB.forget_subscription(); data, _ = await gate(503); check("bot lost admin -> trust mode", data == "check_sub:1", data)
    await feed(cb(503, data)); session.admin_in.add("-1009"); SUB._ADMIN_CACHE.clear(); SUB.forget_subscription(); check("bot admin again -> checked", (await gate(503))[0] == "check_sub:")
    # Telegram vaqtincha ishlamasa foydalanuvchi to'silmaydi
    from aiogram.exceptions import TelegramNetworkError
    real = session.make_request
    async def flaky(b, m, timeout=None):
        if type(m).__name__ == "GetChatMember": raise TelegramNetworkError(method=m, message="timeout")
        return await real(b, m, timeout)
    session.make_request = flaky; SUB._ADMIN_CACHE.clear(); SUB.forget_subscription(); await db.ack_channels(504, [bot_ch["id"]]); session.left.add(504); check("network error does not lock users out", (await gate(504))[0] is None)
    session.make_request = real; SUB._ADMIN_CACHE.clear(); SUB.forget_subscription()
    # dublikat, forward, yopiq kanal, yaroqsiz havola
    await feed(cb(ADMIN, "ch:add")); session.clear(); await feed(text(ADMIN, "@rahim_deutsch")); check("duplicate refused", any("allaqachon" in t for t in texts(session)) and len(await db.list_channels()) == 2)
    session.chats["-10077"] = {"id": -10077, "title": "Yopiq", "invite_link": "https://t.me/+zzz"}
    fw = msg(ADMIN, ADMIN, text="post"); fw["message"]["forward_origin"] = {"type": "channel", "date": 1, "chat": {"id": -10077, "type": "channel", "title": "Yopiq"}, "message_id": 3}
    await feed(fw); pv = (await db.list_channels())[-1]; check("forwarded private channel added", pv["chat"] == "-10077" and pv["url"] == "https://t.me/+zzz", pv)
    session.bad_url = "https://yaroqsiz.x"; await feed(cb(ADMIN, "ch:add")); session.clear(); await feed(text(ADMIN, "https://yaroqsiz.x")); session.bad_url = None
    check("url refused by Telegram is not kept", len(await db.list_channels()) == 3 and any("qabul qilmadi" in t for t in texts(session)), texts(session)); await feed(text(ADMIN, "/cancel"))
    await feed(cb(ADMIN, f"ch:name:{pv['id']}")); await feed(text(ADMIN, "Yangi nom")); check("rename", (await db.get_channel(pv["id"]))["title"] == "Yangi nom")
    session.clear(); await feed(cb(ADMIN, "ch:preview")); check("preview", any("ko'radi" in t for t in texts(session)))
    await feed(cb(ADMIN, f"ch:del:{pv['id']}")); await feed(cb(ADMIN, f"ch:delok:{pv['id']}")); check("delete", await db.get_channel(pv["id"]) is None)
    session.clear(); await feed(cb(ADMIN, f"ch:open:{pv['id']}")); check("deleted channel button answers", session.of("AnswerCallbackQuery")[-1].show_alert)
    await db.ack_channels(USER, [bot_ch["id"]]); await feed(cb(USER, "ch:delok:1")); check("only admin can delete", await db.get_channel(1) is not None)
    check("admin is never gated", (await gate(ADMIN))[0] is None)

    # 19. o'z zaxirasidan tiklash
    import subprocess, json, config as C, restore as R, services as SV, sqlite3 as sq3
    async def dump(d):
        out = {}
        for t, cols in (("users", "user_id, level, banned, notify, joined_at"), ("items", "id, title, caption, tags, level, category_id, file_id, url, status, downloads, rating_sum, rating_count, transcript, glossary, search_blob"),
                        ("favorites", "user_id, item_id"), ("ratings", "user_id, item_id, stars"), ("requests", "user_id, text, status"), ("channels", "id, chat, url, title, active"), ("channel_acks", "user_id, channel_id"), ("categories", "id, slug, title")):
            out[t] = sorted(map(str, await d._all(f"SELECT {cols} FROM {t}")))
        return out
    await db.toggle_favorite(501, 2); await db.set_rating(501, 2, 4); await db.set_setting("autopublish", "1"); await db.add_category("🎭", "Teatr 2")
    src = await dump(db); bak = path + ".new_backup.db"; await db.backup_to(bak)
    check("kind: own backup / old / junk", R.database_kind(bak) == "backup" and R.database_kind(old) == "old")
    # bo'sh joyga: hammasi aynan qaytadi
    db2 = Database(path + ".fresh.db"); await db2.connect(); await db2.upsert_user(USER, "U", "u"); await db2.add_channel("@env_kanal", "https://t.me/env_kanal", "Env")
    res = await R.restore_backup(db2, bak); got = await dump(db2); got["users"] = [u.replace(str((await db2.get_user(USER))["joined_at"]), str((await db.get_user(USER))["joined_at"])) for u in got["users"]]
    diff = {t: (set(src[t]) ^ set(got[t])) for t in src if src[t] != got[t]}; check("restore into empty db is identical", not diff, diff)
    check("restored items are searchable", [r["id"] for r in await db2.search("hunderttausend")] == [r["id"] for r in await db.search("hunderttausend")] and await db2.search("menschen"))
    check("restored setting", await db2.get_setting("autopublish") == "1")
    # takror: hech narsa o'zgarmaydi, keyingi tahrir va yangi kanal joyida
    await db2.update_item(2, title="Tahrirlangan"); await db2.add_channel(None, "https://t.me/keyin_bot", "Keyin"); before = await dump(db2); await R.restore_backup(db2, bak)
    after = await dump(db2); check("repeat restore changes nothing", after == before, {t: set(after[t]) ^ set(before[t]) for t in after if after[t] != before[t]}); await db2.close()
    # avval eski baza ko'chirilgan, yangi fayl qo'shilgan bazaga: ikkilanmaydi, yangisi qoladi, zaxira tahriri ustun emas
    db3 = Database(path + ".mixed.db"); await db3.connect(); from importer import import_old_database as imp; await imp(db3, old)
    nid = await db3.create_item(kind="video", file_id="brandnew", title="Yangi film", status="approved"); await R.restore_backup(db3, bak)
    fids = [r["file_id"] for r in (await db3.list_items(status=None, limit=999))[0] if r["file_id"]]
    check("merge: no duplicates, new item kept", len(fids) == len(set(fids)) and "brandnew" in fids and (await db3.get_item(nid))["title"] == "Yangi film", fids)
    fav_title = await db3._one("SELECT i.title FROM favorites f JOIN items i ON i.id=f.item_id WHERE f.user_id=901"); check("merge: favorites follow remapped ids", fav_title["title"] == "1-Dars: ALIFBO", fav_title); await db3.close()
    # xato bo'lsa hech narsa o'zgarmaydi
    bad = path + ".bad.db"; import shutil; shutil.copy(bak, bad); q = sq3.connect(bad); q.execute("UPDATE items SET title='yarim'"); q.execute("DROP TABLE favorites"); q.execute("CREATE TABLE favorites(item_id INTEGER, user_id INTEGER)"); q.execute("INSERT INTO favorites VALUES(2, NULL)"); q.commit(); q.close()
    db4 = Database(path + ".atomic.db"); await db4.connect(); b4 = await dump(db4); real_idx = R._Restorer.reindex
    def crash(self, i): raise RuntimeError("yarmida uzildi")
    R._Restorer.reindex = crash
    try: await R.restore_backup(db4, bak); crashed = False
    except RuntimeError: crashed = True
    R._Restorer.reindex = real_idx; check("failed restore rolls back fully", crashed and await dump(db4) == b4); await db4.close()
    # botga yuborish orqali
    session.file_bytes = open(bak, "rb").read(); session.clear(); await feed(media(ADMIN, "document", "bk1", None, name="nemis_bot_2026-12-27.db"))
    check("bot accepts its own backup file", any("Zaxiradan tiklandi" in t for t in texts(session)), texts(session)); check("same db unchanged by own backup", (await db.list_items(status=None))[1] == len(src["items"]))
    session.clear(); await feed(cb(ADMIN, "adm:db")); d = session.of("SendDocument")[0]; check("backup has date and counts", d.document.filename.startswith("nemis_bot_20") and "foydalanuvchi" in d.caption, d.caption)
    # Volume
    def cfg(**e):
        code = "import config,json;c=config.load_config();print(json.dumps([c.db_path,c.volume_missing]))"
        return json.loads(subprocess.run([sys.executable, "-c", code], cwd=os.path.dirname(C.__file__), env={"PATH": os.environ["PATH"], "BOT_TOKEN": "1:x", **e}, capture_output=True, text=True).stdout)
    RW = {"RAILWAY_PROJECT_ID": "p"}
    check("volume: found by itself", cfg(**RW, RAILWAY_VOLUME_MOUNT_PATH="/data") == ["/data/bot.db", False]); check("volume: DB_PATH inside kept", cfg(**RW, RAILWAY_VOLUME_MOUNT_PATH="/data", DB_PATH="/data/kutubxona.db") == ["/data/kutubxona.db", False])
    check("volume: DB_PATH outside moved in", cfg(**RW, RAILWAY_VOLUME_MOUNT_PATH="/vol", DB_PATH="/data/bot.db") == ["/vol/bot.db", False]); check("volume: missing detected", cfg(**RW, DB_PATH="/data/bot.db") == ["/data/bot.db", True]); check("volume: local run is fine", cfg(DB_PATH="x.db") == ["x.db", False])
    folder = tempfile.mkdtemp(); shutil.copy(bak, folder + "/bot.db"); db5 = Database(folder + "/kutubxona.db"); await db5.connect(); c5 = Config(**{**config.__dict__, "db_path": db5.path, "volume_missing": True})
    session.clear(); await SV.storage_notice(bot, db5, c5); t = "".join(texts(session)); check("startup: warns about volume, empty db and other db file", "Volume ulanmagan" in t and "birorta ham fayl" in t and f"DB_PATH={folder}/bot.db" in t, t)
    session.clear(); await scheduler.send_backup(bot, db5, c5); check("empty db is not sent as backup", not session.of("SendDocument")); await db5.close()
    session.clear(); await SV.storage_notice(bot, db, config); check("startup: silent when healthy", not session.calls)

    print("\nFAILS:", fails)
    await db.close()

asyncio.run(main())
