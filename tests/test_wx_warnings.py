import time
from plugins.weather import warnings as W


def _alert(ident, lvl, typ, ev, desc, areas, onset, expires, refs=""):
    info = {"language": "uk-UA", "event": ev, "description": desc, "onset": onset, "expires": expires,
            "area": [{"areaDesc": a} for a in areas],
            "parameter": [{"valueName": "awareness_level", "value": lvl}, {"valueName": "awareness_type", "value": typ}]}
    return {"alert": {"identifier": ident, "msgType": "Alert", "references": refs, "info": [info]}}


def test_meteoalarm_window_and_icons():
    now = 1_765_000_000.0  # будь-який момент
    iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(t))  # noqa: E731
    data = {"warnings": [
        _alert("a1", "2; yellow; Moderate", "1; wind", "Сильний вітер", "Пориви 15-20 м/с", ["Київській області"], iso(now + 3600), iso(now + 7200)),
        _alert("a2", "3; orange; Severe", "2; snow-ice", "Ожеледь", "Ожеледь на дорогах", ["Львівській області"], iso(now), iso(now + 3600)),
        _alert("a3", "2; yellow; Moderate", "3; thunderstorm", "Гроза", "", ["Одеській"], iso(now + 30 * 3600), iso(now + 40 * 3600)),  # поза добою
        _alert("a4", "2; yellow; Moderate", "4; fog", "Туман", "", ["X"], iso(now - 7200), iso(now - 3600)),  # уже минуло
    ]}
    ws = W.parse_meteoalarm(data, now)
    assert [w["event"] for w in ws] == ["Ожеледь", "Сильний вітер", "Гроза"]  # усе чинне; у короткому рядку — лише доба
    line = W.short_line(ws, now)
    assert "⛈️" not in line
    assert line.startswith("1 🔶 🧊") and "1 ⚠️ 🌬️ 15–20 м/с" in line
    det = "\n".join(W.detail_lines(ws))
    assert "Київській області" in det and "УкрГМЦ" in det


def test_air_and_dsns():
    air = W.parse_air([{"hourly": {"european_aqi": [20, 85, 40]}}, {"hourly": {"european_aqi": [10]}}], ["Київ", "Львів"])
    assert air and air[0]["icons"] == ["💨"] and "Київ (85)" in air[0]["areas"]
    now = time.time()
    ds = W.parse_dsns([{"id": 5, "text": "Увага! Хуртовина в Карпатах (ІІ рівень небезпечності, помаранчевий)",
                        "date": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(now - 3600))}], now)
    assert ds and ds[0]["level"] == 2 and "❄️" in ds[0]["icons"]


def test_official_split_and_rss():
    from plugins.weather import official as OF
    now = time.time()
    posts = [{"src": "Міненерго", "key": "minenergo", "text": "Завтра графіки відключень у 5 областях", "at": now, "url": "u1"},
             {"src": "МОЗ", "key": "moz", "text": "Міністр зустрівся з партнерами", "at": now, "url": "u2"},
             {"src": "ДСНС", "key": "dsns", "text": "Сильний вітер (І рівень небезпечності, жовтий)", "at": now, "url": "u3"},
             {"src": "Мінекономіки", "key": "mineco", "text": "Завтра графіки відключень у 5 областях", "at": now, "url": "u4"}]
    warn, off = OF.split(posts)
    assert [p["src"] for p in warn] == ["Міненерго"]  # без повтору; погодні ДСНС — лише в погоді
    assert {p["src"] for p in off} == {"МОЗ"}
    w2, o2 = OF.split([{"src": "ДСНС", "key": "dsns", "text": "У Каневі ліквідували пожежу", "at": now, "url": "x"},
                       {"src": "Міненерго", "key": "minenergo", "text": "Бронювання працівників енергетики: нові правила" + " текст" * 60
                        + " графіки відключень", "at": now, "url": "y"}])
    assert [p["src"] for p in w2] == ["ДСНС"] and [p["src"] for p in o2] == ["Міненерго"]
    rss = ("<rss><channel><item><title>Новий аукціон надр</title><link>https://geo.gov.ua/x</link>"
           f"<pubDate>{time.strftime('%a, %d %b %Y %H:%M:%S +0000', time.gmtime(now - 600))}</pubDate></item></channel></rss>")
    assert OF.parse_rss(rss, now)[0]["url"] == "https://geo.gov.ua/x"
    assert "Міненерго" in OF.lines(warn)[0]


