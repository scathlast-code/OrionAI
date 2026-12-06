"""⚠️ Попередження про небезпечні явища на найближчу ДОБУ (від цієї хвилини + 24 год), загальні й по областях.

Джерела:
- Укргідрометцентр — через MeteoAlarm (офіційна стрічка попереджень УкрГМЦ у форматі CAP: рівень, явище, області, час);
- ДСНС — дописи каналу t.me/dsns_telegram про «рівень небезпечності» за останню добу (якщо MeteoAlarm недоступний
  або щоб додати деталі);
- якість повітря — прогноз Copernicus CAMS (через Open-Meteo) по обласних центрах, карта станцій — SaveEcoBot;
- (Держекоінспекція, міністерства й служби — окремий розділ «⚠️ Попередження», див. official.py.)
Нічого не вигадуємо: немає попереджень — рядок не показується.
"""
from __future__ import annotations

import datetime as dt
import html
import logging
import re
import time

import httpx

log = logging.getLogger(__name__)

METEOALARM = "https://feeds.meteoalarm.org/api/v1/warnings/feeds-ukraine"
DSNS_TG = "https://t.me/s/dsns_telegram"
UGMC_WEB = "https://www.meteo.gov.ua/ua/Meteorolohichni-poperedzhennya"
UA = "Mozilla/5.0 (OrionAI weather warnings)"

LEVEL_ICON = {1: "⚠️", 2: "🔶", 3: "❗️"}  # І — жовтий, ІІ — помаранчевий, ІІІ — червоний
LEVEL_NAME = {1: "І рівень, жовтий", 2: "ІІ рівень, помаранчевий", 3: "ІІІ рівень, червоний"}

# явище → значок (спершу точніші слова з опису, потім — тип попередження MeteoAlarm)
WORD_ICONS = [
    (r"град", "🌨️"), (r"зсув|сел[ьі]|селев", "🫯"), (r"паводок|повін|підтоплен|розлив", "🌊"), (r"відлиг", "💦"),
    (r"вихор|смерч|торнадо", "🌪️"), (r"пожеж", "🔥"), (r"якість повітря|забрудн|запилен|пилов", "💨"),
    (r"ожелед|крижан|обледен|ожеледиц", "🧊"), (r"хуртовин|завірюх|хурделиц|сніговий шторм|сильний сніг|налипанн|сніг", "❄️"),
    (r"гроз|шквал", "⛈️"), (r"вітер|вітр", "🌬️"), (r"спек|висок\w* температур", "☀️"), (r"різк\w* потеплін|потеплінн", "🌡️"),
    (r"замороз|зниження температур|сильн\w* мороз|низьк\w* температур", "🥶"), (r"злив|дощ", "☔️"), (r"туман", "🌫️"),
    (r"лавин", "🏔️"), (r"хвил", "🌊"),
]
TYPE_ICON = {"1": "🌬️", "2": "🧊", "3": "⛈️", "4": "🌫️", "5": "☀️", "6": "🥶", "7": "🌊", "8": "🔥", "9": "🏔️",
             "10": "☔️", "12": "🌊", "13": "🌊"}

_CACHE: dict = {}


def icons_of(text: str, atype: str = "") -> list[str]:
    low = (text or "").lower()
    out = [ic for rx, ic in WORD_ICONS if re.search(rx, low)]
    if not out and TYPE_ICON.get(atype):
        out = [TYPE_ICON[atype]]
    return list(dict.fromkeys(out))


def wind_of(text: str) -> str:
    m = re.search(r"(\d{1,2}\s*[-–]\s*\d{1,2}|\d{1,2})\s*м/с", text or "")
    return re.sub(r"\s*[-–]\s*", "–", m.group(1)) + " м/с" if m else ""


def _ts(s):
    try:
        return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except Exception:  # noqa: BLE001
        return 0.0


def _param(info, name):
    for p in info.get("parameter") or []:
        if p.get("valueName") == name:
            return str(p.get("value") or "")
    return ""


