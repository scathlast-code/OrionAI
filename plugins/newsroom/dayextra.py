"""🪔 Традиції, 🔭 новини астрономії й ♈ новини астрології — ЛИШЕ з джерел: дослівні речення зі сторінок пошуку,
під кожним — посилання. ШІ нічого не пише й не переказує. Російські, білоруські, іранські ресурси відкинуто (websearch)."""
from __future__ import annotations

import datetime as dt
import re

MONTHS_GEN = ["січня", "лютого", "березня", "квітня", "травня", "червня", "липня", "серпня", "вересня", "жовтня", "листопада", "грудня"]
MONTHS_NOM = ["січень", "лютий", "березень", "квітень", "травень", "червень", "липень", "серпень", "вересень", "жовтень", "листопад", "грудень"]
MONTHS_LOC = ["січні", "лютому", "березні", "квітні", "травні", "червні", "липні", "серпні", "вересні", "жовтні", "листопаді", "грудні"]

TRAD_RE = re.compile(r"(?i)\b(?:звича\w*|традиці\w*|обряд\w*|заборон\w*|не можна|можна|господин\w*|колядув\w*|щедрув\w*|засіва\w*|"
                     r"ворожі\w*|пекли|печуть|готува\w*|прикраша\w*|вшанову\w*|ходили|ходять|молил\w*|святкува\w*|прийнято|належить|"
                     r"подарун\w*|кладуть|клали|залиша\w*|дарува\w*|дарують|листи?\b|випіка\w*|печив\w*|пряник\w*|різочк\w*|"
                     r"мирит\w*|борг\w*|милостин\w*|повір['ʼ’]?\w*)\b")
OMEN_RE = re.compile(r"(?i)^\s*(?:якщо|коли)\b.*\b(?:то|буде|будуть)\b")
ASTRO_RE = re.compile(r"(?i)\b(?:метеор\w*|зорепад\w*|комет\w*|затемнен\w*|повн[яію]\b|молодик\w*|суперм[іі]сяц\w*|парад планет|полярн\w* сяйв\w*|"
                      r"протистоян\w*|соєднан\w*|сонцестоян\w*|рівноден\w*|магнітн\w* бур\w*|планет\w*|Меркур\w*|Венер\w*|Марс\w*|Юпітер\w*|Сатурн\w*)")
ASTROL_RE = re.compile(r"(?i)\b(?:ретроград\w*|Меркур\w*|Венер\w*|Марс\w*|Юпітер\w*|Сатурн\w*|Уран\w*|Нептун\w*|Плутон\w*|коридор затемнень|"
                       r"знак\w* зодіаку|астролог\w*|гороскоп\w*)")


def sentences(snippet):
    """Уривок → повні речення без Markdown/маркерів; обірване в кінці відкидається; лише українською."""
    t = re.sub(r"#+\s*|\*\*|__|`", " ", snippet or "")
    t = re.sub(r"(?:^|\s)(?:[-–•·*]|\d+[.)])\s+", "\n", t)
    out = []
    for part in t.split("\n"):
        for x in re.findall(r"[^.!?;…]+[.!?;]", part):
            x = re.sub(r"\s+", " ", x).strip(" ,:—-[](){}…")
            x = x[:-1] + "." if x.endswith(";") else x
            if 25 <= len(x) <= 280 and not re.search(r"[ыэъё]", x, re.I) and re.search(r"[а-яіїєґ]", x, re.I):
                out.append(x[0].upper() + x[1:])
    return out