def test_kmu_parse():
    from plugins.weather import official as OF
    import datetime as dt
    now = dt.datetime(2026, 12, 5, 16, 0, tzinfo=dt.timezone(dt.timedelta(hours=2))).timestamp()
    page = ('<div><a href="/news/minenergo-hrafiky">Міненерго: завтра графіки відключень у п\'яти областях</a>'
            '<div>Міністерство енергетики України, опубліковано 05 грудня 2026 року о 14:10</div></div>'
            '<div><a href="/news/old">Стара новина про щось давно минуле й нецікаве</a><span>01 грудня 2026 року о 10:00</span></div>')
    got = OF.parse_kmu(page, now)
    assert len(got) == 1 and got[0]["org"] == "Міністерство енергетики України" and got[0]["url"].endswith("/news/minenergo-hrafiky")


def test_kmu_home_format():
    from plugins.weather import official as OF
    import datetime as dt
    now = dt.datetime(2026, 12, 5, 17, 0, tzinfo=dt.timezone(dt.timedelta(hours=2))).timestamp()
    page = ('<a href="https://www.kmu.gov.ua/news/zakhyst-i-vidnovlennia">Захист і відновлення критичної інфраструктури під час війни</a>'
            '<span>16:28, 05 грудня 2026</span>'
            '<a href="/news/viiskovi-otrymuvatymut">Військові отримуватимуть не менше 40 тисяч гривень з 2027 року</a><span>21:50 04 грудня</span>'
            '<a href="/news/old-one">Давня новина, яка вже не потрапляє в останню добу</a><span>09:00 02 грудня</span>')
    got = OF.parse_kmu(page, now)
    assert [g["url"].rsplit("/", 1)[1] for g in got] == ["zakhyst-i-vidnovlennia", "viiskovi-otrymuvatymut"]


def test_day_lines_only_that_day():
    import datetime as dt
    kyiv = dt.timezone(dt.timedelta(hours=2))
    ts = lambda d, h: dt.datetime(2026, 12, d, h, tzinfo=kyiv).timestamp()  # noqa: E731
    ws = [{"src": "УкрГМЦ", "level": 1, "type": "1", "event": "Попередження про сильний вітер", "areas": ["Одеса"], "onset": ts(6, 8),
           "expires": ts(6, 20), "desc": "", "icons": ["🌬️"], "wind": "15–20 м/с"}]
    assert W.day_lines(ws, dt.date(2026, 12, 5)) == []
    ln = W.day_lines(ws, dt.date(2026, 12, 6))[0]
    assert "Сильний вітер" in ln and "08:00–20:00" in ln and "Одеса" in ln
    assert W.short_line(ws, now=ts(5, 6)) == ""  # за межами доби
    assert W.short_line(ws, now=ts(5, 20)).startswith("1 ⚠️")


def test_official_line_format():
    from plugins.weather import official as OF
    ln = OF.lines([{"src": "ДСНС", "key": "dsns", "text": "#Черкащина : у Каневі ліквідували пожежу", "at": 0, "url": "https://t.me/dsns_telegram/1"}])[0]
    assert "#" not in ln and "Черкащина: у Каневі" in ln and "✈️ ДСНС" in ln and "джерело" not in ln


def test_count_lines():
    from plugins.newsroom.observances import ObservancesUI as O
    assert O._count_lines(["<b>Прогноз</b>", "📅 10.12 · раз", "📅 11.12 · два", "… ще 1 · відкрити Астрологію"]) == 3