def parse_meteoalarm(data: dict, now: float | None = None, hours: int = 24 * 7) -> list[dict]:
    """CAP JSON MeteoAlarm → попередження, що діють у вікні [зараз; зараз + hours]. Українською (uk-UA), без скасованих і замінених."""
    now = now or time.time()
    end = now + hours * 3600
    alerts = [w.get("alert") or {} for w in (data or {}).get("warnings") or []]
    replaced = set()
    for a in alerts:
        for ref in str(a.get("references") or "").split():
            parts = ref.split(",")
            if len(parts) >= 2:
                replaced.add(parts[1])
    out, seen = [], set()
    for a in alerts:
        if a.get("msgType") == "Cancel" or a.get("identifier") in replaced:
            continue
        infos = a.get("info") or []
        info = next((i for i in infos if str(i.get("language", "")).lower().startswith("uk")), infos[0] if infos else None)
        if not info:
            continue
        lvl_raw = _param(info, "awareness_level") or next((_param(i, "awareness_level") for i in infos if _param(i, "awareness_level")), "")
        typ_raw = _param(info, "awareness_type") or next((_param(i, "awareness_type") for i in infos if _param(i, "awareness_type")), "")
        try:
            lvl = int(lvl_raw.split(";")[0]) - 1  # MeteoAlarm: 2 — жовтий, 3 — помаранчевий, 4 — червоний
        except ValueError:
            lvl = 0
        if lvl < 1:
            continue
        onset = _ts(info.get("onset") or info.get("effective"))
        expires = _ts(info.get("expires"))
        if expires and expires < now or onset and onset > end:
            continue
        areas = [str(x.get("areaDesc") or "").strip() for x in info.get("area") or [] if x.get("areaDesc")]
        event = str(info.get("event") or "").strip()
        desc = re.sub(r"\s+", " ", html.unescape(str(info.get("description") or ""))).strip()
        key = (event, tuple(areas), onset)
        if key in seen:
            continue
        seen.add(key)
        atype = typ_raw.split(";")[0].strip()
        out.append({"src": "УкрГМЦ", "level": min(3, lvl), "type": atype, "event": event, "areas": areas, "onset": onset,
                    "expires": expires, "desc": desc, "icons": icons_of(f"{event} {desc}", atype), "wind": wind_of(desc or event)})
    merged = {}  # те саме явище того самого рівня й часу для різних портів/областей — одним попередженням зі списком місць
    for w in out:
        k = (w["event"], w["level"], w["onset"], w["expires"])
        if k in merged:
            merged[k]["areas"] += [a for a in w["areas"] if a not in merged[k]["areas"]]
        else:
            merged[k] = w
    out = sorted(merged.values(), key=lambda w: (-w["level"], w["onset"]))
    return out


LEVEL_RE = [(r"ІІІ\s*рів|III\s*рів|червон", 3), (r"ІІ\s*рів|II\s*рів|помаранч", 2), (r"І\s*рів|I\s*рів|жовт", 1)]


def parse_dsns(posts: list[dict], now: float | None = None, hours: int = 24) -> list[dict]:
    """Дописи ДСНС за останню добу з «рівнем небезпечності» → попередження."""
    now = now or time.time()
    out = []
    for p in posts:
        txt = p.get("text") or ""
        if "небезпечн" not in txt.lower() or "рів" not in txt.lower():
            continue
        at = _ts(p.get("date"))
        if at and now - at > hours * 3600:
            continue
        lvl = next((n for rx, n in LEVEL_RE if re.search(rx, txt)), 1)
        first = txt.split("\n")[0][:160]
        out.append({"src": "ДСНС", "level": lvl, "type": "", "event": first, "areas": [], "onset": at, "expires": 0, "desc": txt[:600],
                    "icons": icons_of(txt), "wind": wind_of(txt), "url": f"https://t.me/dsns_telegram/{p.get('id')}"})
    return out