def tidy(text, date=""):
    """Охайний рядок: без обривків «] … [», з пробілом перед тире; дата на початку, що збігається з показаною, — прибрана."""
    t = re.sub(r"\[\s*(?:\.\.\.|…)?\s*\]", " ", text or "").replace("[", " ").replace("]", " ")  # уламки обрізаних фрагментів
    t = re.sub(r"\s+", " ", t).strip(" ,:;—–-[](){}…»«\"'")
    t = re.sub(r"(?<=\S)\s*([—–])\s*(?=\S)", r" \1 ", t)
    t = re.sub(r"^[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\s]+", "", t)  # смайлик на початку — дата вже стоїть окремо
    if date:
        try:
            d = dt.date.fromisoformat(date)
            mon = MONTHS_GEN[d.month - 1]
            t = re.sub(rf"^(?:з\s+|до\s+)?{d.day}\s+{mon}(?:\s+{d.year}(?:\s+року)?)?\s*[,:—–-]?\s*", "", t, flags=re.I)
            # та сама дата всередині речення («у вівторок, 24 листопада, о 16:53») — прибираємо, якщо це не межа проміжку
            t = re.sub(rf",?\s*(?<!по )(?<!до )(?<![–-] )(?<![–-])\b{d.day}\s+{mon}\b(?:\s+{d.year}(?:\s+року)?)?\s*,?", " ", t, flags=re.I)
            t = re.sub(r"\s+([,.!?;:])", r"\1", re.sub(r"\s{2,}", " ", t)).strip()
        except ValueError:
            pass
    return (t[0].upper() + t[1:]) if t else t


def clean_items(items, d):
    """Розбиває склеєні пункти «…• Гороскоп…• Гороскоп…» на окремі, відкидає старі роки (2024 при 2026) і повтори одного тексту."""
    out, seen = [], set()
    for it in items or []:
        for part in re.split(r"\s*•\s*", it.get("text", "")):
            part = re.sub(r"\s+", " ", part).strip(" .·,;:")
            if not part:
                continue
            years = {int(y) for y in re.findall(r"\b(20\d{2})\b", part)}
            if years and not years <= {d.year, d.year + 1}:
                continue
            k = re.sub(r"[^а-яіїєґa-z]+", "", re.sub(r"\d+", "", part.lower()))
            if len(k) < 8 or k in seen:
                continue
            seen.add(k)
            out.append(dict(it, text=part))
    return out


def dedupe(items):
    """Одна подія — один рядок: та сама дата й те саме явище (повня, потік, затемнення…) з різних сайтів — лишаємо перший."""
    out, seen = [], set()
    for it in items or []:
        m = ASTRO_RE.search(it.get("text", "")) or ASTROL_RE.search(it.get("text", ""))
        k = (it.get("date", ""), m.group(0).lower()[:5] if m else _key(it.get("text", ""))[:20])
        if k in seen:
            continue
        seen.add(k)
        out.append(it)
    return out


def dates_in(text, year):
    out = []
    for d, m in re.findall(r"\b(\d{1,2})(?:\s*[-–]\s*\d{1,2})?\s+(" + "|".join(MONTHS_GEN) + r")\b", text or "", re.I):
        mi = MONTHS_GEN.index(m.lower()) + 1
        for y in (year, year + 1):
            try:
                out.append(dt.date(y, mi, int(d)))
                break
            except ValueError:
                pass
    return out


def _key(t):
    return re.sub(r"\W+", "", t.lower())[:70]


async def collect(search_items, queries, keep, limit=10):
    """Пошук за кількома запитами → [{text, url, host}] з реченнями, що проходять keep(речення)."""
    items, seen = [], set()
    for q in queries:
        try:
            rows = await search_items(q, limit=8)
        except Exception:  # noqa: BLE001
            continue
        for r in rows:
            host = r["url"].split("/")[2].removeprefix("www.") if "//" in r["url"] else ""
            for snt in sentences(r.get("snippet") or ""):
                k = _key(snt)
                if k in seen or not keep(snt):
                    continue
                seen.add(k)
                items.append({"text": snt, "url": r["url"], "host": host})
                if len(items) >= limit:
                    return items
    return items


WIKI_UA = "https://uk.wikipedia.org/w/api.php"
WIKI_HEAD = {"User-Agent": "OrionAI-Newsroom/2.1 (https://github.com/scathlast-code/OrionAI; Telegram bot calendar) httpx"}
CUSTOM_HEAD_RE = re.compile(r"(?i)звича|традиц|обряд|народн|святкуван|вірув|повір")


