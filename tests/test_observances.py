import asyncio
import datetime as dt

from plugins.newsroom.observances import kind_of, parse_wikitext
from tests.test_plugins_lists import news

WIKI = """'''6 листопада''' — 310-й день року.
== Свята і пам'ятні дні ==
=== Міжнародні ===
* [[Міжнародний день запобігання експлуатації довкілля під час війни]]<ref>ООН</ref>
=== Національні ===
* {{Прапорець|Україна}} [[Україна]]: [[День працівників соціальної сфери]].
* {{Прапорець|Швеція}} [[Швеція]]: День Густава Адольфа.
== Події ==
* 1913 — щось сталося
"""


def test_parse_wiki_and_kinds():
    got = parse_wikitext(WIKI)
    titles = [t for t, _ in got]
    assert "Міжнародний день запобігання експлуатації довкілля під час війни" in titles
    assert any("соціальної сфери" in t for t in titles) and not any("Густава" in t for t in titles)
    assert kind_of("Тиждень інформування про грип") == "week" and kind_of("Місячник прибирання") == "month"


def test_calendar_logic_scan_and_screens(tmp_path):
    p, sent = news(tmp_path)
    p.today = lambda: dt.date(2026, 11, 6)
    p.obs_add("День супу", "day", "11-06", "11-06", 1, "ваш запис", "https://uk.wikipedia.org/wiki/6_листопада")
    p.obs_add("Тиждень інформування про грип", "week", "11-03", "11-09", 1, "ваш запис", "https://example.org/flu")
    p.obs_add("Новорічний місячник", "month", "12-15", "01-15", 1, "ваш запис")      # через межу року
    titles = [r["title"] for r in p.obs_on(dt.date(2026, 11, 6))]
    assert "День супу" in titles and "Тиждень інформування про грип" in titles and "Movember — місяць чоловічого здоров'я" in titles
    assert "Новорічний місячник" in [r["title"] for r in p.obs_on(dt.date(2027, 1, 3))]
    assert any("рік пасовищ" in r["title"] for r in p.obs_on(dt.date(2026, 6, 1)))
    assert not any("рік пасовищ" in r["title"] for r in p.obs_on(dt.date(2027, 6, 1)))
    n = p.scan_post("Сьогодні — Всесвітній день сну! Висипайтеся.", "@kanal")
    assert n == 1 and "Всесвітній день сну" in [r["title"] for r in p.obs_on(dt.date(2026, 11, 6))]
    assert p.scan_post("Гарного дня всім, хороший день сьогодні", "@kanal") == 0
    for args in (["obh"], ["obt", "week"], ["obt", "month"], ["obt", "year"], ["obc", "202611"], ["obd", "20261106"]):
        toast, scr = asyncio.run(p.route(None, None, 1, args))
        assert scr[0] and all(len(d.encode()) <= 64 for r in scr[1] for _t, d in r if not d.startswith("url:"))
    t, rows = p.obs_home()
    assert "День супу" in t and "Триває" in t
    asyncio.run(p.route(None, None, 1, ["obz", str(p.obs_on(dt.date(2026, 11, 6))[0]["id"])]))
    assert p.collected(1)
    toast, scr = asyncio.run(p.obs_text(1, "oba", None, "Місячник прибирання | 01.04–30.04 | щороку"))
    assert any(r["title"] == "Місячник прибирання" for r in p.obs_on(dt.date(2027, 4, 20)))


WIKI2 = """== Свята і пам'ятні дні ==
* [[Всесвітній день довкілля]]
== Іменини ==
Анатолій, Григорій, [[Едмунд]]
== Події ==
=== XX століття ===
* [[1945]] — почався [[Нюрнберзький процес]]
* 1990 — щось інше
== Народились ==
* 1858 — [[Сельма Лагерлеф]], шведська письменниця
== Померли ==
* 1910 — [[Лев Толстой]]
"""


def test_daybook_sections_importance_astro():
    from plugins.newsroom import daybook as DB
    s = DB.parse_sections(WIKI2)
    assert s["history"][0].startswith("1945 — почався Нюрнберзький процес")
    assert s["born"] and s["died"] and "Едмунд" in s["names"][0]
    assert DB.auto_imp("День Незалежності України") == 2 and DB.auto_imp("Всесвітній день боротьби з діабетом") == 1
    assert DB.auto_imp("День супу") == 0
    why, since = DB.why_since({"title": "День батька (третя неділя червня), з 2019 року", "start": "06-15", "finish": "06-15", "yearly": 1})
    assert "неділя" in why and since == "2019"
    assert DB.astro_lines(dt.date(2026, 11, 20)) and "Скорпіон" in DB.sun_sign(dt.date(2026, 11, 20))


