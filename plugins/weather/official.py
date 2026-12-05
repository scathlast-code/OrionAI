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
    ("minrozv", "Мінрозвитку", ["minregionua", "minrozvytku", "mindev_ua", "minregion"], "громад"),
    ("ukrenergo", "Укренерго", ["Ukrenergo"], "Укренерго"),
    ("naftogaz", "Нафтогаз", ["naftogaz", "NaftogazUA", "naftogazofficial"], "Нафтогаз"),
    ("nerc", "НКРЕКП", ["nerc_ua", "nkrekp", "NKREKP_gov"], "НКРЕКП"),
    ("nazk", "НАЗК", ["NAZK_gov", "nazk_gov_ua", "nazkgov"], "НАЗК"),
    ("nanc", "НАНЦ", ["antarcticcenterua", "uac_gov_ua"], "антаркт"),
    ("geo", "Держгеонадра", ["geo_gov_ua", "derzhgeonadra", "Derzhgeonadra", "geonadra"], "надр"),
    ("kmu", "Уряд", ["KabminUA_official", "kabmin_ua_official", "KabminUA"], "Кабінет"),
    ("op", "Офіс Президента", ["OP_UA"], "Офіс Президента"),
    ("vru", "Верховна Рада", ["verkhovnaradaukrainy"], "Рада"),
    ("greenpost", "GreenPost", ["greenpostua"], "Green"),
]
# Профільні комітети Ради (довкілля, енергетика, агро, здоров'я): окремих публічних каналів не знайдено —
# їхні рішення публікує канал Верховної Ради; свій канал комітету можна додати в «🏛 Офіційні джерела».
# сайти на WordPress мають RSS — читаємо його, якщо каналу немає (або додатково)
RSS = {"geo": "https://www.geo.gov.ua/feed/", "nanc": "https://uac.gov.ua/feed/"}
WARN_RX = (r"попереджа|попереджен|увага|небезпе|обмежен|відключен|графік\w* (?:відключ|подач)|заборон|евакуац|епідем|спалах|"
           r"отруєн|забрудн|тривог|надзвичайн|аварі|кип'ят|карантин|пожеж|викид|розлив|ботулізм|кір\b|грип|холер|радіац")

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
_D3 = re.compile(r"(\d{1,2})\s+(" + _MON + r")\s+(\d{4})")                                                # 05 грудня 2026


def _kmu_date(text: str, now: float, last: bool = False) -> float:
    tz = dt.timezone(dt.timedelta(hours=2))
    found = []
    for rx, conv in ((_D1, lambda g: (g[0], g[1], g[2], g[3], g[4])), (_D2, lambda g: (g[2], g[3], g[4], g[0], g[1])),
                     (_D3, lambda g: (g[0], g[1], g[2], "12", "0"))):
        for m in rx.finditer(text or ""):
            found.append((m.start(), conv(m.groups())))
        if found:
            break
    if not found:
        return 0.0
    day, mon, year, hh, mm = (max if last else min)(found)[1]
    y = int(year) if year else dt.datetime.fromtimestamp(now, tz).year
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


def parse_rss(xml: str, now: float | None = None) -> list[dict]:
    """RSS → дописи за 24 год: {text, at, url}."""
    import email.utils
    now = now or time.time()
    out = []
    for m in re.finditer(r"<item>(.*?)</item>", xml or "", re.S):
        body = m.group(1)
        t = re.search(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", body, re.S)
        ln = re.search(r"<link>(.*?)</link>", body, re.S)
        pd = re.search(r"<pubDate>(.*?)</pubDate>", body, re.S)
        try:
            at = email.utils.parsedate_to_datetime(pd.group(1).strip()).timestamp() if pd else 0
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


def split(posts: list[dict]):
    """→ (попередження, офіційне), без повторів одного й того самого тексту з різних каналів."""
    seen, warn, off = set(), [], []
    for p in posts:
        k = re.sub(r"\W+", " ", first_line(p["text"], 80).lower())[:60]
        if k in seen:
            continue
        seen.add(k)
        if is_weather(p["text"], p["key"]):
            continue  # погодні попередження — лише в прогнозі погоди
        (warn if is_warning(p["text"], p["key"]) else off).append(p)
    return warn, off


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
    rows.append("❔ Комітети Ради (довкілля, енергетика, агро, здоров'я) · окремих каналів не знайдено, їхні рішення — у каналі Ради")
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
