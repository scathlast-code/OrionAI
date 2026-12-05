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
    assert [w["event"] for w in ws] == ["Ожеледь", "Сильний вітер"]
    line = W.short_line(ws)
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