def wiki_sections(text):
    """Плаский текст статті з «== Заголовок ==» → [(заголовок, текст розділу)]."""
    parts = re.split(r"\n\s*(={2,})\s*([^=\n]+?)\s*\1\s*\n", "\n" + (text or ""))
    out = [("", parts[0])]
    for i in range(1, len(parts) - 2, 3):
        out.append((parts[i + 1].strip(), parts[i + 2]))
    return out


def wiki_custom_sentences(text, limit=14):
    """Речення з розділів про звичаї/традиції/обряди (а якщо таких розділів немає — з усієї статті, де є слова про звичаї)."""
    secs = [(h, t) for h, t in wiki_sections(text) if h and CUSTOM_HEAD_RE.search(h)]
    pool = secs or [("", text or "")]
    out = []
    for _h, t in pool:
        for snt in re.split(r"(?<=[.!?…])\s+", re.sub(r"\s+", " ", t)):
            snt = snt.strip()  # у розділі «Традиції/Звичаї» — усе по суті; без такого розділу — лише речення зі словами про звичаї
            if 30 <= len(snt) <= 400 and (secs or TRAD_RE.search(snt)) and not OMEN_RE.search(snt):
                out.append(snt)
            if len(out) >= limit:
                return out
    return out


async def wiki_customs(holiday, get=None):
    """🪔 Звичаї свята з української Вікіпедії — розділи «Традиції», «Звичаї», «Обряди» статті про свято."""
    import httpx
    if not holiday:
        return []
    async with httpx.AsyncClient(timeout=20, headers=WIKI_HEAD) as c:
        r = await c.get(WIKI_UA, params={"action": "query", "list": "search", "srsearch": holiday, "srlimit": 3, "format": "json", "formatversion": "2"})
        hits = ((r.json().get("query") or {}).get("search") or []) if r.status_code == 200 else []
        for h in hits[:2]:
            title = h.get("title") or ""
            r2 = await c.get(WIKI_UA, params={"action": "query", "prop": "extracts", "explaintext": 1, "exsectionformat": "wiki",
                                              "titles": title, "format": "json", "formatversion": "2", "redirects": 1})
            pages = ((r2.json().get("query") or {}).get("pages") or []) if r2.status_code == 200 else []
            text = (pages[0].get("extract") if pages else "") or ""
            snts = wiki_custom_sentences(text)
            if snts:
                url = "https://uk.wikipedia.org/wiki/" + title.replace(" ", "_")
                return [{"text": t, "url": url, "host": "Вікіпедія"} for t in snts]
    return []


async def traditions(search_items, d, holiday=""):
    """Давні народні звичаї саме цього дня (не прикмети «якщо…то»): спершу Вікіпедія — розділи про звичаї статті про свято,
    далі етнографічні запити (обряди, звичаї предків), і лише потім — загальний пошук за датою."""
    items = []
    if holiday:
        try:
            items = await wiki_customs(holiday)
        except Exception:  # noqa: BLE001
            items = []
    q = ([f"{holiday} народні звичаї обряди етнографія", f"{holiday} звичаї предків українців що робили"] if holiday else []) + \
        [f"{d.day} {MONTHS_GEN[d.month - 1]} народні звичаї обряди", f"{d.day} {MONTHS_GEN[d.month - 1]} що не можна робити народні заборони"]
    more = await collect(search_items, q, lambda s: bool(TRAD_RE.search(s)) and not OMEN_RE.search(s), limit=14)
    seen = {_key(it["text"]) for it in items}
    return (items + [it for it in more if _key(it["text"]) not in seen])[:16]


