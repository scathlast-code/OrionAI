import asyncio
from types import SimpleNamespace as N



def test_editorial_collects_silently_and_assigns(tmp_path):
    from plugins import Host as H
    from plugins.editorial import Plugin
    sent = []

    async def notify(uid, text, rows=None):
        sent.append(text)
    h = H(data_dir=str(tmp_path), admins=lambda: [1], is_admin=lambda u: True)
    h.notify = notify
    p = Plugin(h)
    chat = N(id=-1001234567, type="supergroup", title="Редакція", username="")
    user = N(full_name="Лариса", is_bot=False)

    def msg(mid, text, fwd=None):
        return N(message=N(chat=chat, from_user=user, sender_chat=None, text=text, caption=None, message_id=mid, forward_origin=fwd), channel_post=None)
    asyncio.run(p.on_channel_post(msg(1, "привіт"), None))
    assert sent and "редакційний" in sent[0]
    asyncio.run(p.route(None, None, 1, ["chon", str(chat.id)]))
    asyncio.run(p.on_channel_post(msg(2, "Треба написати про ліси до п'ятниці, я візьму"), None))
    asyncio.run(p.on_channel_post(msg(3, "Новина", fwd=object()), None))
    asyncio.run(p.on_channel_post(msg(4, "Домовились: публікуємо зранку"), None))
    c = p.counts()
    assert c["task"] == 1 and c["news"] == 1 and c["decision"] == 1
    t, _r = p.list_screen(1, "task")
    assert "t.me/c/1234567/2" in t and "👤 <code>ЛАРИСА</code>" in t
    # одну тему на сайт двоє не беруть
    from contextlib import closing
    with closing(p.db()) as con, con:
        con.execute("INSERT INTO items(chat,msg,kind,text,who,day,where_,key) VALUES(0,0,'task','Ліси','Валентин','2026-11-25','Сайт','a')")
        con.execute("INSERT INTO items(chat,msg,kind,text,who,day,where_,key) VALUES(0,0,'task','Ліси','','2026-11-25','Сайт','b')")
        iid = con.execute("SELECT id FROM items WHERE key='b'").fetchone()[0]
    assert "уже бере Валентин" in p.set_who(iid, "Лариса")


def test_people_link_to_telegram(tmp_path):
    from plugins import Host as H
    from plugins.editorial import Plugin
    from contextlib import closing
    import time
    p = Plugin(H(data_dir=str(tmp_path), admins=lambda: [1], is_admin=lambda u: True))
    with closing(p.db()) as con, con:
        con.execute("INSERT INTO people(name,src,added) VALUES('Валентин','manual',?)", (time.time(),))
        con.execute("INSERT INTO items(chat,msg,kind,text,who,key) VALUES(0,0,'task','Ліси','Валентин','k')")
    k = str(p.people().index("Валентин"))
    asyncio.run(p.route(None, None, 77, ["pme", k]))
    assert p.my_names(77) == ["Валентин"] and p.my_open(77) == (1, 1)
    t, _r = p.people_screen(77)
    assert "<code>ВАЛЕНТИН</code>" in t and "⭐" not in t


def test_posts_only_on_command(tmp_path):
    from plugins import Host as H
    from plugins.editorial import Plugin
    from contextlib import closing
    sent = []

    class Bot:
        async def send_message(self, chat, text, **kw):
            sent.append((chat, text))
    h = H(data_dir=str(tmp_path), admins=lambda: [1], is_admin=lambda u: True)
    h.bot = lambda: Bot()
    p = Plugin(h)
    p._pd = {}
    with closing(p.db()) as con, con:
        con.execute("INSERT INTO chats(id,title,username,on_,seen) VALUES(-100,'Редакція','',1,0)")
    asyncio.run(p.on_text(None, None, 1, "potext", None, "Планерка о 10:00"))
    asyncio.run(p.route(None, None, 1, ["pochat", "-100"]))
    asyncio.run(p.route(None, None, 1, ["powhen", "now"]))
    assert not sent  # ще не підтверджено
    asyncio.run(p.route(None, None, 1, ["pook"]))
    assert sent == [(-100, "Планерка о 10:00")]