def test_lists_edit_shadow_personal(tmp_path):
    p, sent = news(tmp_path)
    p.today = lambda: dt.date(2026, 11, 20)
    p.obs_add("Всесвітній день довкілля", "day", "11-20", "11-20", 1, "Вікіпедія", "https://uk.wikipedia.org/wiki/20_листопада")
    p.db_add("11-20", "history", "1945 — почався процес", "https://x")
    t, rows = p.obs_home(1, "l")
    assert "Історія" not in t and "‼️" in t and "Підготував" in t  # історія — лише в «📝 Списки дня»
    it = p.db_items("11-20", "history", 1)[0]
    asyncio.run(p.route(None, None, 1, ["obx", f"d{it['id']}"]))
    assert not p.db_items("11-20", "history", 1)
    p.db_add("11-20", "history", "1945 — почався процес", "https://x")  # оновлення з інтернету не повертає затінене
    assert not p.db_items("11-20", "history", 1)
    asyncio.run(p.route(None, None, 1, ["obr", f"d{it['id']}", "20261120"]))
    assert p.db_items("11-20", "history", 1)
    asyncio.run(p.obs_text(1, "obn", ["names", "20261120", True], "Мирослава"))
    assert p.db_items("11-20", "names", 1) and not p.db_items("11-20", "names", 2)  # особисте бачить лише автор
    oid = p.obs_on(dt.date(2026, 11, 20), 1)[0]["id"]
    asyncio.run(p.route(None, None, 1, ["obf", str(oid)]))
    assert p.obs_on(dt.date(2026, 11, 20), 1)[0]["fav"]
    up = p.upcoming(1, 3)
    assert isinstance(up, list)


def test_content_plan_merged_into_day(tmp_path):
    import io
    import openpyxl
    from plugins.newsroom import contentplan as CP
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Листопад 2026"
    ws.append([2026]); ws.append(["листопад"]); ws.append(["пн", "вт", "ср", "чт", "пт", "сб", "нд"])
    ws.append([2, 3, 4, 5, 6, 7, 8])
    ws.append([None, None, None, None, "День супу - Лариса\nДень павича - Валентин"])
    ws.append(["Сайт", None, None, None, "Як варити борщ"])
    b = io.BytesIO(); wb.save(b)
    plan = CP.parse(b.getvalue())
    assert any(i["title"] == "День павича" and i["author"] == "Валентин" and not i["where"] for i in plan["2026-11-06"])
    p, _sent = news(tmp_path)
    p.today = lambda: dt.date(2026, 11, 6)
    p.cplan_bg = lambda: None
    p.obs_add("День супу", "day", "11-06", "11-06", 1, "ваш запис", "https://uk.wikipedia.org/wiki/6_листопада")
    for items in plan.values():
        for it in items:
            it["src"] = "https://docs.google.com/x"
    p.store.set("cplan_data", plan)
    assert p.cplan_sync(plan) == 1  # «День павича» — новий день у календарі; «День супу» вже є; стаття без назви дня — не день
    assert any(r["title"] == "День павича" and r["source"] == "Контент-план" for r in p.obs_on(dt.date(2026, 11, 6)))
    t, _rows = p.obs_home()
    assert "ЛАРИСА" in t and "📌 Сьогодні, " in t and "відзначається" in t and "Ще в контент-плані" not in t
    assert "🗓 Контент-план" not in t
    assert "шукаю джерела" not in t and "триває" not in t.split("відзначається")[1].split("\n")[0]


def test_garden_tips_clean_and_adapt(tmp_path):
    p, _sent = news(tmp_path)
    assert p.clean_snip("Роби так. Ще так. #### Пов'язані теми: [...] 17 листопада – перекопайте") == "Роби так. Ще так."

    async def fake(prompt, label=None):
        return "1. Перекопайте грядки — поки ґрунт не замерз.\n2. —", None
    p.host.ask_ai = fake
    got = asyncio.run(p.adapt_tips([{"text": "a", "url": "https://greenpost.ua/x"}, {"text": "b", "url": "https://b.ua"}], "листопад"))
    assert got == [{"text": "поки ґрунт не замерз.", "url": "https://greenpost.ua/x", "head": "Перекопайте грядки"}]
    assert "11 прикмет" in p.more_line("lore", 11, dt.date(2026, 11, 21))


def test_church_feasts_today(tmp_path):
    p, _sent = news(tmp_path)
    p.today = lambda: dt.date(2026, 11, 21)
    p.cplan_bg = lambda: None
    p.holidays_bg = lambda: None
    t, _rows = p.obs_home()
    assert "Введення в храм Пресвятої Богородиці" in t and "‼️" in t
    p.store.set("church_v", 0)
    p.ensure_church()
    assert sum("Введення" in r["title"] for r in p.obs_on(dt.date(2026, 11, 21))) == 1


