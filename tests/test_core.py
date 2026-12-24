import asyncio, os, sys, tempfile
sys.path.insert(0, ""+os.path.dirname(os.path.dirname(os.path.abspath(__file__)))+"")
from database import Database
from parsing import parse_caption, clean_subtitle_text

async def main():
    path = os.path.join(tempfile.mkdtemp(), "t.db")
    db = Database(path); await db.connect()
    cats = {c["slug"]: c["id"] for c in await db.list_categories()}
    a = await db.create_item(category_id=cats["kino"], kind="video", file_id="f1", file_unique_id="u1",
        title="Good Bye Lenin", caption="Berliner Familie, Straßenbahn und die DDR. Film für B1", tags="film ddr", level="B1", status="approved")
    b = await db.create_item(category_id=cats["darslik"], kind="document", file_id="f2", file_unique_id="u2",
        title="Menschen A1.1 Kursbuch", caption="Kühlschrank, Staubsauger, Wäscheständer – Haushalt Wortschatz", tags="menschen kursbuch", level="A1", status="approved")
    c = await db.create_item(category_id=cats["musiqa"], kind="audio", file_id="f3", file_unique_id="u3",
        title="Über den Wolken", caption="Reinhard Mey", level="B1", status="approved", glossary="Wolken - bulutlar\nFreiheit - ozodlik")
    d = await db.create_item(category_id=cats["podcast"], kind="audio", file_id="f4", file_unique_id="u4",
        title="Slow German", caption="O'zbekcha izoh: sekin nemischa", status="draft", transcript="Heute sprechen wir über Müll")
    e = await db.create_item(category_id=cats["kino"], kind="video", file_id="f5", file_unique_id="u5",
        title="Lola rennt", caption="Run Lola run", status="approved", transcript="Ich brauche hunderttausend Mark")

    async def ids(q): return sorted(r["id"] for r in await db.search(q))
    checks = {
        "title exact": (await ids("Good Bye Lenin"), [a]),
        "caption word": (await ids("Staubsauger"), [b]),
        "umlaut typed plain (kuhlschrank)": (await ids("kuhlschrank"), [b]),
        "umlaut typed with ü": (await ids("Kühlschrank"), [b]),
        "uber/über": (await ids("uber"), [c]),
        "ueber": (await ids("ueber den wolken"), [c]),
        "strasse substring (bahn)": (await ids("bahn"), [a]),
        "straßenbahn": (await ids("strassenbahn"), [a]),
        "prefix": (await ids("kuhl"), [b]),
        "glossary word": (await ids("ozodlik"), [c]),
        "transcript word": (await ids("hunderttausend"), [e]),
        "draft hidden": (await ids("sekin"), []),
        "OR fallback": (await ids("lenin menschen"), sorted([a, b])),
        "uzbek apostrophe": (await ids("o'zbekcha"), []),  # item d is draft
        "empty": (await ids("   "), []),
        "fts syntax chars (xato bermasligi kerak)": (await ids('"*( AND'), [2]),
    }
    bad = 0
    for name, (got, want) in checks.items():
        ok = got == want
        bad += (not ok)
        print(("OK  " if ok else "FAIL"), name, got, want)
    print("suggest:", await db.suggest("Kuhlschrnak"), "|", await db.suggest("lenn"), "|", await db.suggest("zzzz"))
    # publish d -> found by uzbek apostrophe + transcript
    await db.update_item(d, status="approved")
    print("after publish:", await ids("o‘zbekcha"), await ids("Müll"), await ids("mull"))
    # delete
    await db.delete_item(a); print("after delete:", await ids("lenin"))
    # rating / fav / history
    await db.set_rating(1, b, 5); await db.set_rating(2, b, 4); await db.set_rating(2, b, 3)
    it = await db.get_item(b); print("rating", it["rating_sum"], it["rating_count"], it["cat_title"])
    print("fav", await db.toggle_favorite(1, b), await db.is_favorite(1, b), await db.toggle_favorite(1, b))
    await db.register_download(1, b); print("dl", (await db.get_item(b))["downloads"], (await db.list_history(1, 5, 0))[1])
    await db.log_search(1, "xyz", 0); await db.upsert_user(1, "A", "a"); print((await db.stats())["misses"])
    await db.backup_to(path + ".bak"); print("backup", os.path.getsize(path + ".bak") > 0)
    # parsing
    print(parse_caption("Good Bye Lenin\n#kino #B1 #ddr #komediya\nBerlin haqida film", {"kind":"video"}))
    print(parse_caption("", {"kind":"audio","audio_title":"Auf Wiedersehen","audio_performer":"Sido"}))
    print(clean_subtitle_text("1\n00:00:01,000 --> 00:00:03,000\nHallo <i>Welt</i>\n\n2\n00:00:04,000 --> 00:00:05,000\nTschüss", "x.srt"))
    await db.close()
    print("FAILS:", bad)
asyncio.run(main())