async def astro_news(search_items, d, horizon=45):
    """Найближчі астрономічні події з датою: метеорні потоки, комети, затемнення, повні, парад планет тощо."""
    y, m, nm = d.year, d.month, d.month % 12 + 1
    q = [f"астрономічний календар {MONTHS_NOM[m - 1]} {y}", f"що можна побачити на небі в {MONTHS_LOC[m - 1]} {y}",
         f"астрономічні події {MONTHS_NOM[nm - 1]} {y if nm > m else y + 1}", f"метеорний потік {MONTHS_NOM[m - 1]} {y}",
         f"комета {y} коли видно", f"затемнення {y} {y + 1} дата"]

    def keep(s):
        if not ASTRO_RE.search(s):
            return False
        ds = [x for x in dates_in(s, y) if d <= x <= d + dt.timedelta(days=horizon)]
        return bool(ds)
    items = await collect(search_items, q, keep, limit=14)
    for it in items:
        ds = [x for x in dates_in(it["text"], y) if d <= x <= d + dt.timedelta(days=horizon)]
        it["date"] = min(ds).isoformat() if ds else ""
    return sorted(items, key=lambda it: it["date"])


async def astrol_news(search_items, d, horizon=45):
    """Астрологічні новини з датою (ретроградні планети, коридор затемнень тощо)."""
    y, m = d.year, d.month
    q = [f"ретроградний Меркурій {y}", f"ретроградні планети {MONTHS_NOM[m - 1]} {y}", f"астрологічний календар {MONTHS_NOM[m - 1]} {y}"]

    def keep(s):
        return bool(ASTROL_RE.search(s)) and any(d <= x <= d + dt.timedelta(days=horizon) for x in dates_in(s, y))  # лише найближчі
    items = await collect(search_items, q, keep, limit=8)
    for it in items:
        ds = [x for x in dates_in(it["text"], y) if x >= d]
        it["date"] = min(ds).isoformat() if ds else ""
    return sorted(items, key=lambda it: it["date"])


ZODIAC_RE = re.compile(r"(?i)\b(?:Овн|Овен|Тельц|Телець|Близнюк|Рак[иа]?\b|Лев[иа]?\b|Діва|Діви|Терез|Скорпіон|Стрілец|Стрільц|Козеріг|Козорог|Водолі|Риб[иа]?\b|гороскоп|астролог)")


async def astrol_forecast(search_items, d):
    """♈ Астрологічний прогноз саме на цей день (гороскопи з сайтів) і те, що вже триває (ретроградні планети тощо)."""
    day = f"{d.day} {MONTHS_GEN[d.month - 1]}"
    q = [f"гороскоп на {day} {d.year}", f"астрологічний прогноз на {day}", f"ретроградні планети зараз {MONTHS_NOM[d.month - 1]} {d.year}"]

    def keep(s):
        return bool(ZODIAC_RE.search(s) or ASTROL_RE.search(s)) and (day in s or re.search(r"(?i)триває|до \d{1,2} \w+|сьогодні|цього тижня", s))
    return await collect(search_items, q, keep, limit=6)


async def aurora(client_get):
    """🌌 Прогноз геомагнітної активності NOAA SWPC (Kp на 3 доби). В Україні сяйво можливе приблизно з Kp 7 (на півночі)."""
    url = "https://services.swpc.noaa.gov/products/noaa-planetary-k-index-forecast.json"
    data = await client_get(url)
    rows = [r for r in data[1:] if len(r) >= 2]
    best = None
    for r in rows:
        try:
            kp, when = float(r[1]), r[0]
        except (ValueError, TypeError):
            continue
        if best is None or kp > best[0]:
            best = (kp, when)
    if not best:
        return None
    kp, when = best
    chance = ("можливе на півночі України" if kp >= 7 else "малоймовірне в Україні") if kp < 8 else "можливе по більшій частині України"
    return {"text": f"Полярне сяйво: найвищий прогнозний індекс Kp {kp:g} ({when[:16]} UTC) — {chance}.",
            "url": "https://www.swpc.noaa.gov/products/planetary-k-index", "host": "NOAA SWPC"}