def test_parse_pptx():
    import io
    import zipfile
    from plugins.editorial import Plugin
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("ppt/slides/slide2.xml", "<p:sld><a:p><a:r><a:t>Підсумки</a:t></a:r></a:p></p:sld>")
        z.writestr("ppt/slides/slide1.xml", "<p:sld><a:p><a:r><a:t>Звіт </a:t></a:r><a:r><a:t>за листопад</a:t></a:r></a:p><a:p><a:r><a:t>12 публікацій</a:t></a:r></a:p></p:sld>")
    assert Plugin.parse_pptx(b.getvalue()) == [["Звіт за листопад", "12 публікацій"], ["Підсумки"]]


def test_talk_merges_decisions_and_posts_live_in_chats(tmp_path):
    from plugins import Host as H
    from plugins.editorial import Plugin
    h = H(data_dir=str(tmp_path), admins=lambda: [1], is_admin=lambda u: True)
    p = Plugin(h)
    t, rows = p.home(1)
    labels = [b[0] for r in rows for b in r]
    assert not any("Рішення" == l.split(" ·")[0][2:] for l in labels)
    assert any(l.startswith("💬 Обговорення й рішення") for l in labels)
    assert not any("Що й коли" in l for l in labels)
    assert sum("Контент-план" in l for l in labels) == 1
    t, rows = p.chats_screen(1)
    assert "що й коли" in t  # тепер — у налаштуваннях кожного чату окремо
    t, rows = p.list_screen(1, "decision")
    assert "Обговорення й рішення" in t


def test_news_screen_has_topics(tmp_path):
    from tests.test_plugins_lists import news
    from plugins.editorial import Plugin
    np_, _ = news(tmp_path)
    np_.host.extra["plugin"] = lambda pid: np_ if pid == "news" else None
    p = Plugin(np_.host)
    t, rows = p.list_screen(1, "news")
    labels = " ".join(b[0] for r in rows for b in r)
    for w in ("Гарячі", "Екологія", "Агро", "Здоров", "Енергетика", "Нові чернетки", "Джерела", "Звіт"):
        assert w in labels, w


def test_personal_settings_are_per_user(tmp_path):
    import asyncio as aio
    from plugins import Host as H
    from plugins.editorial import Plugin
    sent = []

    async def notify(uid, text, rows=None):
        sent.append((uid, text))
    h = H(data_dir=str(tmp_path), admins=lambda: [1], is_admin=lambda u: True)
    h.notify = notify
    p = Plugin(h)
    aio.run(p.route(None, None, 1, ["mef", "only_mine"]))
    assert p.up(1)["only_mine"] and not p.up(2)["only_mine"]
    aio.run(p.route(None, None, 2, ["men", "tasks"]))
    with p.db() as con:
        con.execute("INSERT INTO accounts(name, uid) VALUES('Лариса', 2)")
        con.execute("INSERT INTO items(chat,msg,kind,text,who,at,key) VALUES(0,0,'task','Про ліси','',0,'k1')")
    iid = 1
    aio.run(p.route(None, None, 1, ["set", str(iid), "-"]))
    p.set_who(iid, "Лариса")
    aio.run(p.notify_assigned(iid, "Лариса", by=1))
    assert any(u == 2 and "призначено" in t for u, t in sent)
    aio.run(p.notify_new("task", "Нове завдання", "", "Чат"))
    assert any(u == 2 and "Нове завдання" in t for u, t in sent) and not any(u == 1 and "Нове завдання" in t for u, t in sent)
    t, _ = p.me_screen(2)
    assert "ЛАРИСА" in t and "лише нові завдання" in t


def test_owner_never_removed(tmp_path):
    from plugins.editorial import Plugin
    from plugins import Host as H
    p = Plugin(H(data_dir=str(tmp_path), admins=lambda: [1], is_admin=lambda u: True))
    p.set_person("ОЛЕКСАНДР", "manual")
    p.set_person("Саша", "removed")
    p.set_person("Василіск", "archived")
    assert "ОЛЕКСАНДР" in [x.upper() for x in p.people()]
    assert p.people_off("removed") == [] and p.people_off("archived") == []


def test_smm_report_parse_and_render():
    from plugins.editorial import smmreport as S
    lines = "Звіт по SMM|Тип|Мета|FACEBOOK|Охоплення|Впізнаваність|274 994|261 289|➖ 13 705 (5%)|Підписники|Всього|107 710|107 638|➖ 71 (0,07%)|➕ 74|➖ 75".split("|")
    r = S.parse(lines)
    fb = r["nets"][0]
    assert fb["name"] == "FACEBOOK" and fb["rows"][0]["start"] == 274994 and fb["rows"][1]["sub"] == 74 and fb["rows"][1]["unsub"] == 75
    t = S.render(r, "Листопад 2026")
    assert "Аналітика" in t and "Facebook" in t and "▼" in t
    q = S.aggregate([r, r])
    assert q["nets"][0]["rows"][1]["sub"] == 148