DEI_NEWS = "https://www.dei.gov.ua/post?post_type_id=1&category_id=10"
DEI_RX = r"забрудн|повітр|викид|перевищ|загорян|пожеж|сміттєзвал|розлив|нафтопрод|аміак|хлор|отруєн"


def parse_dei(page: str, now: float | None = None) -> list[dict]:
    """Новини Держекоінспекції за сьогодні й учора, що стосуються забруднення повітря, води, пожеж → попередження."""
    now = now or time.time()
    today = dt.datetime.fromtimestamp(now, dt.timezone(dt.timedelta(hours=2))).date()
    out, seen = [], set()
    for m in re.finditer(r'<a[^>]+href="((?:https://www\.dei\.gov\.ua)?/post/(\d+))"[^>]*>(.*?)</a>', page or "", re.S):
        pid = m.group(2)
        title = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m.group(3)))).strip()
        if pid in seen or len(title) < 20:
            continue
        around = page[max(0, m.start() - 600): m.end() + 600]
        dm = re.search(r"(\d{2})\.(\d{2})\.(\d{4})", around)
        if not dm:
            continue
        try:
            d = dt.date(int(dm.group(3)), int(dm.group(2)), int(dm.group(1)))
        except ValueError:
            continue
        if (today - d).days > 1 or not re.search(DEI_RX, title.lower()):
            continue
        seen.add(pid)
        ics = icons_of(title) or ["💨"]
        out.append({"src": "ДЕІ", "level": 1, "type": "eco", "event": title[:200], "areas": [], "onset": 0, "expires": 0, "desc": "",
                    "icons": ics, "wind": "", "url": f"https://www.dei.gov.ua/post/{pid}"})
    return out


AQ_API = "https://air-quality-api.open-meteo.com/v1/air-quality"
MARINE_API = "https://marine-api.open-meteo.com/v1/marine"
SEA_POINTS = [("Одеса", 46.45, 30.85), ("Затока", 46.05, 30.55), ("Очаків", 46.55, 31.45)]  # трохи в морі, щоб модель мала хвилі


def aq_dot(v):
    """Колір якості повітря, як на моніторингових мапах (шкала EAQI): 🟢 добра · 🟡 помірна · 🟠 погана · 🔴 дуже погана · 🟣 надзвичайно погана."""
    v = int(v or 0)
    return "🟢" if v < 40 else "🟡" if v < 60 else "🟠" if v < 80 else "🔴" if v < 100 else "🟣"


def aq_word(v):
    v = int(v or 0)
    return "добре" if v < 40 else "помірне" if v < 60 else "погане" if v < 80 else "дуже погане" if v < 100 else "надзвичайно погане"


REGION_OF = [  # 📍 місця з попереджень УкрГМЦ → область чи край, коротко
    (r"крим|керч|анап|севастоп|ялт|феодос|євпатор|судак", "Крим"),
    (r"одес|південн(?:ий|ому)\b|чорноморськ|ізмаїл|дуна|рені|затока|білгород|бессараб", "Одещина"),
    (r"миколаїв|очак|дніпро-?бузьк|бузьк\w* лиман|кінбурн", "Миколаївщина"),
    (r"херсон|скадовськ|джарилгач|каховськ", "Херсонщина"),
    (r"азов|бердян|маріупол|запоріз|генічеськ|арабатськ", "Приазов'я"),
    (r"київ", "Київщина"), (r"львів", "Львівщина"), (r"харків", "Харківщина"), (r"дніпропетров|дніпр[оа]\b", "Дніпропетровщина"),
    (r"полтав", "Полтавщина"), (r"сум", "Сумщина"), (r"чернігів", "Чернігівщина"), (r"житомир", "Житомирщина"),
    (r"рівн", "Рівненщина"), (r"волин|луцьк", "Волинь"), (r"тернопіл", "Тернопільщина"), (r"хмельниц", "Хмельниччина"),
    (r"вінниц", "Вінниччина"), (r"черкас", "Черкащина"), (r"кропивниц|кіровоград", "Кіровоградщина"), (r"донец", "Донеччина"),
    (r"луган", "Луганщина"), (r"закарпат|ужгород", "Закарпаття"), (r"івано-франків|прикарпат", "Прикарпаття"), (r"чернів|буковин", "Буковина"),
    (r"карпат", "Карпати"),
]


