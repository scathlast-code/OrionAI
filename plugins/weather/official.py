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
    ("minrozv", "Мінрозвитку", ["MinInfraUA", "minregionua"], "Мін"),
    ("ukrenergo", "Укренерго", ["Ukrenergo"], "Укренерго"),
    ("naftogaz", "Нафтогаз", ["naftogaz", "NaftogazUA", "naftogazofficial"], "Нафтогаз"),
    ("nerc", "НКРЕКП", ["nerc_ua", "nkrekp", "NKREKP_gov"], "НКРЕКП"),
    ("nazk", "НАЗК", ["NAZK_gov", "nazk_gov_ua", "nazkgov"], "НАЗК"),
    ("nanc", "НАНЦ", ["vernadsky_antarctica", "antarcticcenterua"], "ernad"),
    ("geo", "Держгеонадра", ["geo_gov_ua", "derzhgeonadra", "Derzhgeonadra", "geonadra"], "надр"),
    ("kmu", "Уряд", ["KabminUA_official", "kabmin_ua_official", "KabminUA"], "Кабінет"),
    ("op", "Офіс Президента", ["OP_UA"], "Офіс Президента"),
    ("vru", "Верховна Рада", ["verkhovnaradaukrainy"], "Рада"),
    ("greenpost", "GreenPost", ["greenpostua"], "Green"),
    ("kom_energy", "Комітет з енергетики", ["EnergyCommittee"], "нерг"),
    ("kom_health", "Комітет зі здоров'я", ["komzn"], "здоров"),
]
# Профільні комітети Ради (довкілля, енергетика, агро, здоров'я): окремих публічних каналів не знайдено —
# їхні рішення публікує канал Верховної Ради; свій канал комітету можна додати в «🏛 Офіційні джерела».
# сайти на WordPress мають RSS — читаємо його, якщо каналу немає (або додатково)
RSS = {"geo": "https://www.geo.gov.ua/feed/", "nanc": "https://uac.gov.ua/feed/"}
WARN_RX = (r"попереджа|попереджен|увага|небезпе|обмежен|відключен|графік\w* (?:відключ|подач)|заборон|евакуац|епідем|спалах|"
           r"отруєн|забрудн|тривог|надзвичайн|аварі|кип'ят|карантин|пожеж|викид|розлив|ботулізм|кір\b|грип|холер|радіац|"
           r"\bwarning|\balert|emergency|outbreak|radiation|nuclear safety|heatwave|wildfire|flood")

_STATE: dict = {"t": 0.0, "posts": [], "handles": {}, "task": None}


def _title_ok(page_title: str, word: str) -> bool:
    return word.lower()[:6] in (page_title or "").lower()


async def _read(c, handle):
    from plugins.newsroom.collectors import parse_preview
    r = await c.get(f"https://t.me/s/{handle}")
    if r.status_code != 200 or "tgme_widget_message" not in r.text:
        return "", []
    return parse_preview(r.text)


async def refresh(now: float | None = None) -> list[dict]:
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
                    if ps and _title_ok(title, word):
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
                try:
                    r = await c.get(url)
                    if r.status_code != 200:
                        return
                    got = parse_web(r.text, url, now, rx)
                    handles[key] = url.split("/")[2]
                    posts.extend({"src": name, "key": key, **it} for it in got)
                except Exception as exc:  # noqa: BLE001
                    log.info("офіційні: %s: %s", url, exc)
        await asyncio.gather(*(web(*w) for w in WEB))
        for key, (name, url) in list(RSS_EXTRA.items()) + list(WORLD_RSS.items()):
            try:
                r = await c.get(url)
                if r.status_code == 200 and ("<rss" in r.text[:1000] or "<feed" in r.text[:1000]):
                    handles[key] = url.split("/")[2]
                    posts.extend({"src": name, "key": key, **it} for it in parse_rss(r.text, now))
            except Exception as exc:  # noqa: BLE001
                log.info("офіційні: RSS %s: %s", url, exc)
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
    posts.sort(key=lambda p: -p["at"])
    _STATE.update(t=time.time(), posts=posts, handles=handles)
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
    "gp_rss": ("GreenPost", "https://greenpost.ua/rssfeed/rss.xml"),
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
}
WORLD_KEYS = set(WORLD_RSS)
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
    if not tok:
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