def test_smm_report_duplicate_net_keeps_latest():
    from plugins.editorial import smmreport as S
    r = S.parse("Звіт|TELEGRAM|457|440|➖ 17|➕ 1|➖ 18|FACEBOOK|Охоплення|Впізнаваність|10|20|➕ 10|TELEGRAM|457|449|➖ 8 (1,8%)|➕ 2|➖ 10".split("|"))
    names = [n["name"] for n in r["nets"]]
    assert names.count("TELEGRAM") == 1 and r["nets"][0]["rows"][0]["end"] == 449 and r["nets"][0]["rows"][0]["type"] == "Підписники"
    assert r["older"][0]["rows"][0]["end"] == 440
    t = S.render_pretty(r, "Листопад 2026", {})
    assert "Головне" in t and t.count("Telegram") >= 1


def test_pptx_set_paragraphs_roundtrip():
    import io
    import zipfile
    from plugins.editorial import Plugin
    from plugins.editorial import gdrive as D
    from plugins.editorial import smmreport as S
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("ppt/slides/slide1.xml", "<p:sld>" + "".join(f"<a:p><a:r><a:rPr b=\"1\"/><a:t>{t}</a:t></a:r></a:p>" for t in
                   ["Звіт", "FACEBOOK", "Охоплення", "Впізнаваність", "274 994", "261 289", "➖ 13 705 (5%)"]) + "<a:p></a:p></p:sld>")
    lines = [x for sl in Plugin.parse_pptx(b.getvalue()) for x in sl]
    row = S.parse(lines)["nets"][0]["rows"][0]
    new = D.set_paragraphs(b.getvalue(), S.changes_for(row, "end", 250000))
    lines2 = [x for sl in Plugin.parse_pptx(new) for x in sl]
    assert lines2[5] == "250 000" and lines2[6] == "➖ 24 994 (9%)" and lines2[4] == "274 994"
    assert '<a:rPr b="1"/>' in zipfile.ZipFile(io.BytesIO(new)).read("ppt/slides/slide1.xml").decode()


def test_top_posts_table_into_report(tmp_path):
    import json
    import time
    from plugins import Host as H
    from plugins.editorial import Plugin
    p = Plugin(H(data_dir=str(tmp_path), admins=lambda: [1], is_admin=lambda u: True))
    p.report_file().write_text(json.dumps({"slides": [["Звіт по SMM за листопад 2026", "FACEBOOK", "Охоплення", "Впізнаваність", "274 000", "261 300", "➖ 12 700 (5%)"]], "t": time.time()}))
    txt = "Соцмережа\tМісце\tДопис\tПосилання\tОхоплення\nFacebook\t2\tДругий\thttps://fb.com/2\t100\nFacebook\t1\tПерший\thttps://fb.com/1\t500"
    toast, (text, rows) = p.top_save(1, __import__("plugins.editorial.smmreport", fromlist=["x"])._rows_from_text(txt), "2026-11")
    assert "2" in toast and "Найпопулярніші" in text and text.index("Перший") < text.index("Другий")
    t2, _ = p.report_screen(1)
    assert "Перший" in t2  # не губиться після повторного читання звіту


def test_meta_business_blocks_kept():
    from plugins.editorial import smmreport as S
    r = S.parse("Звіт|FACEBOOK|Охоплення|В|10|20|➕|TELEGRAM|457|440|➖ 17|FACEBOOK|Охоплення|В|100|200|➕|TELEGRAM|457|449|➖ 8".split("|"))
    names = [n["name"] for n in r["nets"]]
    assert names == ["FACEBOOK", "TELEGRAM", "FACEBOOK · META BUSINESS"] and r["nets"][1]["rows"][0]["end"] == 449
    assert "Meta Facebook" in S.render_pretty(r, "Листопад 2026", {})


def test_report_month_for_end_and_start_of_month():
    import datetime as dt
    from plugins.editorial import smmreport as S
    assert S.period_key(None, dt.date(2026, 11, 30)) == "2026-11"  # кінець листопада — звіт за листопад
    assert S.period_key(None, dt.date(2026, 12, 2)) == "2026-11"   # початок грудня — теж листопад
    assert S.period_key(None, dt.date(2026, 12, 20)) == "2026-12"  # серединa-кінець грудня — грудень
    assert S.period_key((2026, 11), dt.date(2026, 12, 2)) == "2026-11"  # явний період у файлі важливіший