def short_area(a):
    """«в Керченській протоці», «на заході Кримського району» → «Крим»; «Одеська область» → «Одещина». Невідоме — без службових слів."""
    low = (a or "").lower()
    for rx, name in REGION_OF:
        if re.search(rx, low):
            return name
    return re.sub(r"(?i)^(?:в у|в|у|на|по)\s+|\b(?:область|обл\.?|морський порт|порт|акваторія|узбережжя|району?|м\.)\b\s*", "", a or "").strip(" ,.-")


def places(w, n=2):
    """📍 Де саме — з попередження УкрГМЦ, областями чи краями (2, решта «+N»)."""
    if w.get("src") != "УкрГМЦ" or not w.get("areas"):
        return ""
    bits = [b for a in w["areas"] for b in re.split(r"\s*[,;]\s*", a or "") if b.strip()]
    ns = list(dict.fromkeys(short_area(b) for b in bits if short_area(b)))
    return (": " + ", ".join(ns[:n]) + (f" +{len(ns) - n}" if len(ns) > n else "")) if ns else ""


AQ_LEGEND = "🟢 до 40 — добре · 🟡 40–60 — помірно · 🟠 60–80 — погано · 🔴 80–100 — дуже погано · 🟣 понад 100 — надзвичайно погано"


def parse_marine(data):
    """Найвищі хвилі на добу біля узбережжя (Open-Meteo Marine), м — або None."""
    rows = data if isinstance(data, list) else [data]
    vals = [v for r in rows for v in (((r or {}).get("hourly") or {}).get("wave_height") or [])[:24] if isinstance(v, (int, float))]
    return round(max(vals), 1) if vals else None


AREA_SEA = {"одес": (46.45, 30.85), "чорномор": (46.25, 30.70), "ізмаїл": (45.30, 29.70), "дунай": (45.30, 29.70), "миколаї": (46.55, 31.45),
            "очак": (46.55, 31.45), "херсон": (46.10, 32.10), "азов": (46.60, 36.50), "запоріз": (46.60, 36.50), "бердян": (46.60, 36.50),
            "маріуп": (46.95, 37.60), "крим": (44.40, 33.90)}


async def fetch_wave(c, areas=()):
    """Висота хвиль саме там, де УкрГМЦ попереджає (за назвами місць); не впізнали місце — біля Одеси й Миколаєва."""
    pts = list(dict.fromkeys(xy for a in areas for k, xy in AREA_SEA.items() if k in (a or "").lower())) or [(p[1], p[2]) for p in SEA_POINTS]
    try:
        r = await c.get(MARINE_API, params={"latitude": ",".join(str(p[0]) for p in pts),
                                            "longitude": ",".join(str(p[1]) for p in pts),
                                            "hourly": "wave_height", "forecast_hours": 24, "timezone": "Europe/Kyiv"})
        if r.status_code == 200:
            return parse_marine(r.json())
    except Exception as exc:  # noqa: BLE001
        log.info("хвилі: %s", exc)
    return None


def add_wave_height(ws, h):
    """🌊 у попередженні немає висоти — дописуємо прогнозну з Open-Meteo Marine (з позначкою, звідки)."""
    if not h:
        return ws
    for w in ws:
        if "🌊" in (w.get("icons") or []) and not amounts(w)["wave"] and not re.search(r"паводок|повін|підтоплен", (w.get("event") or "").lower()):
            w["desc"] = ((w.get("desc") or "") + f" Висота хвиль до {h} м (прогноз Open-Meteo Marine для місць із попередження).").strip()
    return ws