def test_parse_web_formats():
    from plugins.weather import official as OF
    import datetime as dt
    now = dt.datetime(2026, 12, 5, 17, 0, tzinfo=dt.timezone(dt.timedelta(hours=2))).timestamp()
    page = ('<a href="/news/ukrayina-ne-zalishilasya-107657">Україна не залишилася наодинці з російським злом – Президент</a>'
            '<p>5 грудня 2026 року - 15:48</p>'
            '<a href="/news/news_kom/277259.html">Комітет з питань енергетики підтримав законопроєкт про ринок газу</a><p>05 грудня 2026, 09:33</p>'
            '<a href="/news/news_kom/277252.html">Комітет з питань фінансів підтримав зміни до Митного кодексу</a><p>05 грудня 2026, 13:17</p>')
    got = OF.parse_web(page, "https://www.president.gov.ua/news", now)
    assert len(got) == 3
    kom = OF.parse_web(page, "https://www.rada.gov.ua/news/news_kom", now, OF.WEB[-1 - 3][3] if False else dict((k, r) for k, _n, _u, r in OF.WEB)["rada_kom"])
    assert [k["text"][:30] for k in kom] == ["Комітет з питань енергетики пі"]
    assert OF._kmu_date("04/12/2026 : 9:00", now)


def test_youtube_atom():
    from plugins.weather import official as OF
    now = time.time()
    iso = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(now - 900))
    atom = (f'<feed><entry><title>Брифінг міністра</title><link rel="alternate" href="https://www.youtube.com/watch?v=x"/>'
            f"<published>{iso}</published></entry></feed>")
    got = OF.parse_rss(atom, now)
    assert got and got[0]["url"].endswith("v=x")
    assert "▶️" in OF.source_link({"src": "МОЗ", "url": got[0]["url"]})


def test_apify_and_committee_dates():
    from plugins.weather import official as OF
    now = time.time()
    items = [{"text": "Засідання комітету щодо ринку газу", "url": "https://www.facebook.com/EnergyCommitteeUA/posts/1",
              "time": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(now - 600))},
             {"fullText": "Air pollution alert in Europe", "twitterUrl": "https://x.com/WMO/status/5", "createdAt": time.strftime("%a %b %d %H:%M:%S +0000 %Y", time.gmtime(now - 300)),
              "author": {"userName": "WMO"}}]
    got = OF.parse_apify(items[:1], "fb", {"EnergyCommitteeUA": "Комітет з енергетики"}, now)
    assert got and got[0]["src"] == "Комітет з енергетики"
    got = OF.parse_apify(items[1:], "x", {"WMO": "ВМО"}, now)
    assert got and got[0]["src"] == "ВМО" and "𝕏" in OF.source_link(got[0])
    import datetime as dt
    n2 = dt.datetime(2026, 12, 2, 20, 0, tzinfo=dt.timezone(dt.timedelta(hours=2))).timestamp()
    assert OF._kmu_date("02 грудня,16:46", n2) == dt.datetime(2026, 12, 2, 16, 46, tzinfo=dt.timezone(dt.timedelta(hours=2))).timestamp()


def test_enrich_links():
    import asyncio
    from plugins.weather import official as OF
    now = time.time()
    posts = [{"src": "МАГАТЕ", "key": "iaea", "text": "Update 378 – IAEA statement on situation in Ukraine", "at": now, "url": "https://iaea.org/1"},
             {"src": "Міненерго", "key": "minenergo", "text": "ЗАЕС: ситуація під контролем", "at": now, "url": "https://t.me/x/1"},
             {"src": "МОЗ", "key": "moz", "text": "Польща посилює контроль за грипом", "at": now, "url": "https://t.me/x/2"}]

    async def ask(prompt, label=""):
        return "W1 | Оновлення 378: заява МАГАТЕ щодо ситуації в Україні | UA | 1\nU2 | Польща | -", None
    asyncio.run(OF.enrich(ask, posts))
    warn, off, world = OF.split(posts, with_world=True)
    wl = OF.lines(world)[0]
    assert "Оновлення 378" in wl and "🇺🇦" in wl and "🔗 Міненерго" in wl
    ol = "\n".join(OF.lines(off + warn))
    assert "🔗 МАГАТЕ" in ol and "🌍 Польща" in ol