def test_slogans_parse_markdown_numbering():
    from plugins.newsroom.slogans import slogans_from_text as f
    assert f("**1.** Земля — наш дім\n**2)** Чисте повітря\n3 – Зелене майбутнє") == ["Земля — наш дім", "Чисте повітря", "Зелене майбутнє"]
    assert f("Без нумерації\nДругий рядок") == ["Без нумерації", "Другий рядок"]


def test_editorial_group_can_be_deleted_with_confirmation(tmp_path):
    from plugins import Host as H
    from plugins.editorial import Plugin
    from contextlib import closing
    h = H(data_dir=str(tmp_path), admins=lambda: [1], is_admin=lambda u: True)
    p = Plugin(h)
    with closing(p.db()) as con, con:
        con.execute("INSERT INTO chats(id,title,username,on_,seen) VALUES(-1001234567,'Редакція gp','',1,0)")
    toast, (text, rows) = asyncio.run(p.route(None, None, 1, ["chdel"]))
    assert any("chdelq" in d and "Редакція gp" in t for r in rows for t, d in r)
    toast, (text, rows) = asyncio.run(p.route(None, None, 1, ["chdelq", "-1001234567"]))
    assert "Видалити" in text and any("chdelo" in d for r in rows for _t, d in r)
    asyncio.run(p.route(None, None, 1, ["chdelo", "-1001234567"]))
    with closing(p.db()) as con:
        assert con.execute("SELECT COUNT(*) FROM chats WHERE id=-1001234567").fetchone()[0] == 0


def test_task_needs_assignment_signal():
    from types import SimpleNamespace as N
    from plugins.editorial import Plugin
    u1, u2 = N(id=1, is_bot=False), N(id=2, is_bot=False)
    post = lambda **k: N(**{"forward_origin": None, "forward_date": None, "reply_to_message": None, "from_user": u1, **k})
    assert Plugin.classify(post(), "Треба було б колись оновити сайт") == "talk"
    assert Plugin.classify(post(), "Прошу вибачення, запізнюсь") == "talk"
    assert Plugin.classify(post(), "Ларисо, напиши про ліси") == "task"
    assert Plugin.classify(post(), "@valentyn підготуй огляд") == "task"
    assert Plugin.classify(post(reply_to_message=N(from_user=u2)), "Зроби, будь ласка, картку") == "task"
    assert Plugin.classify(post(), "Треба написати про ліси до п'ятниці") == "task"
    assert Plugin.classify(post(), "Нове завдання: огляд тижня") == "task"


def test_person_does_shows_plan_and_tasks(tmp_path):
    import datetime as dt
    from plugins import Host as H
    from plugins.editorial import Plugin
    h = H(data_dir=str(tmp_path), admins=lambda: [1], is_admin=lambda u: True)
    day = dt.date.today().isoformat()
    news = N(store=N(get=lambda k: {day: [{"title": "День лісу", "author": "Валентин", "where": ""},
                                          {"title": "Чужа тема", "author": "Лариса", "where": ""}]} if k == "cplan_data" else None))
    h.extra["plugin"] = lambda pid: news if pid == "news" else None
    p = Plugin(h)
    p.set_person("Валентин", "manual")
    ppl = p.people()
    assert "Валентин" in ppl, ppl
    k = str(ppl.index("Валентин"))
    t, rows = p.person_screen(1, k)
    assert any(b[0] == "📋 Виконує" and b[1].endswith(":pdo:" + k) for r in rows for b in r)
    t, rows = p.does_screen(1, k)
    assert "День лісу" in t and "Чужа тема" not in t, t
    _toast, (t2, _r) = asyncio.run(p.route(None, None, 1, ["pdo", k]))
    assert "Виконує" in t2
    from contextlib import closing
    import time as _t
    past = (dt.date.today() - dt.timedelta(days=10)).isoformat()
    fut = (dt.date.today() + dt.timedelta(days=3)).isoformat()
    with closing(p.db()) as con, con:  # тема з плану минулого місяця з іменем — не «інше завдання»; призначення в боті на майбутнє — так
        con.execute("INSERT INTO items(chat,msg,kind,text,author,who,url,at,day,reason,where_,key) VALUES(0,0,'task','Старий день','контент-план','Валентин','',?,?,'','', 'k1')", (_t.time(), past))
        con.execute("INSERT INTO items(chat,msg,kind,text,author,who,url,at,day,reason,where_,key) VALUES(0,0,'task','Новий день','бот','Валентин','',?,?,'Новий день','Сайт','k2')", (_t.time(), fut))
    t3, _r = p.does_screen(1, k)
    assert "Старий день" not in t3 and "Новий день" in t3, t3