def parse_air(data, names, now=None):
    """Якість повітря на добу (Copernicus CAMS через Open-Meteo, індекс EAQI): ≥60 — погана, ≥80 — дуже погана."""
    rows = data if isinstance(data, list) else [data]
    bad = []
    for name, r in zip(names, rows):
        vals = [v for v in ((r or {}).get("hourly") or {}).get("european_aqi") or [] if isinstance(v, (int, float))][:24]
        if vals and max(vals) >= 60:
            bad.append((name, int(max(vals))))
    if not bad:
        return []
    worst = max(v for _n, v in bad)
    return [{"src": "CAMS", "level": 2 if worst >= 100 else 1, "type": "air", "event": f"Погана якість повітря (індекс EAQI до {worst})",
             "areas": [f"{n} ({v})" for n, v in sorted(bad, key=lambda x: -x[1])], "onset": 0, "expires": 0,
             "desc": "60–80 — погана, 80–100 — дуже погана, понад 100 — надзвичайно погана.",
             "icons": ["💨"], "wind": "", "url": "https://www.saveecobot.com/ua/maps"}]


async def fetch_air(c, points):
    try:
        r = await c.get(AQ_API, params={"latitude": ",".join(str(p[1]) for p in points), "longitude": ",".join(str(p[2]) for p in points),
                                        "hourly": "european_aqi", "forecast_hours": 24, "timezone": "Europe/Kyiv"})
        if r.status_code == 200:
            return parse_air(r.json(), [p[0] for p in points])
    except Exception as exc:  # noqa: BLE001
        log.info("якість повітря: %s", exc)
    return []


async def fetch(now: float | None = None, points=None) -> list[dict]:
    """Попередження на добу: УкрГМЦ (MeteoAlarm) + ДСНС + якість повітря. Кеш — 20 хв."""
    if _CACHE.get("t", 0) > time.time() - 1200 and "w" in _CACHE:
        return _CACHE["w"]
    import os
    if os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("WX_WARN_NET"):  # у тестах — без мережі
        return []
    ugmc, dsns = [], []
    async with httpx.AsyncClient(timeout=httpx.Timeout(20, connect=8), headers={"User-Agent": UA}, follow_redirects=True, trust_env=False) as c:
        try:
            r = await c.get(METEOALARM)
            if r.status_code == 200:
                ugmc = parse_meteoalarm(r.json(), now)
        except Exception as exc:  # noqa: BLE001
            log.info("MeteoAlarm: %s", exc)
        try:
            r = await c.get(DSNS_TG)
            if r.status_code == 200:
                from plugins.newsroom.collectors import parse_preview
                dsns = parse_dsns(parse_preview(r.text)[1], now)
        except Exception as exc:  # noqa: BLE001
            log.info("ДСНС: %s", exc)
        air = await fetch_air(c, points) if points else []
        wv = [w for w in ugmc if "🌊" in (w.get("icons") or []) and not amounts(w)["wave"]]
        for w in wv:  # окремо для кожного попередження — для його місць
            add_wave_height([w], await fetch_wave(c, w.get("areas") or []))
    res = ugmc + dsns + air  # Держекоінспекція й інші органи — в окремому розділі «⚠️ Попередження» (official.py)
    _CACHE.update(t=time.time(), w=res)
    return res


KYIV = dt.timezone(dt.timedelta(hours=2))


def in_day(w: dict, day: dt.date) -> bool:
    """Чи діє попередження впродовж цієї календарної дати (за Києвом). Без часу закінчення (ДСНС) — лише день допису."""
    start = dt.datetime.combine(day, dt.time(0), KYIV).timestamp()
    end = start + 86400
    if w.get("type") == "air":
        return day == dt.datetime.now(KYIV).date()
    if not w["expires"]:
        return bool(w["onset"]) and start <= w["onset"] < end
    return (w["onset"] or 0) < end and w["expires"] > start