def test_nature_and_science_groups():
    from plugins.weather import official as OF
    now = time.time()
    p = {"src": "Нацпарки", "key": "nat_npp", "text": "У НПП «Синевир» відновили екостежку - Суспільне", "at": now, "url": "https://news.google.com/x"}
    OF.nature_label(p)
    assert p["src"] == "Синевир · Суспільне" and not p["text"].endswith("Суспільне")
    g = OF.split([p, {"src": "Nature", "key": "nature", "text": "New climate model", "at": now, "url": "n"},
                  {"src": "Куншт", "key": "kunsht", "text": "Українські фізики відкрили", "at": now, "url": "k"}], with_world="all")
    assert [len(g[k]) for k in ("nature", "sci_world", "sci_ua")] == [1, 1, 1]


def test_search_fallback_url():
    from plugins.weather import official as OF
    u = OF.gnews_site("nszu.gov.ua")
    assert "site%3Anszu.gov.ua" in u and "hl=uk" in u
    import re
    page = '<a href="https://web.archive.org/web/20261205000000/https://nszu.gov.ua/news/x">t</a>'
    assert "https://nszu.gov.ua/news/x" in re.sub(r"(?:https?://web\.archive\.org)?/web/\d+(?:[a-z_]+)?/", "", page)


def test_usgs_swpc():
    from plugins.weather import official as OF
    now = time.time()
    q = {"features": [{"properties": {"mag": 3.1, "time": (now - 600) * 1000, "place": "Vrancea, Romania", "url": "u"}, "geometry": {"coordinates": [26.6, 45.7]}},
                      {"properties": {"mag": 4.0, "time": (now - 600) * 1000, "place": "Chile", "url": "c"}, "geometry": {"coordinates": [-70, -30]}}]}
    got = OF.parse_quakes(q, now)
    assert [g["key"] for g in got] == ["usgs_ua"]
    sw = OF.parse_swpc([{"message": "WARNING: Geomagnetic K-index of 5 expected", "issue_datetime": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(now - 60))}], now)
    assert sw and "K5" in sw[0]["uk"]
    warn, _o = OF.split(got + sw)
    assert len(warn) == 2


def test_mon_screen(tmp_path):
    import os
    from tests.test_plugins_newsroom import make_host
    from plugins.newsroom import Plugin as News
    host, bot, _ = make_host(tmp_path, lambda p, n: "{}")
    p = News(host)
    from plugins.weather import official as OF
    OF._STATE["posts"] = [{"src": "МОЗ", "key": "moz", "text": "Увага: спалах кору", "at": time.time(), "url": "https://t.me/mozofficial/1"}]
    t, rows = p.mon_screen(1)
    assert "Огляд джерел" in t and any("Попередження" in b[0] for r in rows for b in r)
    t2, _ = p.mon_section(1, "alerts")
    assert "спалах кору" in t2
    OF._STATE["posts"] = []


def test_air_colors_and_places_in_line():
    from plugins.weather import warnings as W
    air = W.parse_air([{"hourly": {"european_aqi": [65]}}, {"hourly": {"european_aqi": [85]}}, {"hourly": {"european_aqi": [20]}},
                       {"hourly": {"european_aqi": [70]}}], ["Київ", "Дніпро", "Львів", "Одеса"])
    line = W.word_line(air)
    assert "🔴 Дніпро 85" in line and "🟠 Одеса 70" in line and "+1" in line and "Львів" not in line
    det = "\n".join(W.detail_lines(air))
    assert "🟠 Київ (65)" in det and "🟢 до 40" in det
    assert [W.aq_dot(v) for v in (10, 45, 65, 90, 120)] == ["🟢", "🟡", "🟠", "🔴", "🟣"]