def test_cplan_diff_and_tip_dedup(tmp_path):
    p, _sent = news(tmp_path)
    far = (dt.date.today() + dt.timedelta(days=3)).isoformat()
    old = {far: [{"title": "День супу", "author": "Лариса", "where": ""}]}
    new = {far: [{"title": "День супу", "author": "Валентин", "where": ""}, {"title": "День чаю", "author": "", "where": "SMM"}]}
    ch = p.cplan_diff(old, new)
    assert ("+", far, "День чаю") in ch and ("−", far, "День супу · ✍️ Лариса") in ch

    async def fake(prompt, label=None):
        return ("1. Перекопування ґрунту з добривами — підготувати ґрунт до наступного року.\n"
                "2. Перекопування та добрива — продовжувати перекопувати ґрунт і вносити добрива.\n"
                "3. Обрізка смородини — прибрати старі гілки."), None
    p.host.ask_ai = fake
    got = asyncio.run(p.adapt_tips([{"text": "a", "url": "https://a.ua"}, {"text": "b", "url": "https://b.ua"}, {"text": "c", "url": "https://c.ua"}], "листопад"))
    assert [g["url"] for g in got] == ["https://a.ua", "https://c.ua"]


def test_cplan_month_any_language_and_year_by_weekday():
    import io
    import openpyxl
    from plugins.newsroom import contentplan as CP
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = " DECEMBER"
    ws.append(["DECEMBER"]); ws.append(["пн", "вт", "ср", "чт", "пт", "сб", "нд"])
    ws.append([None, 1, 2, 3, 4, 5, 6]); ws.append([None, "День X - Лариса"])
    b = io.BytesIO(); wb.save(b)
    assert "2026-12-01" in CP.parse(b.getvalue())
    assert CP._month_of("Listopad") == 11 and CP._month_of("Marzec") == 3 and CP._month_of("décembre") == 12


def test_jump_blinks_target_button(tmp_path):
    p, _sent = news(tmp_path)
    calls = []

    class B:
        username = "ai_orion_7bot"

        async def send_message(self, chat, text, **kw):
            calls.append(("send", text, kw["reply_markup"]))
            return type("M", (), {"message_id": 5})()

        async def edit_message_reply_markup(self, chat, mid, reply_markup=None):
            calls.append(("edit", reply_markup))
    p.host.bot = lambda: B()
    import plugins.newsroom.observances as O
    real = O.asyncio.sleep

    async def fast(_s):
        await real(0)
    O.asyncio.sleep = fast
    try:
        asyncio.run(p.jump(1, "lore", "20261121"))
    finally:
        O.asyncio.sleep = real
    labels = [b.text for row in calls[0][2].inline_keyboard for b in row]
    assert "👉 📜 Прикмети 👈" in labels and len(calls) == 7
    lore_btn = [b for row in calls[0][2].inline_keyboard for b in row if "Прикмети" in b.text][0]
    assert lore_btn.callback_data.endswith("obl:lore.20261121")
    assert 'start=obb_cplan_20261121' in p.cplan_ref(dt.date(2026, 11, 21))


def test_tidy_astro_lines():
    from plugins.newsroom.dayextra import tidy
    assert tidy("] 14 листопада Меркурій рушає вперед, петлі— у «тіні».", "2026-11-14") == "Меркурій рушає вперед, петлі — у «тіні»."


def test_seed_topics_have_sources(tmp_path):
    p, _sent = news(tmp_path)
    rs = [r for r in p.obs_on(dt.date(2026, 11, 21)) if "(ООН)" in r["title"] or "Movember" in r["title"]]
    assert rs and all(r["url"].startswith("https://") for r in rs)
    assert all("<a href" in p.obs_line(r) for r in rs)


def test_list_lines_emoji_quote_and_no_cjk(tmp_path):
    from plugins.newsroom import daybook as DB
    from footnotes import Notes
    p, _sent = news(tmp_path)
    line = p.db_line({"id": 1, "cat": "died", "text": "1282 — Нітірен (яп. 日蓮), японський буддистський монах", "url": "https://uk.wikipedia.org/wiki/x", "owner": 0}, Notes())
    assert "日" not in line and line.startswith("⛪")
    assert not DB.IMPORTANT_RE.search("у Вільнюсі вийшов перший номер газети")