def day_lines(ws: list[dict], day: dt.date, esc=html.escape) -> list[str]:
    """Попередження саме на цей день — рядками всередині прогнозу дня: «⚠️ 🌬️ Сильний вітер 15–20 м/с · 08:00–20:00 · Одеса, …»."""
    out = []
    main = [w for w in ws if w["src"] in ("УкрГМЦ", "CAMS")] or [w for w in ws if w["src"] == "ДСНС"]
    for w in main:
        if not in_day(w, day):
            continue
        hm = lambda x: dt.datetime.fromtimestamp(x, KYIV).strftime("%H:%M") if x else ""  # noqa: E731
        when = ""
        if w["onset"] and w["expires"]:
            a, b = dt.datetime.fromtimestamp(w["onset"], KYIV), dt.datetime.fromtimestamp(w["expires"], KYIV)
            when = (hm(w["onset"]) if a.date() == day else "з учора") + "–" + (hm(w["expires"]) if b.date() == day else "далі")
        areas = ", ".join(w["areas"][:4]) + (f" і ще {len(w['areas']) - 4}" if len(w["areas"]) > 4 else "")
        ev = re.sub(r"^Попередження про\s+", "", w["event"] or "Попередження").strip()
        ev = ev[:1].upper() + ev[1:]
        link = f' · <a href="{esc(w.get("url") or UGMC_WEB)}">{"ДСНС" if w["src"] == "ДСНС" else "Copernicus" if w["src"] == "CAMS" else "УкрГМЦ"}</a>'
        out.append(f"{LEVEL_ICON[w['level']]} {' '.join(w['icons'])} {esc(ev)}" + (f" {esc(w['wind'])}" if w["wind"] and w["wind"] not in ev else "")
                   + (f" · {when}" if when else "") + (f" · 📍 {esc(areas)}" if areas else "") + link)
    return out


def short_line(ws: list[dict], now: float | None = None) -> str:
    """Коротко, значками: «2 ⚠️ 🌬️ 15–20 м/с 🧊 · 1 🔶 ❄️» — лише те, що діє впродовж найближчої доби (від зараз + 24 год).
    Основне — з УкрГМЦ; ДСНС — лише якщо від УкрГМЦ нічого."""
    now = now or time.time()
    ws = [w for w in ws if (w["onset"] or 0) <= now + 86400 and (not w["expires"] or w["expires"] >= now)]
    main = ([w for w in ws if w["src"] == "УкрГМЦ"] or [w for w in ws if w["src"] == "ДСНС"]) + [w for w in ws if w["src"] in ("CAMS", "ДЕІ")]
    parts = []
    for lvl in (3, 2, 1):
        group = [w for w in main if w["level"] == lvl]
        if not group:
            continue
        ics = list(dict.fromkeys(ic for w in group for ic in w["icons"]))
        winds = [w["wind"] for w in group if w["wind"] and "🌬️" in w["icons"] or w["wind"] and "⛈️" in w["icons"]]
        txt = []
        for ic in ics:
            txt.append(ic + (f" {winds[0]}" if ic in ("🌬️", "⛈️") and winds and not any(winds[0] in t for t in txt) else ""))
        parts.append(f"{len(group)} {LEVEL_ICON[lvl]} " + " ".join(txt))
    return " · ".join(parts)


ICON_WORD = {"🌨️": "град", "🫯": "зсуви", "🌊": "хвилі", "💦": "відлига", "🌪️": "смерч", "🔥": "пожежі", "💨": "забруднене повітря", "🧊": "ожеледь",
             "❄️": "сніг", "⛈️": "гроза", "🌬️": "вітер", "☀️": "спека", "🌡️": "потепління", "🥶": "мороз", "☔️": "злива", "🌫️": "туман",
             "🏔️": "лавини"}


def _num(rx, text):
    m = re.search(rx, text or "", re.I)
    return re.sub(r"\s*[-–]\s*", "–", m.group(1)).replace(",", ".").strip() if m else ""


