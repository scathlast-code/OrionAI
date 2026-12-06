"""🏛 Офіційні джерела за останню добу: міністерства, служби, Офіс Президента, Верховна Рада, GreenPost.

Читаємо публічні Telegram-канали (вебпревʼю t.me/s/…) і сайт Держекоінспекції. З кожного допису за 24 год:
- ⚠️ «Попередження» — якщо це попередження/обмеження/небезпека (відключення, заборони, епідемії, забруднення…);
- 🏛 «Офіційно» — решта рішень і заяв (коротко, з посиланням).
Погодні попередження — окремо, у рядку погоди (warnings.py). Канали, яких не вдалося знайти, позначаються в стані —
нічого не вигадуємо й не підставляємо.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import html
import logging
import re
import time

import httpx

from . import warnings as W

log = logging.getLogger(__name__)

# (ключ, назва, [можливі @канали], слово, яке має бути в назві каналу — щоб не взяти чужий)
SOURCES = [
    ("dsns", "ДСНС", ["dsns_telegram"], "ДСНС"),
    ("moz", "МОЗ", ["mozofficial"], "МОЗ"),
    ("nszu", "НСЗУ", ["NSZU_gov"], "НСЗУ"),
    ("mineco", "Мінекономіки", ["mineconomdevUA"], "економ"),
    ("mindov", "Міндовкілля", ["mindovkillia"], "довкіл"),
    ("minagro", "Мінагро", ["mapfu2022", "minagro_ua"], "аграр"),
    ("minenergo", "Міненерго", ["energyofukraine"], "енерг"),
    ("minrozv", "Мінвідновлення", ["MinInfraUA", "minregionua"], "Мін"),
    ("ukrenergo", "Укренерго", ["Ukrenergo"], "Укренерго"),
    ("naftogaz", "Нафтогаз", ["naftogaz", "NaftogazUA", "naftogazofficial"], "Нафтогаз"),
    ("nerc", "НКРЕКП", ["nerc_ua", "nkrekp", "NKREKP_gov"], "НКРЕКП"),
    ("nazk", "НАЗК", ["NAZK_gov", "nazk_gov_ua", "nazkgov"], "НАЗК"),
    ("nanc", "НАНЦ", ["vernadsky_antarctica", "antarcticcenterua"], "ernad"),
    ("geo", "Держгеонадра", ["geo_gov_ua", "derzhgeonadra", "Derzhgeonadra", "geonadra"], "надр"),
    ("kmu", "Уряд", ["KabminUA_official", "kabmin_ua_official", "KabminUA"], "Кабінет"),
    ("op", "Офіс Президента", ["OP_UA"], "Офіс Президента"),
    ("vru", "Верховна Рада", ["verkhovnaradaukrainy"], "Рада"),
    ("kom_energy", "Комітет з енергетики", ["EnergyCommittee"], "нерг"),
    ("kom_health", "Комітет зі здоров'я", ["komzn"], "здоров"),
    ("forests", "Ліси України", ["forestsofukraine"], "ліс"),
    ("president", "Президент", ["V_Zelenskiy_official"], "Україн"),
    ("dtek", "ДТЕК", ["dtek_ua"], "ДТЕК"),
    ("dei_tg", "Держекоінспекція", ["deionline"], "екоінспек"),
    ("dei_sw", "ДЕІ Південно-Західного округу", ["derzhecoinspekciya_pivdenno_zah"], "екоінспек"),
]
# Профільні комітети Ради (довкілля, енергетика, агро, здоров'я): окремих публічних каналів не знайдено —
# їхні рішення публікує канал Верховної Ради; свій канал комітету можна додати в «🏛 Офіційні джерела».
# сайти на WordPress мають RSS — читаємо його, якщо каналу немає (або додатково)
RSS = {"geo": "https://www.geo.gov.ua/feed/", "nanc": "https://uac.gov.ua/feed/"}
WARN_RX = (r"попереджа|попереджен|увага|небезпе|обмежен|відключен|графік\w* (?:відключ|подач)|заборон|евакуац|епідем|спалах|"
           r"отруєн|забрудн|тривог|надзвичайн|аварі|кип'ят|карантин|пожеж|викид|розлив|ботулізм|кір\b|грип|холер|радіац|"
           r"\bwarning|\balert|emergency|outbreak|radiation|nuclear safety|heatwave|wildfire|flood")

_STATE: dict = {"t": 0.0, "posts": [], "handles": {}, "task": None}


def _state_file():
    import os
    base = os.path.dirname(os.environ.get("DB_PATH") or os.environ.get("MANAGER_DB_PATH") or "") or "data"
    return os.path.join(base, "official_state.json")


def _state_save():
    """Що вже прочитано — на диск: після перезапуску бота «Що читає» не показує все як «не знайдено»."""
    import json
    import os
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    try:
        with open(_state_file(), "w", encoding="utf-8") as f:
            json.dump({k: _STATE.get(k) for k in ("t", "posts", "handles", "soc_ok", "tr")}, f, ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001
        log.info("офіційні: стан не збережено: %s", exc)


def _state_load():
    import json
    import os
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    try:
        with open(_state_file(), encoding="utf-8") as f:
            d = json.load(f)
        _STATE.update({k: v for k, v in d.items() if v is not None})
        _STATE["posts"] = [p_ for p_ in (_STATE.get("posts") or []) if p_.get("key") not in ("greenpost", "gp_rss")]  # GreenPost — це ми, не джерело
        for k_ in ("greenpost", "gp_rss"):
            (_STATE.get("handles") or {}).pop(k_, None)
        _STATE["t"] = min(float(_STATE.get("t") or 0), time.time() - 1500)  # після перезапуску — оновити скоро, але показувати збережене
    except FileNotFoundError:
        pass
    except Exception as exc:  # noqa: BLE001
        log.info("офіційні: стан не прочитано: %s", exc)


def _title_ok(page_title: str, word: str) -> bool:
    return word.lower()[:6] in (page_title or "").lower()


async def _read(c, handle):
    from plugins.newsroom.collectors import parse_preview
    r = await c.get(f"https://t.me/s/{handle}")
    if r.status_code != 200 or "tgme_widget_message" not in r.text:
        return "", []
    return parse_preview(r.text)


async def refresh(now: float | None = None, ask=None) -> list[dict]:
    """Перечитати всі джерела (не частіше ніж раз на 30 хв). → дописи за 24 год."""
    now = now or time.time()
    posts, handles = [], dict(_STATE.get("handles") or {})
    sem = asyncio.Semaphore(5)
    async with httpx.AsyncClient(timeout=httpx.Timeout(15, connect=6), headers={"User-Agent": W.UA}, follow_redirects=True, trust_env=False) as c:
        async def one(key, name, cands, word):
            async with sem:
                order = ([handles[key]] if handles.get(key) else []) + [h for h in cands if h != handles.get(key)]
                for h in order:
                    try:
                        title, ps = await _read(c, h)
                    except Exception as exc:  # noqa: BLE001
                        log.info("офіційні: %s: %s", h, exc)
                        continue
                    if ps and (_title_ok(title, word) or sum(word.lower()[:6] in (p_.get("text") or "").lower() for p_ in ps) >= 2):
                        # назва каналу буває латиницею (NaftogazUA) — тоді звіряємо за дописами: слово має траплятися хоча б двічі
                        handles[key] = h
                        for p in ps:
                            at = W._ts(p.get("date"))
                            if at and now - at <= 24 * 3600 and (p.get("text") or "").strip():
                                posts.append({"src": name, "key": key, "text": p["text"], "at": at, "url": f"https://t.me/{h}/{p['id']}"})
                        return
                handles.pop(key, None)  # не знайдено — покажемо в стані
        await asyncio.gather(*(one(*s) for s in SOURCES))
        names = {k: n for k, n, _c, _w in SOURCES}
        for key, url in RSS.items():  # 📰 сайти з RSS — коли каналу немає
            if handles.get(key):
                continue
            items, ok = [], False
            try:
                r = await c.get(url)
                ok = r.status_code == 200 and "<rss" in r.text[:1000]
                items = parse_rss(r.text, now) if ok else []
            except Exception as exc:  # noqa: BLE001
                log.info("офіційні: RSS %s: %s", url, exc)
            if ok:
                handles[key] = url.split("/")[2]
            for it in items:
                posts.append({"src": names[key], "key": key, **it})
        async def web(key, name, url, rx):  # 🌐 сайти органів влади
            async with sem:
                page = ""
                try:
                    r = await c.get(url)
                    if r.status_code == 200:
                        page = r.text
                except Exception as exc:  # noqa: BLE001
                    log.info("офіційні: %s: %s", url, exc)
                if not page:  # 🗄 сайт закритий для сервера — свіжий знімок зі світового архіву (Wayback Machine)
                    page = await wayback(c, url)
                    if page:
                        handles[key + "_arch"] = "web.archive.org"
                if page:
                    got = parse_web(page, url, now, rx)
                    handles[key] = url.split("/")[2]
                    posts.extend({"src": name, "key": key, **it} for it in got)
        await asyncio.gather(*(web(*w) for w in WEB))
        for key, (name, url) in list(RSS_EXTRA.items()) + list(WORLD_RSS.items()) + list(UA_SCI_RSS.items()) + list(NATURE_RSS.items()) + list(SPACE_UA.items()):
            try:
                r = await c.get(url)
                if r.status_code == 200 and ("<rss" in r.text[:1000] or "<feed" in r.text[:1000]):
                    handles[key] = url.split("/")[2]
                    posts.extend({"src": name, "key": key, **it} for it in parse_rss(r.text, now))
            except Exception as exc:  # noqa: BLE001
                log.info("офіційні: RSS %s: %s", url, exc)
        for key, (name, domain) in SEARCH_SITES.items():  # 🔎 через пошук новин
            try:
                r = await c.get(gnews_site(domain, "en" if key in WORLD_SEARCH else "uk"))
                if r.status_code == 200 and "<rss" in r.text[:1000]:
                    items = parse_rss(r.text, now)
                    for it in items:
                        it["text"] = re.sub(r"\s+[-–]\s+[^-–]{2,60}$", "", it["text"])  # «Заголовок - Видання»
                    handles[key] = "news.google.com"
                    posts.extend({"src": name, "key": key, **it} for it in items)
            except Exception as exc:  # noqa: BLE001
                log.info("офіційні: пошук %s: %s", domain, exc)
        try:  # 🌋 USGS — землетруси; 🧲 NOAA — магнітні бурі; 📰 NOAA — новини
            r = await c.get(USGS_QUAKES)
            if r.status_code == 200:
                posts.extend(parse_quakes(r.json(), now))
                handles["usgs"] = "earthquake.usgs.gov"
            r = await c.get(SWPC_ALERTS)
            if r.status_code == 200:
                posts.extend(parse_swpc(r.json(), now))
                handles["swpc"] = "swpc.noaa.gov"
            r = await c.get(NOAA_NEWS)
            if r.status_code == 200 and "<rss" in r.text[:1000]:
                posts.extend({"src": "NOAA", "key": "noaa", **it} for it in parse_rss(r.text, now))
                handles["noaa"] = "noaa.gov"
        except Exception as exc:  # noqa: BLE001
            log.info("офіційні: USGS/NOAA: %s", exc)
        try:  # 📘📸𝕏 соцмережі (Apify, раз на 6 год)
            posts.extend(await refresh_social(c, now))
        except Exception as exc:  # noqa: BLE001
            log.info("офіційні: соцмережі: %s", exc)
        try:  # 🏛 Урядовий портал — новини всіх органів виконавчої влади
            r = await c.get(KMU_NEWS)
            if r.status_code == 200:
                got = parse_kmu(r.text, now)
                for it in got:
                    posts.append({"src": it.pop("org") or "Уряд", "key": "kmu_web", **it})
                if got or "/news/" in r.text:
                    handles["kmu_web"] = "kmu.gov.ua"
        except Exception as exc:  # noqa: BLE001
            log.info("офіційні: kmu.gov.ua: %s", exc)
        try:  # 🌿 Держекоінспекція — сайт
            r = await c.get(W.DEI_NEWS)
            if r.status_code == 200:
                for w in W.parse_dei(r.text, now):
                    posts.append({"src": "Держекоінспекція", "key": "dei", "text": w["event"], "at": now, "url": w["url"]})
                handles["dei"] = "dei.gov.ua"
        except Exception as exc:  # noqa: BLE001
            log.info("офіційні: ДЕІ: %s", exc)
    posts = [p for p in posts if p["key"] not in MEDIA_RSS or re.search(MEDIA_TOPICS, (p["text"] or "").lower())]
    for p in posts:
        if p["key"] in NATURE_RSS or p["key"] == "space_ua_news":
            nature_label(p)
        if p["key"] in ("reuters", "ap"):
            p["text"] = re.sub(r"\s+[-–]\s+[^-–]{2,60}$", "", p["text"])
    posts.sort(key=lambda p: -p["at"])
    try:
        await translate(ask, posts)  # 🌍 спершу переклад усіх іноземних (окремо — надійніше за один великий запит)
    except Exception:  # noqa: BLE001
        log.info("офіційні: переклад", exc_info=True)
    try:
        await enrich(ask, posts)
    except Exception:  # noqa: BLE001
        log.info("офіційні: позначки", exc_info=True)
    _STATE.update(t=time.time(), posts=posts, handles=handles)
    _state_save()
    log.info("офіційні джерела: читаються %s; не знайдено: %s; дописів за добу: %d", ", ".join(f"{k}={v}" for k, v in handles.items()),
             ", ".join(k for k, *_r in SOURCES if k not in handles) or "—", len(posts))
    return posts


KMU_NEWS = "https://www.kmu.gov.ua/"  # головна: і урядові новини, і новини всіх органів влади
MONTHS_UA = ["січня", "лютого", "березня", "квітня", "травня", "червня", "липня", "серпня", "вересня", "жовтня", "листопада", "грудня"]


_MON = "|".join(MONTHS_UA)
_D1 = re.compile(r"(\d{1,2})\s+(" + _MON + r")(?:\s+(\d{4}))?(?:\s+року)?\s+о\s+(\d{1,2}):(\d{2})")   # 5 грудня 2026 року о 14:10
_D2 = re.compile(r"(\d{1,2}):(\d{2}),?\s+(\d{1,2})\s+(" + _MON + r")(?:\s+(\d{4}))?")                  # 16:28, 05 грудня 2026
_D4 = re.compile(r"(\d{1,2})\s+(" + _MON + r")\s+(\d{4})(?:\s+року)?\s*[,|·-]?\s*(?:о\s+)?(\d{1,2}):(\d{2})")  # 04 грудня 2026, 15:33 · 4 грудня 2026 | 16:00
_D6 = re.compile(r"(\d{1,2})\s+(" + _MON + r")\s*,\s*(\d{1,2}):(\d{2})")                                        # 02 грудня,16:46
_D5 = re.compile(r"(\d{2})/(\d{2})/(\d{4})\s*:?\s*(\d{1,2}):(\d{2})")                                          # 04/08/2025 : 9:00
_D3 = re.compile(r"(\d{1,2})\s+(" + _MON + r")\s+(\d{4})")                                                # 05 грудня 2026


def _kmu_date(text: str, now: float, last: bool = False) -> float:
    tz = dt.timezone(dt.timedelta(hours=2))
    found = []
    for rx, conv in ((_D4, lambda g: (g[0], g[1], g[2], g[3], g[4])), (_D6, lambda g: (g[0], g[1], "", g[2], g[3])), (_D5, lambda g: (g[0], MONTHS_UA[int(g[1]) - 1] if 1 <= int(g[1]) <= 12 else "", g[2], g[3], g[4])),
                     (_D1, lambda g: (g[0], g[1], g[2], g[3], g[4])), (_D2, lambda g: (g[2], g[3], g[4], g[0], g[1])),
                     (_D3, lambda g: (g[0], g[1], g[2], "12", "0"))):
        for m in rx.finditer(text or ""):
            found.append((m.start(), conv(m.groups())))
        if found:
            break
    if not found:
        return 0.0
    day, mon, year, hh, mm = (max if last else min)(found)[1]
    y = int(year) if year else dt.datetime.fromtimestamp(now, tz).year
    if mon not in MONTHS_UA:
        return 0.0
    try:
        at = dt.datetime(y, MONTHS_UA.index(mon) + 1, int(day), int(hh), int(mm), tzinfo=tz).timestamp()
    except ValueError:
        return 0.0
    if not year and at > now + 86400:  # «31 грудня» на початку січня — минулий рік
        at = dt.datetime(y - 1, MONTHS_UA.index(mon) + 1, int(day), int(hh), int(mm), tzinfo=tz).timestamp()
    return at


def parse_kmu(page: str, now: float | None = None) -> list[dict]:
    """Урядовий портал: новини всіх міністерств і служб за 24 год. «Міненерго, опубліковано 5 грудня 2026 року о 14:10»."""
    now = now or time.time()
    tz = dt.timezone(dt.timedelta(hours=2))
    out, seen = [], set()
    for m in re.finditer(r'<a[^>]+href="((?:https://www\.kmu\.gov\.ua)?/news/[^"#?]+)"[^>]*>(.*?)</a>', page or "", re.S):
        url = m.group(1) if m.group(1).startswith("http") else "https://www.kmu.gov.ua" + m.group(1)
        title = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m.group(2)))).strip()
        if url in seen or len(title) < 25:
            continue
        after = re.sub(r"<[^>]+>", " ", page[m.end(): m.end() + 800])
        before = re.sub(r"<[^>]+>", " ", page[max(0, m.start() - 400): m.start()])
        at = _kmu_date(after, now) or _kmu_date(before, now, last=True)
        if not at:
            continue
        around = after
        if now - at > 24 * 3600:
            continue
        org = re.search(r"([А-ЯІЇЄҐ][^,.\n]{2,80}),\s*опубліковано", around)
        seen.add(url)
        out.append({"text": title, "at": at, "url": url, "org": re.sub(r"\s+", " ", org.group(1)).strip() if org else ""})
    return out


# сайти органів влади: (ключ, назва, сторінка новин, фільтр тем або None)
WEB = [
    ("moz_web", "МОЗ", "https://moz.gov.ua/uk/ostanni-novini", None),
    ("me_web", "Мінекономіки", "https://me.gov.ua/News/List?lang=uk-UA&tag=News", None),
    ("mepr_web", "Міндовкілля", "https://mepr.gov.ua/topics/novyny/", None),
    ("mev_web", "Міненерго", "https://mev.gov.ua/", None),
    ("op_web", "Офіс Президента", "https://www.president.gov.ua/news", None),
    ("mininfra_web", "Мінрозвитку", "https://mininfra.gov.ua/timeline?&type=posts&type=posts&category_id=2", None),
    # ці сайти не відкриваються з-за кордону (мені звідси — помилка); сервер бота пробує теж, не вийде — лишиться ❔
    ("nszu_web", "НСЗУ", "https://nszu.gov.ua/novini", None),
    ("minagro_web", "Мінагро", "https://minagro.gov.ua/news", None),
    ("dsns_web", "ДСНС", "https://dsns.gov.ua/news", None),
    ("rada_web", "Верховна Рада", "https://www.rada.gov.ua/newscenter", None),
    # профільні комітети Ради — лише довкілля, енергетика, агро, здоров'я
    ("kom_eco_web", "Комітет з екополітики", "https://komekolog.rada.gov.ua/news/main_news/", None),
    ("kom_energy_web", "Комітет з енергетики", "https://kompek.rada.gov.ua/news/main_news/", None),
    ("kom_agro_web", "Аграрний комітет", "https://komagropolit.rada.gov.ua/news/main_news/", None),
    ("kom_health_web", "Комітет зі здоров'я", "https://komzdrav.rada.gov.ua/news/main_news/", None),
    ("rada_kom", "Комітети Ради", "https://www.rada.gov.ua/news/news_kom",
     r"еколог|довкілл|природ|енергетик|житлово-комунал|аграрн|земельн|сільськ|здоров|медичн|охорон\w* здоров"),
]
RSS_EXTRA = {
    # ▶️ YouTube — публічні RSS каналів (без ключів)
    "yt_mepr": ("Міндовкілля", "https://www.youtube.com/feeds/videos.xml?channel_id=UCo7vyKSW7hGIgBUXWs_wiQQ"),
    "yt_nanc": ("НАНЦ", "https://www.youtube.com/feeds/videos.xml?channel_id=UC9gaUkmCs675ie5gij8tewg"),
    "yt_op": ("Офіс Президента", "https://www.youtube.com/feeds/videos.xml?user=PresidentGovUa"),
    "yt_rada": ("Верховна Рада", "https://www.youtube.com/feeds/videos.xml?user=RadaTVchannel"),
    "yt_kom_eco": ("Комітет з екополітики", "https://www.youtube.com/feeds/videos.xml?channel_id=UC7ma1obUfMjHuQak4KSMpVQ"),
    "yt_kom_energy": ("Комітет з енергетики", "https://www.youtube.com/feeds/videos.xml?channel_id=UCW3w2G8OdKFheABYB9FenOA"),
    "yt_kom_agro": ("Аграрний комітет", "https://www.youtube.com/feeds/videos.xml?channel_id=UCyZcyRKtyM1z46c8C44537w"),
}
# 🌍 міжнародні організації (клімат, довкілля, ядерна безпека, здоров'я, права тварин) — RSS; які не відкриються, лишаться ❔
WORLD_RSS = {
    "iaea": ("МАГАТЕ", "https://www.iaea.org/feeds/topnews"),
    "who": ("ВООЗ", "https://www.who.int/rss-feeds/news-english.xml"),
    "un_climate": ("ООН · клімат", "https://news.un.org/feed/subscribe/en/news/topic/climate-change/feed/rss.xml"),
    "unep": ("ЮНЕП", "https://www.unep.org/rss.xml"),
    "wmo": ("ВМО", "https://wmo.int/rss.xml"),
    "ipcc": ("МГЕЗК", "https://www.ipcc.ch/feed/"),
    "c3s": ("Copernicus", "https://climate.copernicus.eu/rss.xml"),
    "greenpeace": ("Greenpeace", "https://www.greenpeace.org/international/feed/"),
    "peta": ("PETA", "https://www.peta.org/feed/"),
    "ifaw": ("IFAW", "https://www.ifaw.org/rss"),
    # агро, енергетика, здоров'я, довкілля
    "fao": ("ФАО", "https://www.fao.org/feeds/fao-newsroom-rss"),
    "iea": ("МЕА", "https://www.iea.org/rss/news"),
    "irena": ("IRENA", "https://www.irena.org/rss"),
    "ecdc": ("ECDC", "https://www.ecdc.europa.eu/en/taxonomy/term/1307/feed"),
    "efsa": ("EFSA", "https://www.efsa.europa.eu/en/all/rss"),
    "eea": ("Європейське агентство довкілля", "https://www.eea.europa.eu/en/newsroom/news/RSS"),
    "iucn": ("МСОП", "https://iucn.org/rss.xml"),
    "euronews_green": ("Euronews Green", "https://www.euronews.com/rss?level=vertical&name=green"),
    "mongabay": ("Mongabay", "https://news.mongabay.com/feed/"),
    "carbonbrief": ("Carbon Brief", "https://www.carbonbrief.org/feed/"),
    # великі наукові видання й журнали
    "nature": ("Nature", "https://www.nature.com/nature.rss"),
    "nclimate": ("Nature Climate Change", "https://www.nature.com/nclimate.rss"),
    "science": ("Science", "https://www.science.org/rss/news_current.xml"),
    "lancet": ("The Lancet", "https://www.thelancet.com/rssfeed/lancet_current.xml"),
    "newscientist": ("New Scientist", "https://www.newscientist.com/feed/home/"),
    "sciam": ("Scientific American", "http://rss.sciam.com/ScientificAmerican-Global"),
}
# 🔬 українська наука — окремо від іноземної
UA_SCI_RSS = {
    "kunsht": ("Куншт", "https://kunsht.com.ua/feed/"),
    "naukaua": ("Наука.ua", "https://nauka.ua/feed"),
    "nas": ("НАН України", "https://www.nas.gov.ua/UA/rss/news.xml"),
}
WORLD_RSS.update({})
# 🌲 заповідники й нацпарки: новини про них (Google News — пошук по всіх виданнях) + Держлісагентство, у віданні якого більшість НПП
NATURE_RSS = {
    "nat_npp": ("Нацпарки", "https://news.google.com/rss/search?q=%22%D0%BD%D0%B0%D1%86%D1%96%D0%BE%D0%BD%D0%B0%D0%BB%D1%8C%D0%BD%D0%B8%D0%B9+%D0%BF%D1%80%D0%B8%D1%80%D0%BE%D0%B4%D0%BD%D0%B8%D0%B9+%D0%BF%D0%B0%D1%80%D0%BA%22+when:1d&hl=uk&gl=UA&ceid=UA:uk"),
    "nat_zap": ("Заповідники", "https://news.google.com/rss/search?q=%D0%B7%D0%B0%D0%BF%D0%BE%D0%B2%D1%96%D0%B4%D0%BD%D0%B8%D0%BA+when:1d&hl=uk&gl=UA&ceid=UA:uk"),
    "nat_bio": ("Біосферні заповідники", "https://news.google.com/rss/search?q=%22%D0%B1%D1%96%D0%BE%D1%81%D1%84%D0%B5%D1%80%D0%BD%D0%B8%D0%B9+%D0%B7%D0%B0%D0%BF%D0%BE%D0%B2%D1%96%D0%B4%D0%BD%D0%B8%D0%BA%22+when:1d&hl=uk&gl=UA&ceid=UA:uk"),
    "nat_nnp": ("Нацпарки", "https://news.google.com/rss/search?q=%D0%9D%D0%9F%D0%9F+%D0%BF%D0%B0%D1%80%D0%BA+when:1d&hl=uk&gl=UA&ceid=UA:uk"),
}
# назви НПП і заповідників (основи слів) — щоб підписати, про який саме
NATURE_NAMES = ["Азово-Сиваськ", "Біле озеро", "Бойківщин", "Бузький Гард", "Карпатськ", "Чарівна гавань", "Черемоськ", "Чорний Ліс",
                "Дермансько-Острозьк", "Деснянсько-Старогутськ", "Дністровський каньйон", "Дворічанськ", "Джарилгацьк", "Великий Луг",
                "Галицьк", "Гетьманськ", "Голосіївськ", "Святі Гори", "Гомільшанські ліси", "Гуцульщин", "Ічнянськ", "Ківерецьк",
                "Білобережжя Святослава", "Кам'янська Січ", "Кармелюкове Поділля", "Холодний Яр", "Хотинськ", "Кременецькі гори",
                "Кремінські ліси", "Куяльницьк", "Нижньодніпровськ", "Нижньодністровськ", "Нобельськ", "Північне Поділля",
                "Олешківські піски", "Подільські Товтри", "Приазовськ", "Прип'ять-Стохід", "Пуща Радзивила", "Пирятинськ",
                "Королівські Бескиди", "Шацьк", "Сколівські Бескиди", "Слобожанськ", "Синевир", "Синьогора", "Цуманська пуща",
                "Тузлівські лимани", "Ужанськ", "Верховинськ", "Вижницьк", "Яворівськ", "Зачарований край", "Залісся", "Меотид",
                "Мезинськ", "Нижньосульськ", "Аскані", "Чорноморськ", "Дунайськ", "Карадаг", "Канівськ", "Поліськ", "Рівненськ",
                "Древлянськ", "Черемськ", "Медобори", "Розточчя", "Горгани", "Єланецьк", "Михайлівська цілина", "Луганськ",
                "Український степов", "Дніпровсько-Орільськ", "Кримськ", "Мис Мартьян", "Чорнобильськ", "Казантипськ", "Опуцьк"]
SCI_WORLD = {"nature", "nclimate", "science", "lancet", "newscientist", "sciam"}
SCI_UA = set(UA_SCI_RSS) | {"nanc", "yt_nanc", "geo"}
# 📰 великі світові видання — лише за нашими темами (довкілля, клімат, енергетика, агро, здоров'я, тварини, космос, Україна)
MEDIA_RSS = {
    "bbc_env": ("BBC", "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml"),
    "bbc_world": ("BBC", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    "guardian_env": ("The Guardian", "https://www.theguardian.com/environment/rss"),
    "nyt_climate": ("The New York Times", "https://rss.nytimes.com/services/xml/rss/nyt/Climate.xml"),
    "dw": ("DW", "https://rss.dw.com/xml/rss-en-all"),
    "aljazeera": ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml"),
    "france24": ("France 24", "https://www.france24.com/en/rss"),
    "cnn": ("CNN", "http://rss.cnn.com/rss/edition_world.rss"),
    "reuters": ("Reuters", "https://news.google.com/rss/search?q=site%3Areuters.com+when%3A1d&hl=en&gl=US&ceid=US:en"),
    "ap": ("AP", "https://news.google.com/rss/search?q=site%3Aapnews.com+when%3A1d&hl=en&gl=US&ceid=US:en"),
    "politico_eu": ("Politico Europe", "https://www.politico.eu/feed/"),
    "scmp": ("South China Morning Post", "https://www.scmp.com/rss/91/feed"),
    # російських, іранських і китайських державних медіа не беремо (з китайських — лише SCMP)
}
MEDIA_TOPICS = (r"climat|environment|pollut|emission|carbon|energy|nuclear|power grid|oil|gas\b|renewable|solar|wind farm|"
                r"agricultur|farm|crop|grain|food|drought|flood|wildfire|heatwave|storm|earthquake|health|disease|outbreak|vaccine|"
                r"virus|animal|wildlife|species|forest|ocean|water|space|nasa|ukrain|kyiv|zaporizh|chornobyl")
# 🚀 космос: світові агентства й українська космічна програма
SPACE_WORLD = {
    "nasa": ("NASA", "https://www.nasa.gov/feed/"),
    "esa": ("ЄКА", "https://www.esa.int/rssfeed/Our_Activities/Space_News"),
    "jaxa": ("JAXA", "https://global.jaxa.jp/rss/press.rdf"),
    "isro": ("ISRO", "https://www.isro.gov.in/rss.xml"),
    "cnes": ("CNES", "https://cnes.fr/en/rss.xml"),
    "csa": ("Канадське космічне агентство", "https://www.asc-csa.gc.ca/eng/rss/news.xml"),
    "spacecom": ("Space.com", "https://www.space.com/feeds/all"),
}
SPACE_UA = {
    # сайт ДКА з простроченим сертифікатом — через пошук новин
    "nkau": ("ДКА України", "https://news.google.com/rss/search?q=site%3Ankau.gov.ua+when%3A7d&hl=uk&gl=UA&ceid=UA:uk"),
    "space_ua_news": ("Космос · Україна", "https://news.google.com/rss/search?q=%D0%BA%D0%BE%D1%81%D0%BC%D1%96%D1%87%D0%BD%D0%B0+%D0%BF%D1%80%D0%BE%D0%B3%D1%80%D0%B0%D0%BC%D0%B0+%D0%A3%D0%BA%D1%80%D0%B0%D1%97%D0%BD%D0%B8+OR+%D0%94%D0%B5%D1%80%D0%B6%D0%BA%D0%BE%D1%81%D0%BC%D0%BE%D1%81+OR+%D0%9A%D0%91+%D0%9F%D1%96%D0%B2%D0%B4%D0%B5%D0%BD%D0%BD%D0%B5+when:1d&hl=uk&gl=UA&ceid=UA:uk"),
}
WORLD_RSS.update(SPACE_WORLD)
WORLD_RSS.update(MEDIA_RSS)
WORLD_KEYS = set(WORLD_RSS) | {"usgs", "noaa", "s_unnews", "s_wmo", "s_unep", "s_ipcc", "s_ifaw", "s_peta"}
# Соцмережі відомств (зі сторінок їхніх сайтів). Facebook, Instagram, X, Threads, WhatsApp не дають читати без входу —
# потрібен Apify (APIFY_TOKEN) або RSSHub; поки що лише перелік для стану.
SOCIAL_ACCOUNTS = {
    "МОЗ": ["x:MoH_Ukraine"], "Мінекономіки": ["fb:mineconomdev", "x:MINECONOMDEV"],
    "Міндовкілля": ["fb:EnvironmentalofUkraine", "x:mindovkillya"],
    "Офіс Президента": ["fb:president.gov.ua", "x:APUkraine", "ig:op_ukraine"],
    "Верховна Рада": ["fb:verkhovna.rada.ukraine", "x:verkhovna_rada", "ig:verkhovna_rada_of_ukraine", "wa:0029VbBv9UU2Jl8GSdkZku0E"],
    "Мінрозвитку": ["fb:Ministry.for.infrastructure", "x:MinForUAInfra", "ig:mininfra.ua", "wa:0029VapjxCf4NViry5Apvy3v"],
    "НАНЦ": ["fb:AntarcticCenter", "ig:antarcticcenterua", "x:nasc_ua"],
    "Держгеонадра": ["fb:geonadra"], "Держекоінспекція": ["fb:deiukr"],
    "Комітет з енергетики": ["fb:EnergyCommitteeUA"], "Аграрний комітет": ["fb:agro.vru"], "Комітет зі здоров'я": ["fb:committeehealth"],
    # міжнародні, чиї сайти не відкриваються з сервера
    "ЮНЕП": ["x:UNEP"], "ВМО": ["x:WMO"], "МГЕЗК": ["x:IPCC_CH"], "ООН · клімат": ["x:UNClimateChange"], "PETA": ["x:peta"],
    "IFAW": ["x:action4ifaw"], "ВООЗ": ["x:WHO"], "НСЗУ": ["fb:nszu.gov.ua"], "Мінагро": ["fb:minagro.gov.ua"],
}

# 📘📸𝕏 Соцмережі читає Apify (APIFY_TOKEN уже є в Railway): раз на 6 год, по кілька останніх дописів з акаунта.
APIFY_ACTORS = {
    "fb": ("apify~facebook-posts-scraper", lambda xs: {"startUrls": [{"url": f"https://www.facebook.com/{x}"} for x in xs], "resultsLimit": 3 * len(xs)}),
    "ig": ("apify~instagram-post-scraper", lambda xs: {"username": xs, "resultsLimit": 3}),
    "x": ("apidojo~tweet-scraper", lambda xs: {"twitterHandles": xs, "maxItems": 5 * len(xs), "sort": "Latest"}),
}
SOCIAL_EVERY = 6 * 3600


async def apify_balance() -> str:
    """💰 Скільки витрачено в Apify цього місяця і скільки ще можна (ключ не показуємо)."""
    import os
    tok = os.environ.get("APIFY_TOKEN", "")
    if not tok or os.environ.get("PYTEST_CURRENT_TEST"):
        return ""
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get("https://api.apify.com/v2/users/me/limits", params={"token": tok})
        d = (r.json() or {}).get("data") or {}
        used = float((d.get("current") or {}).get("monthlyUsageUsd") or 0)
        cap = float((d.get("limits") or {}).get("maxMonthlyUsageUsd") or 0)
        end = ((d.get("monthlyUsageCycle") or {}).get("endAt") or "")[:10]
        on = os.environ.get("OFFICIAL_APIFY") == "1"
        return (f"💰 Apify цього місяця: витрачено <b>${used:.2f}</b>" + (f" з ${cap:.2f}, лишилось <b>${max(cap - used, 0):.2f}</b>" if cap else "")
                + (f" (оновиться {end[8:10]}.{end[5:7]})" if end else "") + "\n"
                + ("Соцмережі через Apify: увімкнено." if on else "Соцмережі через Apify: вимкнено, гроші не витрачаються."))
    except Exception as exc:  # noqa: BLE001
        log.info("Apify баланс: %s", exc)
        return "💰 Apify: не вдалося дізнатися баланс."


def _owner_of(item: dict, net: str, handles: dict) -> str:
    blob = " ".join(str(item.get(k) or "") for k in ("url", "postUrl", "pageUrl", "facebookUrl", "inputUrl", "ownerUsername", "username",
                                                      "twitterUrl")).lower()
    a = item.get("author") or {}
    if isinstance(a, dict):
        blob += " " + str(a.get("userName") or a.get("username") or "").lower()
    for h, name in handles.items():
        if h.lower() in blob:
            return name
    return ""


def parse_apify(items: list, net: str, handles: dict, now: float | None = None) -> list[dict]:
    """Результати Apify (будь-якого з акторів) → дописи за 24 год: {src, text, at, url}."""
    now = now or time.time()
    out = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        text = str(it.get("text") or it.get("caption") or it.get("postText") or it.get("fullText") or it.get("full_text") or "").strip()
        url = str(it.get("url") or it.get("postUrl") or it.get("permalink") or it.get("twitterUrl") or "")
        when = it.get("time") or it.get("timestamp") or it.get("createdAt") or it.get("date") or it.get("publishedAt")
        at = float(when) / (1000 if isinstance(when, (int, float)) and when > 1e12 else 1) if isinstance(when, (int, float)) else W._ts(when)
        if not at and isinstance(when, str):
            try:
                import email.utils
                at = email.utils.parsedate_to_datetime(when).timestamp()
            except Exception:  # noqa: BLE001
                at = 0
        name = _owner_of(it, net, handles)
        if text and url and name and at and now - at <= 24 * 3600:
            out.append({"src": name, "key": f"soc_{net}", "text": text, "at": at, "url": url})
    return out


async def refresh_social(c, now: float | None = None) -> list[dict]:
    """Facebook, Instagram, X відомств і організацій — через Apify, не частіше ніж раз на 6 год (інакше кешоване)."""
    import os
    tok = os.environ.get("APIFY_TOKEN", "")
    # 💸 Витрати Apify — лише за згодою власника (журнал, «Дозволи»): без OFFICIAL_APIFY=1 соцмережі через Apify не читаємо
    if not tok or os.environ.get("OFFICIAL_APIFY") != "1":
        return []
    if time.time() - _STATE.get("social_t", 0) < SOCIAL_EVERY:
        return list(_STATE.get("social") or [])
    now = now or time.time()
    by: dict = {}
    for name, accs in SOCIAL_ACCOUNTS.items():
        for a in accs:
            net, _c, h = a.partition(":")
            if net in APIFY_ACTORS:
                by.setdefault(net, {})[h] = name
    got = []
    for net, handles in by.items():
        actor, mk = APIFY_ACTORS[net]
        try:
            r = await c.post(f"https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-items", params={"token": tok, "timeout": 240},
                             json=mk(list(handles)), timeout=httpx.Timeout(300, connect=10))
            if r.status_code in (200, 201):
                got += parse_apify(r.json(), net, handles, now)
                _STATE.setdefault("soc_ok", {})[net] = len(handles)
            else:
                log.info("офіційні: Apify %s: %s %s", net, r.status_code, r.text[:200])
        except Exception as exc:  # noqa: BLE001
            log.info("офіційні: Apify %s: %s", net, exc)
    _STATE.update(social_t=time.time(), social=got)
    return got


def parse_web(page: str, base: str, now: float | None = None, topic_rx: str | None = None) -> list[dict]:
    """Будь-яка сторінка новин: посилання з заголовком (25+ знаків) і датою поруч → дописи за 24 год."""
    now = now or time.time()
    host = re.match(r"https?://[^/]+", base).group(0)
    out, seen = [], set()
    for m in re.finditer(r'<a[^>]+href="([^"#]+)"[^>]*>(.*?)</a>', page or "", re.S):
        href = html.unescape(m.group(1))
        url = href if href.startswith("http") else host + (href if href.startswith("/") else "/" + href)
        if not url.startswith(host) or url in seen or url.rstrip("/") == base.rstrip("/"):
            continue
        title = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m.group(2)))).strip()
        if len(title) < 25 or len(title) > 400:
            continue
        after = re.sub(r"<[^>]+>", " ", page[m.end(): m.end() + 700])
        before = re.sub(r"<[^>]+>", " ", page[max(0, m.start() - 500): m.start()])
        at = _kmu_date(after, now) or _kmu_date(before, now, last=True)
        if not at or now - at > 24 * 3600 or at > now + 3600:
            continue
        if topic_rx and not re.search(topic_rx, title.lower()):
            continue
        seen.add(url)
        out.append({"text": title, "at": at, "url": url})
    return out


async def wayback(c, url: str) -> str:
    """Останній знімок сторінки у світовому архіві (archive.org), посилання — назад на оригінальний сайт."""
    try:
        r = await c.get("https://archive.org/wayback/available", params={"url": url})
        snap = ((r.json() or {}).get("archived_snapshots") or {}).get("closest") or {}
        if not snap.get("available") or not snap.get("url"):
            return ""
        r2 = await c.get(snap["url"].replace("http://", "https://", 1))
        if r2.status_code != 200:
            return ""
        return re.sub(r"(?:https?://web\.archive\.org)?/web/\d+(?:[a-z_]+)?/", "", r2.text)  # прибрати архівні префікси з посилань
    except Exception as exc:  # noqa: BLE001
        log.info("офіційні: архів %s: %s", url, exc)
        return ""


# 🔎 сайти, які не віддають сторінок серверу, — через пошук новин (заголовки й частини текстів за добу)
SEARCH_SITES = {
    "s_nszu": ("НСЗУ", "nszu.gov.ua"), "s_minagro": ("Мінагро", "minagro.gov.ua"), "s_dsns": ("ДСНС", "dsns.gov.ua"),
    "s_unnews": ("ООН · новини", "news.un.org"), "s_wmo": ("ВМО", "wmo.int"), "s_unep": ("ЮНЕП", "unep.org"),
    "s_ipcc": ("МГЕЗК", "ipcc.ch"), "s_ifaw": ("IFAW", "ifaw.org"), "s_peta": ("PETA", "peta.org"),
}
WORLD_SEARCH = {"s_unnews", "s_wmo", "s_unep", "s_ipcc", "s_ifaw", "s_peta"}


USGS_QUAKES = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_day.geojson"
SWPC_ALERTS = "https://services.swpc.noaa.gov/products/alerts.json"
NOAA_NEWS = "https://www.noaa.gov/news-releases/rss.xml"


def parse_quakes(data: dict, now: float | None = None) -> list[dict]:
    """🌋 USGS: землетруси за добу — у світі від 5,5, біля України (44–53° пн. ш., 22–41° сх. д.) — від 2,5."""
    now = now or time.time()
    out = []
    for f in (data or {}).get("features") or []:
        pr, geo = f.get("properties") or {}, (f.get("geometry") or {}).get("coordinates") or [0, 0]
        mag, at = pr.get("mag") or 0, (pr.get("time") or 0) / 1000
        lon, lat = geo[0], geo[1]
        near = 44 <= lat <= 53 and 22 <= lon <= 41
        if now - at > 86400 or not (mag >= 5.5 or (near and mag >= 2.5)):
            continue
        out.append({"src": "USGS", "key": "usgs_ua" if near else "usgs", "text": f"Землетрус M{mag:.1f}: {pr.get('place') or ''}",
                    "at": at, "url": pr.get("url") or "https://earthquake.usgs.gov/", "uk": f"🌋 Землетрус M{mag:.1f} · {pr.get('place') or ''}"})
    return out


def parse_swpc(items: list, now: float | None = None) -> list[dict]:
    """🧲 NOAA SWPC: попередження про магнітні бурі за добу (G1–G5, K-індекс)."""
    now = now or time.time()
    out = []
    for it in items or []:
        msg = str(it.get("message") or "")
        at = W._ts(str(it.get("issue_datetime") or "").replace(" ", "T") + "+00:00")
        m = re.search(r"(?:WARNING|ALERT|WATCH): Geomagnetic K-index of (\d)|Geomagnetic Storm Category (G\d)", msg)
        if not m or not at or now - at > 86400:
            continue
        lvl = m.group(1) and f"K{m.group(1)}" or m.group(2)
        out.append({"src": "NOAA", "key": "swpc", "text": f"Geomagnetic storm {lvl}", "uk": f"🧲 Магнітна буря {lvl} (NOAA)",
                    "at": at, "url": "https://www.swpc.noaa.gov/"})
    return out[:2]


def gnews_site(domain: str, lang: str = "uk") -> str:
    q = f"site:{domain} when:1d"
    hl, gl = ("uk", "UA") if lang == "uk" else ("en", "US")
    return f"https://news.google.com/rss/search?q={q.replace(' ', '+').replace(':', '%3A')}&hl={hl}&gl={gl}&ceid={gl}:{hl}"


def parse_rss(xml: str, now: float | None = None) -> list[dict]:
    """RSS → дописи за 24 год: {text, at, url}."""
    import email.utils
    now = now or time.time()
    out = []
    for m in re.finditer(r"<(item|entry)>(.*?)</\1>", xml or "", re.S):
        body = m.group(2)
        t = re.search(r"<title[^>]*>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", body, re.S)
        ln = re.search(r"<link>(.*?)</link>", body, re.S) or re.search(r'<link[^>]+href="([^"]+)"', body)
        pd = re.search(r"<pubDate>(.*?)</pubDate>", body, re.S)
        pub = re.search(r"<published>(.*?)</published>", body, re.S)
        try:
            at = email.utils.parsedate_to_datetime(pd.group(1).strip()).timestamp() if pd else (W._ts(pub.group(1).strip()) if pub else 0)
        except Exception:  # noqa: BLE001
            at = 0
        if t and at and now - at <= 24 * 3600:
            out.append({"text": html.unescape(t.group(1).strip()), "at": at, "url": (ln.group(1).strip() if ln else "")})
    return out


def refresh_bg(ask=None):
    """Оновити у фоні, якщо дані старші за 30 хв (зведення відкривається одразу, не чекаючи 17 джерел)."""
    import os
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    t = _STATE.get("task")
    if time.time() - _STATE["t"] < 1800 or (t and not t.done()):
        return
    try:
        _STATE["task"] = asyncio.get_running_loop().create_task(refresh(ask=ask))
    except RuntimeError:
        pass


def is_weather(text: str, key: str = "") -> bool:
    low = (text or "").lower()
    return key == "dsns" and "рів" in low and "небезпечн" in low


def is_warning(text: str, key: str = "") -> bool:
    """За заголовком (першими рядками), а не за всім текстом: «бронювання працівників» з довгим текстом про відключення — не попередження."""
    if key in ("dsns", "dei", "usgs_ua", "swpc"):  # ДСНС, Держекоінспекція, землетрус біля України, магнітна буря — попередження
        return True
    head = (text or "").lower()[:220]
    return bool(re.search(WARN_RX, head))


def first_line(text: str, n=160) -> str:
    t = re.sub(r"\s+", " ", (text or "").strip().split("\n")[0])
    t = re.sub(r"#(\w+)", r"\1", t)  # без хештегів: «#Черкащина : у Каневі» → «Черкащина: у Каневі»
    t = re.sub(r"\s+([:,.;!?])", r"\1", t).strip(" ·:-—")
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def nature_label(p: dict) -> None:
    """🌲 Новина з пошуку: підпис — назва парку чи заповідника й видання («НПП Синевир · Суспільне»)."""
    t = p["text"]
    m = re.search(r"\s+[-–]\s+([^-–]{2,60})$", t)  # Google News: «Заголовок - Видання»
    outlet = m.group(1).strip() if m else ""
    if m:
        p["text"] = t[: m.start()].strip()
    low = p["text"].lower()
    park = next((n for n in NATURE_NAMES if n.lower() in low), "")
    p["src"] = " · ".join(x for x in (park, outlet) if x) or p["src"]
    p["nature"] = park


def split(posts: list[dict], with_world: bool = False):
    """→ (попередження, офіційне[, світ]), без повторів одного й того самого тексту з різних каналів."""
    seen, warn, off, world, sci_u, sci_w, nat, sp_u, sp_w, media, stems_seen = set(), [], [], [], [], [], [], [], [], [], []
    for p in posts:
        k = re.sub(r"\W+", " ", first_line(p["text"], 80).lower())[:60]
        st = {w[:6] for w in re.findall(r"\w{4,}", first_line(p["text"], 200).lower())}
        if k in seen or any(st and len(st & o) >= max(3, 0.6 * min(len(st), len(o))) for o in stems_seen):
            continue  # той самий допис із каналу й сайту — один раз
        seen.add(k)
        stems_seen.append(st)
        if is_weather(p["text"], p["key"]):
            continue  # погодні попередження — лише в прогнозі погоди
        if p["key"] in MEDIA_RSS:
            media.append(p)  # 📰 світові медіа
        elif p["key"] in SPACE_WORLD:
            sp_w.append(p)  # 🚀 світові космічні агентства
        elif p["key"] in SPACE_UA:
            sp_u.append(p)  # 🚀 українська космічна програма
        elif p["key"] in NATURE_RSS:
            nat.append(p)  # 🌲 заповідники й нацпарки
        elif p["key"] in SCI_WORLD:
            sci_w.append(p)  # 🔬 іноземна наука
        elif p["key"] in WORLD_KEYS or p.get("world"):
            world.append(p)  # 🌍 міжнародне — окремо, паралельно з українським (⚠️ — значком у рядку)
        elif p["key"] in SCI_UA:
            sci_u.append(p)  # 🔬 українська наука
        elif is_warning(p["text"], p["key"]):
            warn.append(p)
        else:
            off.append(p)
    if with_world == "all":
        return {"alerts": warn, "official": off, "world": world, "sci_ua": sci_u, "sci_world": sci_w, "nature": nat, "space_ua": sp_u, "space_world": sp_w, "media": media}
    return (warn, off + sci_u + nat + sp_u, world + sci_w + sp_w + media) if with_world else (warn, off + world + sci_u + sci_w + nat + sp_u + sp_w + media)


SOCIAL = [("t.me/", "✈️"), ("telegram.", "✈️"), ("facebook.com", "📘"), ("fb.com", "📘"), ("instagram.com", "📸"),
          ("youtube.com", "▶️"), ("youtu.be", "▶️"), ("x.com/", "𝕏"), ("twitter.com", "𝕏"), ("tiktok.com", "🎵"), ("threads.net", "🧵")]


def source_link(p: dict, esc=html.escape) -> str:
    """Назва джерела посиланням (не слово «джерело»): соцмережа — з її значком («✈️ ДСНС»), сайт — коротко («kmu.gov.ua · МОЗ»)."""
    url = p.get("url") or ""
    icon = next((ic for k, ic in SOCIAL if k in url), "")
    name = p.get("src") or ""
    if not icon and p.get("key") in ("kmu_web",):
        name = f"{name} · kmu.gov.ua" if name and name != "Уряд" else "kmu.gov.ua"
    label = f"{icon} {name}".strip()
    return f'<a href="{esc(url)}">{esc(label)}</a>' if url else esc(label)


# 🏳️ країна видання — прапорцем біля перекладеного заголовка (міжнародні організації: ООН 🇺🇳, ЄС 🇪🇺, інші 🌐)
OUTLET_FLAG = {
    "bbc_env": "🇬🇧", "bbc_world": "🇬🇧", "guardian_env": "🇬🇧", "reuters": "🇬🇧", "carbonbrief": "🇬🇧", "nature": "🇬🇧", "nclimate": "🇬🇧",
    "lancet": "🇬🇧", "newscientist": "🇬🇧", "nyt_climate": "🇺🇸", "cnn": "🇺🇸", "ap": "🇺🇸", "nasa": "🇺🇸", "spacecom": "🇺🇸",
    "science": "🇺🇸", "sciam": "🇺🇸", "peta": "🇺🇸", "s_peta": "🇺🇸", "ifaw": "🇺🇸", "s_ifaw": "🇺🇸", "mongabay": "🇺🇸", "usgs": "🇺🇸",
    "noaa": "🇺🇸", "dw": "🇩🇪", "france24": "🇫🇷", "cnes": "🇫🇷", "euronews_green": "🇫🇷", "aljazeera": "🇶🇦", "politico_eu": "🇧🇪",
    "scmp": "🇭🇰", "jaxa": "🇯🇵", "isro": "🇮🇳", "csa": "🇨🇦", "greenpeace": "🇳🇱", "irena": "🇦🇪", "iucn": "🇨🇭",
    "who": "🇺🇳", "un_climate": "🇺🇳", "unep": "🇺🇳", "wmo": "🇺🇳", "ipcc": "🇺🇳", "fao": "🇺🇳", "iaea": "🇺🇳",
    "s_unnews": "🇺🇳", "s_wmo": "🇺🇳", "s_unep": "🇺🇳", "s_ipcc": "🇺🇳",
    "esa": "🇪🇺", "c3s": "🇪🇺", "ecdc": "🇪🇺", "efsa": "🇪🇺", "eea": "🇪🇺", "iea": "🌐",
}
_CYR = re.compile(r"[а-яіїєґ]", re.I)


def is_foreign(p: dict) -> bool:
    """Іноземне — з міжнародного джерела або заголовок без кирилиці."""
    return p.get("key") in WORLD_KEYS or not _CYR.search(first_line(p.get("text") or "", 120))


def flag_of(p: dict) -> str:
    return OUTLET_FLAG.get(p.get("key"), "🌐")


async def translate(ask, posts: list[dict]) -> None:
    """🌍 Іноземні заголовки — одразу українською. Партіями по 25, з кешем (той самий заголовок не перекладаємо вдруге).
    Приймаємо лише переклад з кирилицею — інакше лишаємо оригінал (нічого не вигадуємо)."""
    cache = _STATE.setdefault("tr", {})
    todo = []
    for p in posts:
        if not is_foreign(p) or (p.get("uk") and _CYR.search(p["uk"])):
            continue
        k = first_line(p["text"], 180)
        if cache.get(k):
            p["uk"] = cache[k]
        else:
            todo.append(p)
    if not ask:
        return
    for b in range(0, min(len(todo), 100), 25):
        part = todo[b:b + 25]
        src = "\n".join(f"{i}. {first_line(p['text'], 180)}" for i, p in enumerate(part, 1))
        try:
            text, _m = await ask("Переклади заголовки новин українською — точно, коротко, без пояснень і без лапок. "
                                 "Власні назви — як прийнято в українських медіа. Поверни ЛИШЕ рядки «номер. переклад»:\n\n" + src,
                                 label="🌍 Переклад заголовків")
        except Exception as exc:  # noqa: BLE001
            log.info("офіційні: переклад: %s", exc)
            return
        for ln in (text or "").splitlines():
            m = re.match(r"\s*(\d+)[.)]\s*(.+)", ln)
            if m and 1 <= int(m.group(1)) <= len(part) and _CYR.search(m.group(2)):
                p = part[int(m.group(1)) - 1]
                p["uk"] = m.group(2).strip().strip('"«»')[:200]
                cache[first_line(p["text"], 180)] = p["uk"]
    if len(cache) > 3000:
        for k in list(cache)[:-2000]:
            cache.pop(k, None)


def lines(items: list[dict], esc=html.escape, cap=None) -> list[str]:
    out = []
    for p in items[:cap]:
        txt = p.get("uk") or p["text"]  # 🌍 англійське — перекладом українською
        ics = " ".join(W.icons_of(txt)[:2])
        if p.get("key") in WORLD_KEYS and is_warning(p["text"], p["key"]):
            ics = ("⚠️ " + ics).strip()
        when = dt.datetime.fromtimestamp(p["at"], dt.timezone(dt.timedelta(hours=2))).strftime("%H:%M") if p.get("at") else ""
        marks = ""
        if p.get("about_ua"):
            marks += " 🇺🇦"  # міжнародне — про Україну
        if p.get("abroad"):
            marks += f" 🌍 {esc(p['abroad'])}"  # українське — про інші країни
        if p.get("same"):
            marks += " 🔗 " + esc(", ".join(p["same"][:3]))  # на ту ж тему — в іншому розділі
        flag = (flag_of(p) + " ") if is_foreign(p) and p.get("uk") else ""  # 🏳️ перекладено — прапорець країни видання
        out.append(f"{ics + ' ' if ics else '• '}{flag}{esc(first_line(txt))}{marks}" + (f" · {when}" if when else "") + " · " + source_link(p, esc))
    return out


async def enrich(ask, posts: list[dict]) -> None:
    """Один запит до ШІ на оновлення: переклад міжнародних заголовків; хто про Україну; які українські — про інші країни;
    і які теми збігаються між українським і міжнародним (позначки 🔗 в обох розділах). Нічого не вигадує — лише позначки."""
    if not ask or not posts:
        return
    ua = [p for p in posts if p["key"] not in WORLD_KEYS][:60]
    wo = [p for p in posts if p["key"] in WORLD_KEYS][:80]
    if not wo and not ua:
        return
    src = ("УКРАЇНСЬКІ:\n" + "\n".join(f"U{i}. {first_line(p['text'], 180)}" for i, p in enumerate(ua, 1))
           + "\n\nМІЖНАРОДНІ:\n" + "\n".join(f"W{i}. {first_line(p['text'], 180)}" for i, p in enumerate(wo, 1)))
    prompt = ("Нижче заголовки українських і міжнародних джерел за добу. Поверни рядки ЛИШЕ такого вигляду, без іншого тексту:\n"
              "W<номер> | <переклад заголовка українською, до 160 знаків> | <UA, якщо про Україну, інакше -> | <номери U на ту саму тему через кому або ->\n"
              "U<номер> | <країна чи країни, крім України, про які йдеться, або -> | <номери W на ту саму тему через кому або ->\n"
              "Для КОЖНОГО W. Для U — лише ті, де є інша країна або спільна тема з W. Тема «та сама» — лише якщо це одна подія чи одне питання.\n\n" + src)
    try:
        text, _m = await ask(prompt, label="🌍 Світ і Україна")
    except Exception as exc:  # noqa: BLE001
        log.info("офіційні: переклад і звʼязки: %s", exc)
        return
    for ln in (text or "").splitlines():
        parts = [x.strip() for x in ln.split("|")]
        m = re.match(r"([WU])(\d+)", parts[0] if parts else "")
        if not m:
            continue
        kind, i = m.group(1), int(m.group(2)) - 1
        nums = lambda x: [int(n) - 1 for n in re.findall(r"\d+", x or "")]  # noqa: E731
        if kind == "W" and 0 <= i < len(wo) and len(parts) >= 4:
            p = wo[i]
            if parts[1] and parts[1] != "-" and _CYR.search(parts[1]) and not p.get("uk"):
                p["uk"] = parts[1][:200]
            p["about_ua"] = parts[2].upper().startswith("UA")
            for j in nums(parts[3]):
                if 0 <= j < len(ua):
                    p.setdefault("same", []).append(ua[j]["src"])
                    ua[j].setdefault("same", []).append(p["src"])
        elif kind == "U" and 0 <= i < len(ua) and len(parts) >= 3:
            if parts[1] and parts[1] != "-":
                ua[i]["abroad"] = parts[1][:40]
            for j in nums(parts[2]):
                if 0 <= j < len(wo):
                    ua[i].setdefault("same", []).append(wo[j]["src"])
                    wo[j].setdefault("same", []).append(ua[i]["src"])
    for p in posts:  # без повторів у позначках
        if p.get("same"):
            p["same"] = list(dict.fromkeys(p["same"]))


def cached():
    return list(_STATE.get("posts") or [])


def status_text(esc=html.escape) -> str:
    h = _STATE.get("handles") or {}
    fresh = bool(_STATE.get("t"))
    rows = [] if fresh else ["⏳ Бот щойно перезапустився — перше читання джерел триває 2–3 хв. Відкрийте цей екран трохи згодом.", ""]
    for key, name, _c, _w in SOURCES:
        rows.append(f"{'✅' if h.get(key) else '❔'} {esc(name)}" + (f" · @{esc(h[key])}" if h.get(key) else (" · канал не знайдено" if fresh else " · ще не перевірено")))
    rows.append(f"{'✅' if h.get('dei') else '❔'} Держекоінспекція · dei.gov.ua")
    rows.append(f"{'✅' if h.get('kmu_web') else '❔'} Урядовий портал · kmu.gov.ua")
    for key, (name, url) in list(WORLD_RSS.items()) + list(UA_SCI_RSS.items()):
        rows.append(f"{'✅' if h.get(key) else '❔'} {'🔬' if key in SCI_WORLD or key in UA_SCI_RSS else '🌍'} {esc(name)} · {esc(url.split('/')[2])}")
    for key, name, url, _rx in WEB:
        rows.append(f"{'✅' if h.get(key) else '❔'} {esc(name)} · {esc(url.split('/')[2])}")
    ok = _STATE.get("soc_ok") or {}
    for net, icon in (("fb", "📘 Facebook"), ("ig", "📸 Instagram"), ("x", "𝕏 X")):
        rows.append(f"{'✅' if ok.get(net) else '⏸'} {icon} відомств і організацій · через Apify, раз на 6 год"
                    + ("" if ok.get(net) else " · вимкнено, доки ви не дозволите витрати Apify"))
    rows.append("❔ WhatsApp-канали й Threads · без входу їх прочитати не можна")
    return "\n".join(rows)


def newsroom_text() -> str:
    """Ті самі канали — як список джерел Новинарні («@канал | назва»)."""
    h = _STATE.get("handles") or {}
    out = []
    for key, name, cands, _w in SOURCES:
        handle = h.get(key) or (cands[0] if len(cands) == 1 else "")
        if handle and key != "greenpost":  # свій канал — у «🏠 Наші ресурси», не як джерело
            out.append(f"@{handle} | {name}")
    return "\n".join(out)


_state_load()