def test_cplan_edit_flow_writes_only_after_confirm(tmp_path, monkeypatch):
    from plugins.newsroom import gsheets as G
    p, _sent = news(tmp_path)
    p.host.is_admin = lambda c: True
    p.ensure_cplan = lambda force=False: asyncio.sleep(0)
    p.store.set("cplan_data", {"2026-11-21": [{"title": "День ТБ", "author": "Валентин", "where": "", "cell": ["Листопад 2026", 5, 6],
                                               "orig": "День ТБ - Валентин"}]})
    p.store.set("cplan_cells", {"id": "SHEET", "cells": {"2026-11-21": {"topics": ["Листопад 2026", 5, 6]}}})
    sheet = {("Листопад 2026", 5, 6): "День ТБ - Валентин\nДень привітань - Лариса"}
    monkeypatch.setattr(G, "creds", lambda: {"client_email": "bot@x.iam.gserviceaccount.com"})

    async def get(sid, *c):
        return sheet[c]

    async def put(sid, *a):
        sheet[a[:3]] = a[3]
    monkeypatch.setattr(G, "get_cell", get)
    monkeypatch.setattr(G, "set_cell", put)
    asyncio.run(p.obs_route(1, "obce", "20261121.0", None))
    _t, (text, _rows) = asyncio.run(p.obs_text(1, "obce", {"op": "edit", "ymd": "20261121", "k": 0}, "День телебачення - Лариса"))
    assert "Було" in text and sheet[("Листопад 2026", 5, 6)].startswith("День ТБ")  # ще не записано
    asyncio.run(p.obs_route(1, "obcw", None, None))
    assert sheet[("Листопад 2026", 5, 6)] == "День телебачення - Лариса\nДень привітань - Лариса"


def test_astro_no_duplicate_dates():
    from plugins.newsroom.dayextra import tidy, dedupe
    assert tidy("Повня настане у вівторок, 24 листопада, о 16:53.", "2026-11-24") == "Повня настане у вівторок о 16:53."
    assert tidy("📅 24 листопада — Повня та Супермісяць.", "2026-11-24") == "Повня та Супермісяць."
    assert "з 6 по 30 листопада" in tidy("Потік активний з 6 по 30 листопада.", "2026-11-30")
    assert len(dedupe([{"date": "2026-11-24", "text": "Повня настане"}, {"date": "2026-11-24", "text": "Повня та Супермісяць"}])) == 1


def test_traditions_explained_and_astrology_fallback(tmp_path):
    p, _sent = news(tmp_path)
    p.today = lambda: dt.date(2026, 11, 21)
    p.cplan_bg = p.holidays_bg = p.extras_bg = lambda *a: None
    p.store.set("dayx:2026-11-21", {"done": 1, "trad_v": 2, "trad_folk": 7, "trad_day": "2026-11-21", "trad_name": "Введення в храм Пресвятої Богородиці",
                                    "trad": [{"head": "Не сваряться", "text": "щоб рік минув у мирі.", "url": "https://a.ua/t", "host": "a.ua"}]})
    t, _r = p.obs_home()
    # без рядка «Свято: …» у традиціях (свято — лише в «Сьогодні відзначається»)
    assert "Свято: <b>Введення в храм" not in t and "<b>Не сваряться</b> — щоб рік минув у мирі." in t and "🕊" in t
    assert "Сонце в знаку" in t  # астрологія є навіть без найближчих подій


def test_day_items_cleanup_helpers():
    from plugins.newsroom import daybook as DB, dayextra as DX
    d = dt.date(2026, 11, 30)
    raw = [{"text": "Отже, 13 листопада закінчується ретроградний рух Меркурія. • Гороскоп на 30 листопада. • Гороскоп на 30 листопада 2024 року."}]
    parts = [i["text"] for i in DX.clean_items(raw, d)]
    assert parts == ["Отже, 13 листопада закінчується ретроградний рух Меркурія", "Гороскоп на 30 листопада"]  # один гороскоп; 2024-рік відкинуто
    assert DB.canon("Святий Вечір") == DB.canon("Святвечір") == DB.canon("Святвечір (24 грудня)")
    assert "[" not in DB.clean_text("зорепад Гемініди [.") and "]" not in DB.clean_text("] - дивилися, який сьогодні день")
    assert "[" not in DX.tidy("зорепад [. Далі")


def test_no_ai_toggle_is_routed_and_keeps_only_plan_marks(tmp_path):
    p, _sent = news(tmp_path)
    p.today = lambda: dt.date(2026, 11, 6)
    p.store.set("cplan_data", {"2026-11-06": [{"title": "Пост про воду", "author": "Лариса", "where": "Сайт"}]})
    p.obs_add("День супу", "day", "11-06", "11-06", 1, "ваш запис", "https://uk.wikipedia.org/wiki/6_листопада")
    toast, (text, rows) = asyncio.run(p.route(None, None, 1, ["obcp", "20261106"]))
    assert "День супу" in text and "Пост про воду" in text
    toast, (text, rows) = asyncio.run(p.route(None, None, 1, ["obcnoai"]))  # кнопка «без ШІ» має бути прив'язана до дії
    assert p.store.get("cplan_noai") is True
    assert "День супу" not in text and "Пост про воду" in text
    assert "Виконавці за днями" not in text  # виконавці — лише літерами на кнопках, без окремого списку
    assert any(t.startswith("пт ") and t.endswith("Л") for r in rows for t, _d in r)  # 6-го — літера Лариси на кнопці
    toast, (text, rows) = asyncio.run(p.route(None, None, 1, ["obcnoai"]))  # і вимикається назад
    assert p.store.get("cplan_noai") is False and "День супу" in text