def amounts(w: dict) -> dict:
    """Скільки саме: висота хвиль, швидкість вітру, опади, видимість, індекс повітря — з тексту попередження."""
    t = f"{w.get('event') or ''} {w.get('desc') or ''}"
    return {"wave": _num(r"хвил\w*[^.;]{0,40}?(\d+(?:[.,]\d+)?(?:\s*[-–]\s*\d+(?:[.,]\d+)?)?)\s*м(?![/а-яі])", t),
            "wind": w.get("wind") or "", "rain": _num(r"(\d+(?:\s*[-–]\s*\d+)?)\s*мм", t),
            "snow": _num(r"(\d+(?:\s*[-–]\s*\d+)?)\s*см", t),
            "vis": _num(r"видим\w*[^.;\d]{0,20}(\d+(?:\s*[-–]\s*\d+)?\s*(?:м|км))", t),
            "eaqi": _num(r"EAQI[^\d]{0,10}(\d+)", t)}


def _phrase(w: dict) -> list[tuple[str, str]]:
    """Що саме — двома-трьома словами, з силою явища: «🌊 штормові хвилі», «🌬️ шквальний вітер», «💨 забруднене повітря»."""
    ev, lvl, out = (w.get("event") or "").lower() + " " + (w.get("desc") or "").lower(), w.get("level") or 1, []
    a = amounts(w)
    for ic in w.get("icons") or []:
        if ic == "🌊":
            t = "паводок" if re.search(r"паводок|повін|підтоплен", ev) else ("штормові хвилі" if lvl >= 2 or "шторм" in ev else "високі хвилі")
        elif ic == "🌬️":
            t = "шквальний вітер" if "шквал" in ev else ("штормовий вітер" if lvl >= 2 or "шторм" in ev else "сильний вітер")
        elif ic == "💨":
            t = "сильно забруднене повітря" if lvl >= 2 else "забруднене повітря"
            if w.get("src") == "CAMS" and w.get("areas"):  # де саме — 2 найгірші міста з кольором, як на мапах; решта «+N»
                pts = [re.match(r"(.+?)\s*\((\d+)\)", x) for x in w["areas"]]
                pts = [(m.group(1), int(m.group(2))) for m in pts if m]
                if pts:
                    more = f" +{len(pts) - 2}" if len(pts) > 2 else ""
                    out.append((ic, f"повітря {aq_word(max(v for _n, v in pts))}: " + ", ".join(f"{aq_dot(v)} {n} {v}" for n, v in pts[:2]) + more))
                    continue
        elif ic == "🌫️":
            t = "сильний туман" if lvl >= 2 or "сильн" in ev else "туман"
        elif ic == "❄️":
            t = "хуртовина" if re.search(r"хуртовин|завірюх", ev) else ("сильний сніг" if lvl >= 2 or "сильн" in ev else "сніг")
        elif ic == "🧊":
            t = "ожеледиця"
        elif ic == "⛈️":
            t = "гроза"
        elif ic == "🥶":
            t = "сильний мороз" if lvl >= 2 or "сильн" in ev else "заморозки"
        else:
            t = ICON_WORD.get(ic, "")
        extra = {"🌊": a["wave"] and f"{a['wave']} м", "🌬️": a["wind"], "⛈️": a["wind"], "☔️": a["rain"] and f"{a['rain']} мм",
                 "❄️": (a["snow"] and f"{a['snow']} см") or (a["rain"] and f"{a['rain']} мм"), "🌫️": a["vis"] and f"видимість {a['vis']}",
                 "💨": a["eaqi"] and f"індекс {a['eaqi']}"}.get(ic) or ""
        if extra:  # є число — воно й показує силу: «хвилі 2–3 м», «вітер 15–20 м/с», «повітря · індекс 62»
            noun = {"🌊": "хвилі", "🌬️": "шквальний вітер" if "шквал" in t else "вітер", "💨": "повітря", "🌫️": "туман", "☔️": "злива"}.get(ic, t)
            t = f"{noun} {extra}" if ic != "💨" else f"{noun} · {extra} (погане)" if lvl < 2 else f"{noun} · {extra} (дуже погане)"
        out.append((ic, t + places(w)))
    return out