def test_expired_tasks_roll_or_archive(tmp_path):
    import datetime as dt
    import time as _t
    from contextlib import closing
    from plugins import Host as H
    from plugins.editorial import Plugin
    h = H(data_dir=str(tmp_path), admins=lambda: [1], is_admin=lambda u: True)
    nxt = {dt.date(2027, 11, 20): [{"title": "Всесвітній день дитини", "kind": "day"}],
           dt.date(2027, 4, 2): [{"title": "Великдень", "kind": "day"}]}  # перехідне свято — інша дата
    news = N(store=N(get=lambda k: {}), obs_on=lambda d, *a, **k: nxt.get(d, []), _tkey=lambda t: (t or "").lower())
    h.extra["plugin"] = lambda pid: news if pid == "news" else None
    p = Plugin(h)
    with closing(p.db()) as con, con:
        for key, text, day, where, chat in (("a", "Всесвітній день дитини", "2026-11-20", "", 0), ("b", "Великдень", "2026-04-05", "", 0),
                                             ("c", "Вигаданий день", "2026-11-21", "", 0), ("d", "Сайт: тема", "2026-11-21", "Сайт", 0),
                                             ("e", "Написати звіт", "2026-11-25", "", -100)):
            con.execute("INSERT INTO items(chat,msg,kind,text,author,who,url,at,day,reason,where_,key) VALUES(?,0,'task',?,'контент-план','Валентин','',?,?,'',?,?)",
                        (chat, text, _t.time(), day, where, key))
    moved, archived = p.expire_tasks(dt.date(2026, 12, 5))
    assert (moved, archived) == (2, 5)
    with closing(p.db()) as con:
        live = {(r["text"], r["day"], r["who"]) for r in con.execute("SELECT * FROM items WHERE hidden=0")}
    assert live == {("Всесвітній день дитини", "2027-11-20", ""), ("Великдень", "2027-04-02", "")}  # без виконавців


def test_chat_card_per_chat_posts_and_open_link(tmp_path):
    import asyncio as _a
    import json as _j
    import time as _t
    from contextlib import closing
    from plugins import Host as H
    from plugins.editorial import Plugin
    p = Plugin(H(data_dir=str(tmp_path), admins=lambda: [1], is_admin=lambda u: True))
    with closing(p.db()) as con, con:
        con.execute("INSERT INTO chats(id,title,username,on_,seen) VALUES(-1001234,'Редакція GP','',1,0)")
        con.execute("INSERT INTO chats(id,title,username,on_,seen) VALUES(-1005678,'SMM','smmgp',1,0)")
        con.execute("INSERT INTO posts(chats,text,mode,at,hm,on_,by,created) VALUES(?,?,?,?,?,1,1,?)",
                    (_j.dumps([-1001234]), "Нагадування про план", "daily", None, "09:00", _t.time()))
    t, rows = p.chats_screen(1)
    assert "Що й коли писати ·" not in " ".join(b[0] for r in rows for b in r)  # більше не одне налаштування на всі чати
    t, rows = p.chat_card(1, -1001234)
    flat = [b for r in rows for b in r]
    assert "Нагадування про план" in t and any(b[1] == "url:https://t.me/c/1234/1" for b in flat)
    t2, rows2 = p.chat_card(1, -1005678)
    assert "Нічого не заплановано" in t2 and any(b[1] == "url:https://t.me/smmgp" for r in rows2 for b in r)
    _toast, (t3, _r) = _a.run(p.route(None, None, 1, ["ponewc", "-1005678"]))
    assert p._pd[1]["chats"] == [-1005678]


def test_slogans_themes_and_back_does_not_regenerate():
    from plugins.newsroom.slogans import THEMES
    names = " ".join(THEMES)
    for t in ("закоханих", "Конституції", "Соборності", "Геловін", "Миколая"):
        assert t in names
    from plugins.newsroom import Plugin as P
    assert P.is_view(P.__new__(P), ["slg", "more"]) is False
    assert P.is_view(P.__new__(P), ["slg", "t", "1"]) is True