def test_plan_second_half_with_date_cells_and_button_marks(tmp_path):
    """Тижні, де дати набрані як дата Excel або «16.12», теж читаються — і кнопки другої половини місяця мають позначки."""
    import io
    import openpyxl
    from plugins.newsroom import contentplan as CP
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Грудень 2026"
    ws.append([2026]); ws.append(["грудень"]); ws.append(["пн", "вт", "ср", "чт", "пт", "сб", "нд"])
    ws.append([None, 1, 2, 3, 4, 5, 6]); ws.append([None, "День ґрунтів - Лариса"])
    ws.append([dt.datetime(2026, 12, d) for d in range(14, 21)]); ws.append([None, None, "День чаю - Валентин"])
    ws.append(["21.12", "22.12", "23 грудня", "24", "25", "26", "27"]); ws.append([None, None, None, None, "Різдво - Лариса"])
    b = io.BytesIO(); wb.save(b)
    plan = CP.parse(b.getvalue())
    assert plan["2026-12-16"][0]["title"] == "День чаю" and plan["2026-12-25"][0]["title"] == "Різдво"
    p, _sent = news(tmp_path)
    p.today = lambda: dt.date(2026, 12, 2)
    p.store.set("cplan_data", {k: v for k, v in plan.items() if k < "2026-12-20"})
    p.obs_add("Різдво", "day", "12-25", "12-25", 1, "Контент-план", "https://docs.google.com/x")  # є лише в календарі тем
    _t, rows = p.cplan_screen(1, "202612")
    labels = [t for r in rows for t, _d in r]
    assert any(l.startswith("ср 16") and "₍₁₎" in l for l in labels)
    assert any(l.startswith("пт 25") and "₍₁₎" in l for l in labels)


def test_topics_of_day_keep_every_section_when_days_are_long(tmp_path):
    """Багато днів із посиланнями не мають витісняти астрономію, астрологію, традиції й прикмети."""
    from plugins.newsroom import daybook as DB
    p, _sent = news(tmp_path)
    p.today = lambda: dt.date(2026, 12, 5)
    p.cplan_bg = p.holidays_bg = p.extras_bg = p.verify_bg = lambda *a: None
    for k in range(45):
        p.obs_add(f"Всесвітній день номер {k} довгої назви для перевірки місця", "day", "12-05", "12-05", 1, "ваш запис",
                  f"https://example.org/day/{k}")
    u = "https://example.org/x"
    p.store.set("dayx:2026-12-05", {"done": True, "trad_v": 2, "trad_folk": 7, "astrol_fc": [{"text": "Прогноз", "url": u, "host": "example.org"}],
                                    "trad": [{"text": "Варять узвар на свято", "url": u, "host": "example.org"}],
                                    "trad_day": "2026-12-05",
                                    "astro": [{"text": "Метеорний потік Геміниди", "date": "2026-12-14", "url": u, "host": "example.org"}],
                                    "astrol": [{"text": "Меркурій у Стрільці", "date": "2026-12-10", "url": u, "host": "example.org"}]})
    t, _rows = p.obs_home()
    for cat in ("astro", "astrol", "trad"):
        assert DB.CATS[cat][0] in t, cat


def test_slogans_button_opens_screen(tmp_path):
    p, _sent = news(tmp_path)
    toast, (text, rows) = asyncio.run(p.route(None, None, 1, ["slg"]))
    assert "Гасла" in text or "гасл" in text.lower()
    assert any("slg" in d for r in rows for _t, d in r)


def test_same_holiday_names_and_trad_and_horoscope_dupes(tmp_path):
    p, _sent = news(tmp_path)
    p.today = lambda: dt.date(2026, 12, 24)
    p.obs_add("Святвечір", "day", "12-24", "12-24", 1, "ваш запис", "https://example.org/a")
    p.obs_add("Святий Вечір", "day", "12-24", "12-24", 1, "ваш запис", "https://example.org/b")
    titles = [r["title"] for r in p.obs_on(dt.date(2026, 12, 24)) if r["kind"] == "day"]
    assert len([t for t in titles if "вечір" in t.lower() or "святвечір" in t.lower()]) == 1
    u = "https://example.org/x"
    p.store.set("dayx:2026-12-24", {"done": True, "trad_v": 2, "trad_folk": 7, "trad_day": "2026-12-24",
                                    "trad": [{"text": "Всесвітній день тварин", "url": u, "host": "e"}, {"text": "Готують кутю з маком", "url": u, "host": "e"}],
                                    "astrol_fc": [{"text": "Гороскоп на 24 грудня для всіх знаків", "url": u, "host": "a"},
                                                  {"text": "Гороскоп на 24 грудня для всіх знаків зодіаку від астролога", "url": u + "2", "host": "b"}]})
    p.cplan_bg = p.holidays_bg = p.extras_bg = p.verify_bg = lambda *a: None
    t, _r = p.obs_home()
    assert "Готують кутю" in t and "Всесвітній день тварин" not in t
    assert t.count("Гороскоп на 24 грудня") == 1