def word_line(ws: list[dict], now: float | None = None, width: int = 46, max_lines: int = 3) -> str:
    """Один рядок під «Погодою»: значок і що саме — «🌊 високі хвилі · 🌬️ сильний вітер · 💨 погана якість повітря».
    Лише те, що діє впродовж доби; найсильніше першим; не вміщається в рядок — решта як «+N»."""
    now = now or time.time()
    ws = [w for w in ws if (w["onset"] or 0) <= now + 86400 and (not w["expires"] or w["expires"] >= now)]
    main = ([w for w in ws if w["src"] == "УкрГМЦ"] or [w for w in ws if w["src"] == "ДСНС"]) + [w for w in ws if w["src"] in ("CAMS", "ДЕІ")]
    if not main:
        return ""
    seen, items = {}, []
    for w in sorted(main, key=lambda w: -w["level"]):
        for ic, t in _phrase(w):
            if ic not in seen:
                seen[ic] = len(items)
                items.append(f"{ic} {t}".strip())
    vis = lambda x: len(x) + sum(1 for ch in x if ord(ch) > 0x2000)  # noqa: E731 — значок займає ~2 літери
    items = [it.replace(" ", "\u00a0", 1) for it in items]  # значок не відривається від свого тексту (💨 — на тому ж рядку, що «повітря»)
    lines_, cur = [], ""
    for k, it in enumerate(items):  # 2 рядки; третій — лише коли не вміщається
        cand = (cur + " · " if cur else "") + it
        if cur and vis(cand) > width:
            lines_.append(cur)
            cur = it
            if len(lines_) >= max_lines:
                lines_[-1] += f" +{len(items) - k}"
                return "\n".join(lines_)
        else:
            cur = cand
    if cur:
        lines_.append(cur)
    return "\n".join(lines_[:max_lines])


def _hm(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone(dt.timedelta(hours=2))).strftime("%d.%m %H:%M") if ts else ""


def detail_lines(ws: list[dict], esc=html.escape) -> list[str]:
    """Розписано: де, коли і що — для повного прогнозу й «Погоди детально»."""
    out = []
    for w in ws:
        when = ""
        if w["onset"] or w["expires"]:
            when = f"{_hm(w['onset'])}–{_hm(w['expires'])}" if w["expires"] else f"з {_hm(w['onset'])}"
        shown = w["areas"][:12]
        if w["src"] == "CAMS":  # 🟢🟡🟠🔴🟣 біля кожного міста — як на мапах якості повітря
            shown = [(lambda m: f"{aq_dot(m.group(2))} {x}" if m else x)(re.match(r".+?\((\d+)\)", x) and re.match(r"(.+?)\s*\((\d+)\)", x)) for x in shown]
        areas = ", ".join(shown) + (f" і ще {len(w['areas']) - 12}" if len(w["areas"]) > 12 else "")
        label = {"ДСНС": "ДСНС", "CAMS": "Copernicus · SaveEcoBot", "ДЕІ": "Держекоінспекція"}.get(w["src"], "УкрГМЦ")
        src = f'<a href="{esc(w.get("url") or UGMC_WEB)}">{label}</a>'
        out.append(f"{LEVEL_ICON[w['level']]} {' '.join(w['icons'])} <b>{esc(w['event'] or 'Попередження')}</b>"
                   + (f" · {esc(when)}" if when else "") + (f"\n   📍 {esc(areas)}" if areas else "")
                   + (f"\n   {esc(AQ_LEGEND if w['src'] == 'CAMS' else w['desc'][:300])}" if w["desc"] and w["desc"] != w["event"] else "") + f" · {src}")
    return out