def test_wave_height_added_when_missing():
    from plugins.weather import warnings as W
    assert W.parse_marine([{"hourly": {"wave_height": [0.8, 2.34]}}, {"hourly": {"wave_height": [1.1]}}]) == 2.3
    w = {"src": "УкрГМЦ", "level": 1, "icons": ["🌊"], "event": "Високі хвилі", "desc": "", "areas": [], "onset": 0, "expires": 0, "wind": ""}
    W.add_wave_height([w], 2.3)
    assert "хвилі 2.3 м" in W.word_line([w])


def test_foreign_titles_translated_with_outlet_flag():
    import asyncio
    from plugins.weather import official as O
    posts = [{"key": "nyt_climate", "src": "The New York Times", "text": "Trump Waived the Pollution Rules", "at": 0, "url": "u"},
             {"key": "dw", "src": "DW", "text": "Floods in Germany", "at": 0, "url": "u"},
             {"key": "mindov", "src": "Міндовкілля", "text": "Новина українською", "at": 0, "url": "u"}]

    async def ask(prompt, label=None):
        assert "Новина українською" not in prompt
        return "1. Трамп скасував правила щодо забруднення\n2. Floods", "m"
    asyncio.run(O.translate(ask, posts))
    assert posts[0]["uk"].startswith("Трамп") and "uk" not in posts[1] and "uk" not in posts[2]
    ls = O.lines(posts)
    assert "🇺🇸 Трамп" in ls[0] and "🇩🇪" not in ls[1] and "🇺" not in ls[2].split("·")[0]


def test_line_places_and_wrapping():
    from plugins.weather import warnings as W
    wv = {"src": "УкрГМЦ", "level": 1, "icons": ["🌊"], "event": "Високі хвилі", "desc": "Висота хвиль до 1.0 м", "areas": ["Одеська область", "Миколаївська область", "Херсонська область"],
          "onset": 0, "expires": 0, "wind": ""}
    wd = {"src": "УкрГМЦ", "level": 1, "icons": ["🌬️"], "event": "Сильний вітер", "desc": "", "areas": ["Запорізька область"], "onset": 0, "expires": 0, "wind": "15–20 м/с"}
    air = W.parse_air([{"hourly": {"european_aqi": [61]}}], ["Київ"])
    out = W.word_line([wv, wd] + air)
    assert "хвилі 1.0 м: Одещина, Миколаївщина +1" in out and "Приазов" in out and "повітря погане: 🟠 Київ 61" in out
    assert 1 < len(out.split("\n")) <= 3 and "💨 повітря" in out


def test_places_grouped_by_region_and_two_lines():
    from plugins.weather import warnings as W
    wd = {"src": "УкрГМЦ", "level": 1, "icons": ["🌬️"], "event": "Сильний вітер", "desc": "", "wind": "15–20 м/с", "onset": 0, "expires": 0,
          "areas": ["в Керченській протоці, на заході Кримського району, по району Керч-Анапа, в у Одеса, в у Південний, в у Чорноморськ"]}
    wv = {"src": "УкрГМЦ", "level": 1, "icons": ["🌊"], "event": "Хвилі", "desc": "Висота хвиль до 1.0 м", "wind": "", "onset": 0, "expires": 0,
          "areas": ["в Дніпро-Бузькому лимані"]}
    out = W.word_line([wv, wd] + W.parse_air([{"hourly": {"european_aqi": [61]}}], ["Київ"]))
    assert "вітер 15–20 м/с: Крим, Одещина" in out and "хвилі 1.0 м: Миколаївщина" in out
    assert len(out.split("\n")) <= 3