def test_found_topics_marked_when_plan_empty(tmp_path):
    p, _sent = news(tmp_path)
    p.today = lambda: dt.date(2026, 12, 2)
    p.store.set("cplan_data", {})
    p.obs_add("Міжнародний день чаю", "day", "12-15", "12-15", 1, "Вікіпедія", "https://uk.wikipedia.org/wiki/x")
    p.obs_add("День енергетика", "day", "12-22", "12-22", 1, "Вікіпедія", "https://uk.wikipedia.org/wiki/y")
    _t, rows = p.cplan_screen(1, "202612")
    labels = [t for r in rows for t, _d in r]
    assert any(l.startswith("вт 15") and "⁽¹⁾" in l for l in labels)
    assert any(l.startswith("вт 22") and "⁽¹⁾" in l for l in labels)
    p.store.set("cplan_noai", True)  # «без ШІ» — лише план
    _t, rows = p.cplan_screen(1, "202612")
    assert not any("⁽" in t for r in rows for t, _d in r)
    p.store.set("cplan_data", {"2026-12-05": [{"title": "А", "author": "", "where": ""}, {"title": "Б", "author": "", "where": ""}]})
    p.host.is_admin = lambda c: True
    for ymd in ("202612", "20261205"):  # ні порожніх клітинок, ні порожніх рядів — і в місяці, і в обраному дні з олівцями
        _t, rows = p.cplan_screen(1, ymd)
        assert all(r for r in rows) and not any(d == "m:noop" or not t.strip() for r in rows for t, d in r), rows


def test_calendar_grid_three_or_two_never_one():
    from plugins.newsroom.observances import grid_rows
    btns = [(f"сб ▹{d + 10}₍₂₎⁽⁶⁾ꜝˢ ВЛТ" if d < 7 else f"ср {d}⁽³⁾", f"x:obcp:202612{d:02d}") for d in range(1, 31)]
    rows = grid_rows(btns)
    assert all(len(r) in (2, 3) for r in rows), [len(r) for r in rows]
    assert len(rows[-1]) == 3 and len(rows[0]) == 2
    days = [d for r in rows for _, d in r if d != "m:noop"]
    assert days == [d for _, d in btns]


def test_calendar_last_row_filled_not_empty():
    from plugins.newsroom.observances import fill_last, grid_rows
    rows = grid_rows([(f"ср {d}", f"x:obcp:202612{d:02d}") for d in range(1, 32)])
    rest = fill_last(rows, [("📄 Файл", "url:x"), ("ℹ️ Стан", "x:obcps")])
    assert rows[-1][0][0] == "ср 31" and [t for t, _ in rows[-1][1:]] == ["📄 Файл", "ℹ️ Стан"] and rest == []
    assert not any(d == "m:noop" for r in rows for _, d in r)


def test_replan_button_lists_topics_by_name(tmp_path):
    import asyncio
    p, _sent = news(tmp_path)
    p.today = lambda: dt.date(2026, 12, 2)
    p.host.is_admin = lambda c: True
    p.store.set("cplan_data", {"2026-12-05": [{"title": "День волонтера", "author": "Валентин", "where": ""},
                                              {"title": "Ліси Полісся", "author": "", "where": "Сайт"}]})
    _t, rows = p.cplan_screen(1, "20261205")
    flat = [(t, d) for r in rows for t, d in r]
    assert not any(t.startswith("✏️") for t, _ in flat)
    rp = [d for t, d in flat if t == "🔁 Перепланувати"]
    assert any([t for t, _ in r] == ["🔁 Перепланувати", "➕ Свій день"] for r in rows)
    assert rp and rp[0].endswith("obcr:20261205")
    _toast, (t, rows) = asyncio.run(p.route(None, None, 1, ["obcr", "20261205"]))
    names = [b[0] for r in rows for b in r]
    assert any("День волонтера" in n for n in names) and any("🌐 Ліси Полісся" in n for n in names), names
    assert any(b[1].endswith("obce:20261205.1") for r in rows for b in r)


def test_past_days_unmarked_empty_days_question(tmp_path):
    import asyncio
    p, _sent = news(tmp_path)
    p.today = lambda: dt.date(2026, 12, 10)
    p.store.set("cplan_data", {"2026-12-03": [{"title": "Минула тема", "author": "Валентин", "where": "Сайт"}],
                               "2026-12-12": [{"title": "Майбутня", "author": "Валентин", "where": ""}]})
    _t, rows = p.cplan_screen(1, "202612")
    lab = {d[-8:]: t for r in rows for t, d in r if d[-8:].isdigit()}
    assert lab["20261203"] == "чт 3"  # минуле — без позначок
    assert "₍" in lab["20261212"] and "❓" not in lab["20261212"]
    assert lab["20261213"].endswith("❓")  # нічого немає
    _toast, (t, _r) = asyncio.run(p.route(None, None, 1, ["obcp", "20261203"]))
    assert "Минула тема" in t  # а торкнулись — видно, що було


