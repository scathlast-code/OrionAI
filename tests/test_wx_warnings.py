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
