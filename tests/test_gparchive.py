import asyncio

from plugins.newsroom import gparchive as G
from tests.test_plugins_newsroom import NEWS, make_host
from plugins.newsroom import Plugin as News


def run(c):
    return asyncio.run(c)


def test_archive_file_and_days():
    rows = G.load_archive()
    assert len(rows) > 15000 and rows[0][1] < rows[-1][1]
    assert all(len(r) == 4 for r in rows[:50])
    days = G.load_days()
    assert len(days) > 200 and {d["flag"] for d in days} <= {"exact", "approx", "floating"}
    assert "неточна" in G.day_source({"flag": "approx"}) and "з допису" in G.day_source({"flag": "exact"})
    assert G.same_day("Всесвітній день тварин", "Всесвітній день тварин")
    assert not G.same_day("Всесвітній день тварин", "Всесвітній день океанів")


def test_import_search_days_and_channel(tmp_path, monkeypatch):
    sample = [[100, 1700000000, "🦬 Зубри в Карпатах", "🦬 Зубри в Карпатах\n\nУ Карпатах побачили стадо зубрів. #екологія"],
              [101, 1700100000, "", "⚡️ Відключення світла в Києві\n\nЕнергетики попередили про графіки. #енергетика"]]
    monkeypatch.setattr(G, "load_archive", lambda: sample)
    monkeypatch.setattr(G, "load_days", lambda: [
        {"title": "Всесвітній день зубра", "md": "10-07", "flag": "approx", "rule": "", "seen": ["2023-10-07"], "posts": [100]}])
    host, bot, _ = make_host(tmp_path, lambda p, n: '{"headline":"x","body":"y","skip":false}')
    p = News(host)
    assert p.gp_import() == 2 and p.gp_import() == 0
    allr, top = p.gp_search("зубри Карпати")
    assert top and top[0]["url"] == "https://t.me/greenpostua/100"
    text, rows = p.gp_screen(1, "зубри")
    assert "1</b> дописів" in text and "2023" in text
    a, s = p.gp_days_import()
    assert a == 1 and p.gp_days_import() == (0, 0)

    class Chat:
        username, id, type, title = "greenpostua", -100, "channel", "GreenPost"

    class Post:
        chat, message_id, text, caption, date = Chat, 200, "🌳 Новий допис про ліси Полісся та їх охорону", None, None

    assert run(p.gp_channel_post(Post)) is True
    assert p.store.get("gp_last_id") == 200
    assert p.gp_search("ліси Полісся")[1][0]["url"].endswith("/200")


def test_prompt_button(tmp_path):
    host, bot, _ = make_host(tmp_path, lambda p, n: "{}")
    sent = []

    async def send_document(chat, doc, caption=""):
        sent.append(caption)
    bot.send_document = send_document
    p = News(host)
    text, rows = p.hub_H2(1)
    assert any(d == p.cb("gpp") for r in rows for _t, d in r)
    toast, (body, rows2) = run(p.gp_route(1, "gpp", None, None))
    assert body.startswith("<pre>") and "GREENPOST" in body and len(body) <= 4096 and sent


def test_viral(tmp_path):
    import time as _t
    host, bot, _ = make_host(tmp_path, lambda p, n: "{}")
    p = News(host)
    now = _t.time()
    for i in range(20):
        p.desk.add_ours(G.GP_SRC, f"https://t.me/greenpostua/{i}", "t", "текст допису", at=now - (3 + i) * 86400, metrics={"views": 1000, "likes": 10})
    p.desk.add_ours(G.GP_SRC, "https://t.me/greenpostua/999", "🔥", "новий допис", at=now - 3 * 3600, metrics={"views": 3500, "likes": 9})
    c = p.viral_candidates(now)
    assert len(c) == 1 and c[0][1][0][0] == "views"


def test_channel_post_moves_draft_to_published(tmp_path):
    """📤 Опубліковане в каналі зникає з «Нових»; допис без чернетки — додається в «Опубліковані»."""
    import time as _t
    host, bot, _ = make_host(tmp_path, lambda p, n: "{}")
    p = News(host)
    did = p.store.add_draft(None, {"headline": "У Карпатах побачили стадо зубрів біля села",
                                   "body": "Стадо зубрів вийшло до людей у Карпатах. Екологи радіють."})
    assert p.gp_add(500, "🦬 У Карпатах побачили стадо зубрів біля села\n\nСтадо вийшло до людей. #екологія", at=_t.time())
    assert p.store.draft(did)["status"] == "published"
    assert p.gp_add(501, "⚡️ Відключення світла в Києві\n\nЕнергетики попередили про графіки на вихідні.", at=_t.time())
    pub = p.store.drafts(("published",), limit=10)
    assert len(pub) == 2 and any("Відключення" in d["headline"] for d in pub)
    assert not p.store.drafts(("draft",), limit=10)
    # старий допис з архіву (імпорт) чернеток не створює
    assert p.gp_add(502, "Старий допис про ліси Полісся і їхню охорону", at=_t.time() - 30 * 86400)
    assert len(p.store.drafts(("published",), limit=10)) == 2


def test_tag_delivery_hours(tmp_path):
    """🕘 Тег о вибраних годинах: запускається раз у кожну з цих годин (за Києвом), а не за інтервалом."""
    import datetime as _dt
    from zoneinfo import ZoneInfo
    host, bot, _ = make_host(tmp_path, lambda p, n: "{}")
    p = News(host)
    kyiv = ZoneInfo("Europe/Kyiv")
    at = lambda h, m=5: _dt.datetime(2026, 12, 5, h, m, tzinfo=kyiv).timestamp()  # noqa: E731
    t = {"id": 7, "interval": 3600, "last_run": at(8)}
    assert p.tag_due(t, at(10))  # без годин — за інтервалом
    p.set_tag_hours(7, [9, 18])
    assert not p.tag_due(t, at(10)) and p.tag_due(t, at(9, 1))
    t["last_run"] = at(9, 2)
    assert not p.tag_due(t, at(9, 40)) and p.tag_due(t, at(18, 0))
    p.set_tag_hours(7, [])
    assert p.tag_hours(7) == []