def test_day_view_shows_found_topics_not_empty(tmp_path):
    p, _sent = news(tmp_path)
    p.today = lambda: dt.date(2026, 12, 2)
    p.store.set("cplan_data", {})
    p.obs_add("Міжнародний день чаю", "day", "12-15", "12-15", 1, "Вікіпедія", "https://uk.wikipedia.org/wiki/x")
    t, _rows = p.cplan_screen(1, "20261215")
    assert "порожньо" not in t and "Міжнародний день чаю" in t and "· 1</b>" in t, t
    assert "знайшов бот 1" in t  # і в заголовку місяця


def test_fake_site_smm_days_purged(tmp_path):
    p, _sent = news(tmp_path)
    p.obs_add("день сайту", "day", "2026-12-07", "2026-12-07", 0, "Контент-план", "")
    p.obs_add("день СММ", "day", "2026-12-07", "2026-12-07", 0, "Контент-план", "")
    p.obs_add("Всесвітній день ґрунтів", "day", "12-05", "12-05", 1, "Вікіпедія", "")
    assert "день сайту" in {r["title"] for r in p.obs_on(dt.date(2026, 12, 7))}
    p.store.set("cplan_data", {"2026-12-07": [{"title": "день СММ", "author": "", "where": "Соцмережі", "mark": True},
                                              {"title": "Пост про ліс", "author": "Олександр", "where": "Соцмережі"}]})
    p.purge_fake_days()
    titles = {r["title"] for r in p.obs_on(dt.date(2026, 12, 7))} | {r["title"] for r in p.obs_on(dt.date(2026, 12, 5))}
    assert "день сайту" not in titles and "день СММ" not in titles and "Всесвітній день ґрунтів" in titles
    assert [i["title"] for i in p.store.get("cplan_data")["2026-12-07"]] == ["Пост про ліс"]


def test_same_topic_dedup():
    from plugins.newsroom.observances import ObservancesUI as O
    assert O.same_topic("Всесвітній день української хустки", "День української хустки")
    assert O.same_topic("Всесвітній день ґрунтів", "Міжнародний день ґрунтів")
    assert not O.same_topic("Міжнародний день волонтера", "Міжнародний день цивільної авіації")
    assert not O.same_topic("День матері", "День матері-героїні")


def test_digest_weather_keeps_three_days(tmp_path):
    """Погода в зведенні — завжди всі 3 дні, навіть коли місця й посилань мало."""
    from plugins.newsroom.observances import ObservancesUI as Observances
    w = "<b>🌤 Погода по Україні · 3 дні</b>\n<blockquote expandable><b>Сьогодні</b>\nа\nб\n\n<b>Завтра</b>\nв\nг\n\n<b>Післязавтра</b>\nґ\nд</blockquote>"
    big = "<b>Дні</b>\n<blockquote expandable>" + "\n".join(f'<a href="https://x/{i}">день {i}</a> ' + "т" * 60 for i in range(80)) + "</blockquote>"
    parts = [(big, big, 0), (w, w, 1, w)] + [(f"<b>Р{i}</b>\n<blockquote>" + "\n".join(f'<a href="https://y/{j}">р</a>' for j in range(20)) + "</blockquote>",) * 2 + (3,)
                                                for i in range(6)]
    out = Observances.fit(Observances.__new__(Observances), "", parts, "")
    assert "Післязавтра" in out and "Завтра" in out


def test_days_not_repeated_in_other_words():
    from plugins.newsroom.observances import ObservancesUI as O
    o = O.__new__(O)
    rows = [{"kind": "day", "title": t, "id": i} for i, t in enumerate(
        ["День Збройних Сил України", "День Святого Миколая та День Збройних Сил України", "День святого Миколая", "День воїнів",
         "День українських воїнів", "Всесвітній день ґрунтів"])]
    got = [r["title"] for r in o.dedupe_days([r for r in rows if True]) if True]
    # «День воїнів» → _tkey зводить до ЗСУ лише в obs_on; тут перевіряємо комбіновані й same_topic
    assert "День Святого Миколая та День Збройних Сил України" not in got
    assert got.count("День святого Миколая") == 1 and "Всесвітній день ґрунтів" in got
    assert O._tkey("День воїнів") == O._tkey("День Збройних Сил України") == O._tkey("День українських воїнів")


def test_combined_day_split_into_two_holidays():
    from plugins.newsroom.observances import ObservancesUI as O
    o = O.__new__(O)
    got = [r["title"] for r in o.dedupe_days([{"kind": "day", "title": "День святого Миколая та День Збройних Сил України", "id": 1}])]
    assert got == ["День святого Миколая", "День Збройних Сил України"]