def refresh_bg():
    """Оновити у фоні, якщо дані старші за 30 хв (зведення відкривається одразу, не чекаючи 17 джерел)."""
    import os
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    t = _STATE.get("task")
    if time.time() - _STATE["t"] < 1800 or (t and not t.done()):
        return
    try:
        _STATE["task"] = asyncio.get_running_loop().create_task(refresh())
    except RuntimeError:
        pass


def is_weather(text: str, key: str = "") -> bool:
    low = (text or "").lower()
    return key == "dsns" and "рів" in low and "небезпечн" in low


def is_warning(text: str, key: str = "") -> bool:
    """За заголовком (першими рядками), а не за всім текстом: «бронювання працівників» з довгим текстом про відключення — не попередження."""
    if key in ("dsns", "dei"):  # ДСНС і Держекоінспекція — пожежі, аварії, забруднення: усе це попередження
        return True
    head = (text or "").lower()[:220]
    return bool(re.search(WARN_RX, head))


def first_line(text: str, n=160) -> str:
    t = re.sub(r"\s+", " ", (text or "").strip().split("\n")[0])
    t = re.sub(r"#(\w+)", r"\1", t)  # без хештегів: «#Черкащина : у Каневі» → «Черкащина: у Каневі»
    t = re.sub(r"\s+([:,.;!?])", r"\1", t).strip(" ·:-—")
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def split(posts: list[dict], with_world: bool = False):
    """→ (попередження, офіційне[, світ]), без повторів одного й того самого тексту з різних каналів."""
    seen, warn, off, world, stems_seen = set(), [], [], [], []
    for p in posts:
        k = re.sub(r"\W+", " ", first_line(p["text"], 80).lower())[:60]
        st = {w[:6] for w in re.findall(r"\w{4,}", first_line(p["text"], 200).lower())}
        if k in seen or any(st and len(st & o) >= max(3, 0.6 * min(len(st), len(o))) for o in stems_seen):
            continue  # той самий допис із каналу й сайту — один раз
        seen.add(k)
        stems_seen.append(st)
        if is_weather(p["text"], p["key"]):
            continue  # погодні попередження — лише в прогнозі погоди
        if is_warning(p["text"], p["key"]):
            warn.append(p)
        elif p["key"] in WORLD_KEYS:
            world.append(p)
        else:
            off.append(p)
    return (warn, off, world) if with_world else (warn, off + world)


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


def lines(items: list[dict], esc=html.escape, cap=None) -> list[str]:
    out = []
    for p in items[:cap]:
        ics = " ".join(W.icons_of(p["text"])[:2])
        when = dt.datetime.fromtimestamp(p["at"], dt.timezone(dt.timedelta(hours=2))).strftime("%H:%M") if p.get("at") else ""
        out.append(f"{ics + ' ' if ics else '• '}{esc(first_line(p['text']))}" + (f" · {when}" if when else "") + " · " + source_link(p, esc))
    return out


def cached():
    return list(_STATE.get("posts") or [])


def status_text(esc=html.escape) -> str:
    h = _STATE.get("handles") or {}
    rows = []
    for key, name, _c, _w in SOURCES:
        rows.append(f"{'✅' if h.get(key) else '❔'} {esc(name)}" + (f" · @{esc(h[key])}" if h.get(key) else " · канал не знайдено"))
    rows.append(f"{'✅' if h.get('dei') else '❔'} Держекоінспекція · dei.gov.ua")
    rows.append(f"{'✅' if h.get('kmu_web') else '❔'} Урядовий портал · kmu.gov.ua")
    for key, (name, url) in WORLD_RSS.items():
        rows.append(f"{'✅' if h.get(key) else '❔'} 🌍 {esc(name)} · {esc(url.split('/')[2])}")
    for key, name, url, _rx in WEB:
        rows.append(f"{'✅' if h.get(key) else '❔'} {esc(name)} · {esc(url.split('/')[2])}")
    ok = _STATE.get("soc_ok") or {}
    for net, icon in (("fb", "📘 Facebook"), ("ig", "📸 Instagram"), ("x", "𝕏 X")):
        rows.append(f"{'✅' if ok.get(net) else '❔'} {icon} відомств і організацій · через Apify, раз на 6 год")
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