def test_folk_customs_only():
    from plugins.newsroom.observances import ObservancesUI as O
    assert O.FOLK_RE.search("День святого Миколая") and not O.FOLK_RE.search("День Збройних Сил України")
    assert O.MODERN_RE.search("Серед військових усталився звичай") and not O.MODERN_RE.search("Діти кладуть під подушку подарунки")


def test_trad_adapt_drops_unconfirmed():
    import asyncio
    from plugins.newsroom.observances import ObservancesUI as O
    o = O.__new__(O)

    class H:
        async def ask_ai(self, prompt, label=None):
            assert "ДАВНІЙ НАРОДНИЙ" in prompt
            return "1. Дітям кладуть подарунки під подушку — бо Миколай опікується дітьми\n2. —", "m"
    o.host = H()
    items = [{"text": "Вночі дітям кладуть подарунки під подушку", "url": "u1"},
             {"text": "Для українців за кордоном хвилина мовчання", "url": "u2"},
             {"text": "Щось без відповіді", "url": "u3"}]
    got = asyncio.run(o.adapt_tips(items, "грудень", kind="trad", topic="День святого Миколая", limit=8))
    assert len(got) == 1 and got[0]["url"] == "u1"


def test_wiki_custom_sections():
    from plugins.newsroom import dayextra as X
    text = ("Вступ про святого.\n\n== Історія ==\nСвятий жив у Мирах.\n\n== Традиції ==\n"
            "Уночі на Миколая дітям кладуть подарунки під подушку, а неслухняним — різочку, щоб знали, що святий усе бачить. "
            "Цього дня не можна сваритися й позичати.\n\n== Посилання ==\nСайт.")
    got = X.wiki_custom_sentences(text)
    assert got and "подушку" in got[0] and not any("Мирах" in g for g in got)


def test_trad_searching_not_empty_while_busy():
    """🪔 Поки звичаї шукаються у фоні — «Шукаю…», а не «Джерела нічого не дали» (06.12: показали «нічого» за секунду до знахідки)."""
    import time
    from plugins.newsroom.observances import ObservancesUI as O
    o = O.__new__(O)
    base = {"done": 1, "trad": [], "trad_h": 1, "trad_t": time.time(), "trad_folk": 7, "trad_v": 2}
    assert not o.trad_searching(base)  # справді шукали й нічого — чесно «нічого не дали»
    assert o.trad_searching({**base, "trad_busy": time.time()})  # шукаємо саме зараз
    assert o.trad_searching({**base, "trad_h": 0})  # ще не шукали за назвою свята
    assert o.trad_searching({**base, "trad_t": time.time() - 4 * 3600}) and O.trad_stale({**base, "trad_t": time.time() - 4 * 3600})
    assert not O.MODERN_RE.search("Цього дня обряд колядування") and O.MODERN_RE.search("у школах проводять")


def test_trad_not_narrowed_to_region():
    """06.12: «діти на Правобережжі» — звичай загальноукраїнський, регіон не звужуємо."""
    from plugins.newsroom.observances import ObservancesUI as O
    t = "Цього дня українські діти на Правобережжі знаходять подарунки під подушкою."
    assert O.REGION_CUT.sub("", t) == "Цього дня українські діти знаходять подарунки під подушкою."


def test_cplan_explain_kinds_and_day_buttons(tmp_path):
    p, _sent = news(tmp_path)
    d1 = (dt.date.today() + dt.timedelta(days=2)).isoformat()
    d2 = (dt.date.today() + dt.timedelta(days=4)).isoformat()
    old = {d1: [{"title": "День супу", "author": "Лариса"}, {"title": "Огляд лісів України", "author": ""},
                {"title": "Стаття про бджіл", "author": ""}, {"title": "Прибрати", "author": ""}, {"title": "Сміття", "author": ""}]}
    new = {d1: [{"title": "День супу", "author": "Валентин"}, {"title": "Огляд лісів Карпат", "author": ""},
                {"title": "Стаття про бджіл (з фото)", "author": ""}, {"title": "Новий пост", "author": ""}],
           d2: [{"title": "Сміття", "author": ""}]}
    ex = p.cplan_explain(old, new)
    kinds = {(i, x) for i, _w, _d, x in ex}
    assert ("👤", "День супу") in kinds and ("📝", "Стаття про бджіл (з фото)") in kinds
    assert ("✏️", "Огляд лісів Карпат") in kinds and ("↔️", "Сміття") in kinds
    assert ("➕", "Новий пост") in kinds and ("➖", "Прибрати") in kinds
    text, rows = p.cplan_change_msg(ex)
    assert "виконавець: Лариса → Валентин" in text and "перенесено з" in text
    assert any(d.endswith("obdy:" + d2.replace("-", "")) for r in rows for _b, d in r)
