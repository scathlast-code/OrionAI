"""📅 Теми дня: дні, тижні, місячники й роки тем — із Вікіпедії, каналів/чатів/RSS, вбудованого календаря й ваших записів.

Без ШІ: Вікіпедія (сторінки «6 листопада» → «Свята і пам'ятні дні») завантажується завчасно на весь рік (366 дат, повтор раз на пів року),
дописи каналів розбираються простими шаблонами («Сьогодні — Всесвітній день…»).
"""
from __future__ import annotations

import asyncio
import calendar
import datetime as dt
import json
import logging
import re
import time
from contextlib import closing

import httpx

from plugins import esc
from . import daybook as DB
from names import canon
from . import dayextra as DX
from .store import normalize

log = logging.getLogger("orion.plugins.newsroom.obs")
MONTHS_GEN = ["січня", "лютого", "березня", "квітня", "травня", "червня", "липня", "серпня", "вересня", "жовтня", "листопада", "грудня"]
MONTHS = ["Січень", "Лютий", "Березень", "Квітень", "Травень", "Червень", "Липень", "Серпень", "Вересень", "Жовтень", "Листопад", "Грудень"]
CP_ICON = {"Сайт": "🌐", "Блог": "📝", "Соцмережі": "📣"}
CP_LETTER = {"Сайт": "ˢ", "Блог": "ᵇ", "Соцмережі": "ᵐ"}  # крихітні надрядкові позначки — щоб цифра дня завжди була видна
IMP_MARK = "ꜝ"  # надрядковий «!» — важливий день
SUBS = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")


def sub_count(n):
    """Кількість у дужках дрібними цифрами: 29₍₃₎ — щоб влазило в клітинку календаря."""
    return f"₍{str(n).translate(SUBS)}₎" if n else ""


SUPS = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")


GRID3 = 11  # видима ширина третини рядка кнопок на iPhone (весь рядок ≈ 34 знаки)
NARROW = set("₀₁₂₃₄₅₆₇₈₉₍₎⁰¹²³⁴⁵⁶⁷⁸⁹⁽⁾ꜝˢᵇᵐˣ›▹ ")


def btn_width(t):
    """Видима ширина підпису: надрядкові/підрядкові знаки й пробіли вузькі — пів знака."""
    return sum(0.5 if ch in NARROW else 1 for ch in t)


def grid_rows(btns):
    """Дні календаря: по 3 в ряд, якщо всі три вміщаються; інакше по 2 (і ніколи не по одному на всю ширину)."""
    rows, i = [], 0
    while i < len(btns):
        three = btns[i:i + 3]
        n = 3 if len(three) == 3 and all(btn_width(t) <= GRID3 for t, _ in three) else 2
        rows.append(btns[i:i + n])
        i += n
    return rows


def fill_last(rows, extra):
    """Порожніх клітинок не лишаємо: неповний останній ряд календаря доповнюємо наступними кнопками (📄 Файл, ℹ️ Стан…).
    → кнопки, що не влізли (підуть окремим рядом)."""
    extra = list(extra)
    if rows and extra:
        last = rows[-1]
        size = 3 if all(btn_width(t) <= GRID3 for t, _ in last) else 2
        while len(last) < size and extra:
            last.append(extra.pop(0))
    return extra


def sup_count(n):
    """Скільки тем дня знайшов бот сам — верхніми дрібними цифрами: 16⁽⁵⁾ (у плані — нижніми ₍₃₎)."""
    return f"⁽{str(n).translate(SUPS)}⁾" if n else ""


WD = ["пн", "вт", "ср", "чт", "пт", "сб", "нд"]
KINDS = {"day": "📌 день", "week": "🗓 тиждень", "month": "📆 місяць / місячник", "year": "🎆 рік"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS observances (
    id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'day',
    start TEXT NOT NULL, finish TEXT NOT NULL,           -- MM-DD (щороку) або YYYY-MM-DD (разово)
    yearly INTEGER NOT NULL DEFAULT 1, source TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '',
    hidden INTEGER NOT NULL DEFAULT 0, added REAL NOT NULL, key TEXT UNIQUE
);
CREATE TABLE IF NOT EXISTS daybook (
    id INTEGER PRIMARY KEY AUTOINCREMENT, md TEXT NOT NULL, cat TEXT NOT NULL, text TEXT NOT NULL, url TEXT NOT NULL DEFAULT '',
    hidden INTEGER NOT NULL DEFAULT 0, owner INTEGER NOT NULL DEFAULT 0, added REAL NOT NULL, key TEXT UNIQUE
);
CREATE INDEX IF NOT EXISTS daybook_md ON daybook(md, cat);
CREATE TABLE IF NOT EXISTS obs_fav (user INTEGER NOT NULL, oid INTEGER NOT NULL, PRIMARY KEY(user, oid));
"""
FETCH_V = 2  # 2 — разом зі святами беремо й події, народились/померли, іменини, народний календар
WARN_DEFAULT = {"1": [], "2": []}  # попередження про важливі дні — типово вимкнені (власник, 30.11); вмикаються вручну

# Вбудоване: лише те, що стабільне з року в рік (дні беруться з Вікіпедії). Позначено «перевірте» там, де варто звірити.
SEED = [
    ("Рожевий жовтень — місяць обізнаності про рак грудей", "month", "10-01", "10-31", 1, "вбудований календар"),
    ("Movember — місяць чоловічого здоров'я", "month", "11-01", "11-30", 1, "вбудований календар"),
    ("Всесвітній тиждень обізнаності про протимікробну резистентність", "week", "11-18", "11-24", 1, "вбудований календар (ВООЗ)"),
    ("Міжнародний рік пасовищ і пастухів (ООН)", "year", "2026-01-01", "2026-12-31", 0, "вбудований календар (ООН, перевірте)"),
    ("Міжнародний рік волонтерів заради сталого розвитку (ООН)", "year", "2026-01-01", "2026-12-31", 0, "вбудований календар (ООН, перевірте)"),
    ("Міжнародний рік жінки-фермерки (ООН)", "year", "2026-01-01", "2026-12-31", 0, "вбудований календар (ООН, перевірте)"),
]
SEED_URLS = {  # офіційні сторінки вбудованих тем — щоб жоден рядок не був без джерела
    "Рожевий жовтень — місяць обізнаності про рак грудей": "https://www.who.int/news-room/fact-sheets/detail/breast-cancer",
    "Movember — місяць чоловічого здоров'я": "https://movember.com/",
    "Всесвітній тиждень обізнаності про протимікробну резистентність": "https://www.who.int/campaigns/world-amr-awareness-week",
    "Міжнародний рік пасовищ і пастухів (ООН)": "https://www.un.org/en/observances/international-years",
    "Міжнародний рік волонтерів заради сталого розвитку (ООН)": "https://www.un.org/en/observances/international-years",
    "Міжнародний рік жінки-фермерки (ООН)": "https://www.un.org/en/observances/international-years",
}

POST_RE = re.compile(
    r"(?:(?:сьогодні|сегодня|today)\s*[—–\-:,]?\s*(?:відзначається|відзначають|святкують|триває|стартує|починається)?\s*)?"
    r"((?:Всесвітній|Міжнародний|Всеукраїнський|Національний|Європейський|Всесвітня|Міжнародна|Всеукраїнська|Європейська)\s+"
    r"(?:день|тиждень|місяць|місячник|рік|декада)\s+[^.!?\n«»\"]{3,90}"
    r"|(?:День|Тиждень|Місячник|Місяць)\s+[а-яіїєґ'’\- ]{3,70}?(?=[.!?\n,]|$))", re.I)


def kind_of(title):
    t = title.lower()
    if "тижд" in t:
        return "week"
    if "місяч" in t or "місяць" in t:
        return "month"
    if re.search(r"\bрік\b|\bроку\b", t):
        return "year"
    return "day"


def strip_wiki(s):
    s = re.sub(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>", "", s, flags=re.S)
    for _ in range(3):
        s = re.sub(r"\{\{[^{}]*\}\}", "", s)
    s = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", s)
    s = re.sub(r"\[https?://\S+\s([^\]]*)\]", r"\1", s)
    s = re.sub(r"'{2,}", "", s)
    s = re.sub(r"<[^>]+>", "", s)
    return re.sub(r"\s+", " ", s).strip(" .;:—-")


def parse_wikitext(wt, include_countries=False):
    """Розділ «Свята і пам'ятні дні» сторінки дати -> [(назва, ознака міжнародне/Україна)]."""
    m = re.search(r"^==\s*Свята[^=\n]*==\s*$", wt, re.M)
    if not m:
        return []
    rest = wt[m.end():]
    nxt = re.search(r"^==[^=].*==\s*$", rest, re.M)
    sec = rest[: nxt.start()] if nxt else rest
    out, scope = [], ""
    for line in sec.splitlines():
        h = re.match(r"^===+\s*(.+?)\s*===+", line)
        if h:
            scope = h.group(1).lower()
            continue
        if not line.startswith("*"):
            continue
        depth = len(line) - len(line.lstrip("*"))
        txt = strip_wiki(line.lstrip("*").strip())
        if not txt or len(txt) < 4:
            continue
        ukr = "україн" in txt.lower() or "україн" in scope
        intl = "міжнар" in scope or "всесвіт" in txt.lower() or "міжнародн" in txt.lower() or not scope
        if not (ukr or intl or include_countries):
            continue
        txt = re.sub(r"^(?:Україна|в Україні)\s*[:—-]\s*", "", txt)
        if depth > 1 and out:
            continue  # вкладені пояснення
        out.append((txt[:160], "🇺🇦" if ukr else "🌍"))
    return out


from footnotes import Notes, html_cut  # noqa: E402 — 📎 зноски-джерела [n]


CLAUSE_RE = re.compile(r"\s+(?:проголошен\w*|встановлен\w*|започатков\w*|запровадж\w*|відповідно до|згідно з|заснован\w*|відзначаєт\w*|"
                       r"відзначають|святкуєт\w*|ухвален\w*)\b.*$", re.I)


def clean_title(t):
    """🧹 Назва дня/свята без сміття з Вікіпедії: HTML-сутності (&nbsp;), пояснення «проголошено Резолюцією…»,
    крапка перед роком, подвійні пробіли. Перевіряється перед кожним показом і збереженням."""
    import html as _h
    t = str(t or "")
    for _ in range(3):
        t = _h.unescape(t)
    t = t.replace("\xa0", " ").replace("\u200b", "")
    year = re.search(r"\s*\((\d{4})\)\s*$", t)
    core = t[:year.start()] if year else t
    core = CLAUSE_RE.sub("", core)
    core = re.sub(r"\s+", " ", core).strip(" .,;:—-")
    return core + (f" ({year.group(1)})" if year else "")


def _src_label(url, fallback=""):
    u = str(url or "")
    if "wikipedia.org" in u:
        from urllib.parse import unquote
        page = unquote(u.split("/wiki/")[-1]).replace("_", " ")
        return "Вікіпедія (" + page.replace("#", " → ") + ")"
    return fallback


MONTHS_NOM = ["січень", "лютий", "березень", "квітень", "травень", "червень", "липень", "серпень", "вересень", "жовтень", "листопад", "грудень"]


SAME_DAY = [(r"\bсвятий вечір\b", "святвечір"), (r"\bсвят вечір\b", "святвечір"), (r"\bновий рік\b", "новий рік"),
            (r"\bріздво христове\b", "різдво"), (r"\bвеликдень\b", "великдень"), (r"\bпасха\b", "великдень"),
            (r"^день (?:українських )?воїнів$", "день збройних сил україни"), (r"\bдень зсу\b", "день збройних сил україни")]


class ObservancesUI:
    def _oinit(self):
        if getattr(self, "_obs_ready", False):
            return
        with closing(self.store.db()) as con, con:
            con.executescript(SCHEMA)
            cols = {r[1] for r in con.execute("PRAGMA table_info(observances)")}
            for col, ddl in (("imp", "INTEGER"), ("owner", "INTEGER NOT NULL DEFAULT 0"), ("why", "TEXT NOT NULL DEFAULT ''"),
                             ("since", "TEXT NOT NULL DEFAULT ''")):
                if col not in cols:
                    con.execute(f"ALTER TABLE observances ADD COLUMN {col} {ddl}")
            dcols = {r[1] for r in con.execute("PRAGMA table_info(daybook)")}
            if "imp" not in dcols:  # ❗ ручна позначка важливого пункту (NULL — автоматично за темою)
                con.execute("ALTER TABLE daybook ADD COLUMN imp INTEGER")
            split = not self.store.get("discover_split_v1")
            if split:  # відкриття — окремим розділом (раніше були в «Історії»)
                for rid, txt in con.execute("SELECT id, text FROM daybook WHERE cat='history'").fetchall():
                    if DB.is_discovery(txt):
                        con.execute("UPDATE OR IGNORE daybook SET cat='discover', key='discover'||substr(key, 8) WHERE id=?", (rid,))
            fix = not self.store.get("discover_fix_v2")
            if fix:  # «відкриття конференції в Тегерані» тощо — не наукові відкриття: назад в «Історію»
                for rid, txt in con.execute("SELECT id, text FROM daybook WHERE cat='discover'").fetchall():
                    if not DB.is_discovery(txt):
                        con.execute("UPDATE OR IGNORE daybook SET cat='history', key='history'||substr(key, 9) WHERE id=?", (rid,))
            for t, k, a, b, y, src in SEED:
                con.execute("INSERT OR IGNORE INTO observances(title,kind,start,finish,yearly,source,url,added,key) VALUES(?,?,?,?,?,?,?,?,?)",
                            (t, k, a, b, y, src, SEED_URLS.get(t, ""), time.time(), normalize(t)[:80] + "|" + a))
                if SEED_URLS.get(t):
                    con.execute("UPDATE observances SET url=? WHERE title=? AND owner=0 AND (url IS NULL OR url='')", (SEED_URLS[t], t))
        if fix:
            self.store.set("discover_fix_v2", 1)
        if split:  # позначку пишемо ПІСЛЯ транзакції: інакше друге з'єднання до тієї ж бази чекає на неї — «database is locked»
            self.store.set("discover_split_v1", 1)
        self._obs_ready = True

    def today(self):
        tz = self.host.tz
        return dt.datetime.now(tz).date() if tz else dt.date.today()

    # ----- база
    def ensure_church(self):
        """⛪ Великі неперехідні церковні свята (новоюліанський календар ПЦУ й УГКЦ) — щороку; якщо свято вже є в списку дня — не дублюємо."""
        from . import holidays as H
        if self.store.get("church_v") == 1:
            return
        self._oinit()
        y = self.today().year
        for title, md, page, kw in H.CHURCH:
            d = dt.date(y, int(md[:2]), int(md[3:]))
            if any(re.search(kw, r["title"]) for r in self.obs_on(d)):
                continue
            self.obs_add(title, "day", md, md, 1, "Церковний календар (ПЦУ, УГКЦ)", H.W + page)
        self.store.set("church_v", 1)

    async def ensure_holidays(self):
        """🗓 Рухомі свята з переліку редакції на цей і наступний рік. Дата кожного щороку ЗВІРЯЄТЬСЯ з інтернетом
        (2+ незалежні джерела); розрахунок — лише запасний варіант, поки звірки немає (тоді — «дата уточнюється»)."""
        from . import holidays as H
        import websearch
        self._oinit()
        self.ensure_church()
        y = self.today().year
        done = self.store.get("hol_years3") or {}
        for yy in (y, y + 1):
            if done.get(str(yy)) == "ok":
                continue
            all_ok = True
            for title, a, b, kind, url, key in H.floating(yy):
                exact, srcs = (None, [])
                if key:
                    try:
                        exact, srcs = await H.verify_date(key, yy, a, websearch.search_items)
                    except Exception:  # noqa: BLE001
                        exact = None
                    await asyncio.sleep(0.3)
                if key and not exact:
                    all_ok = False
                shift = (exact - a) if exact else dt.timedelta(0)
                a2, b2 = a + shift, b + shift
                name = title if (exact or not key) else title + " — дата уточнюється"
                with closing(self.store.db()) as con, con:  # стара версія цього свята на цей рік — прибрати
                    con.execute("DELETE FROM observances WHERE source='Календар (розрахунок)' AND owner=0 AND start LIKE ? AND title LIKE ?",
                                (f"{yy}-%", title.split(" (")[0] + "%"))
                self.obs_add(name, kind, a2.isoformat(), b2.isoformat(), 0, "Календар (розрахунок)", (srcs[0] if srcs else url))
            done[str(yy)] = "ok" if all_ok else "partial"
        self.store.set("hol_years3", {k: v for k, v in done.items() if int(k) >= y - 1})

    async def ensure_extras(self, d):
        """🪔 Традиції, 🔭 найближчі астрономічні події, ♈ астрологічні новини, 🌌 сяйво — з джерел, кеш на день (сяйво — 3 год)."""
        from . import dayextra as X
        import websearch
        key = f"dayx:{d.isoformat()}"
        c = self.store.get(key) or {}
        if c.get("trad_folk") != 7:  # 06.12: звичаї шукались до державного дня (ЗСУ) і без відбору — перешукуємо лише давні народні
            c.update(trad=[], trad_h=0, trad_v=0, trad_folk=7)
            self.purge_auto_trad()
            if c.get("done"):
                c["trad_h"] = 0
        if c.get("trad"):
            c["trad"] = [it for it in c["trad"] if not self.MODERN_RE.search((it.get("head") or "") + " " + (it.get("text") or ""))]
        if c.get("done") and not c.get("trad") and c.get("trad_h") and time.time() - (c.get("trad_t") or 0) > 3 * 3600:
            c["trad_h"] = 0  # 🪔 порожньо — через 3 год шукаємо знову (джерела за день наповнюються)
        if c.get("done") and not c.get("trad") and not c.get("trad_h"):  # 🪔 звичаїв не знайшлось — ще раз, уже за назвою свята
            c["trad_busy"] = time.time()  # поки шукаємо — показуємо «Шукаю…», а не «нічого не дали»
            self.store.set(key, c)
            hol = self.folk_holiday_of(d)
            trad = await X.traditions(websearch.search_items, d, hol)
            log.info("звичаї %s: свято «%s», кандидатів %d (з Вікіпедії %d)", d, hol, len(trad),
                     sum(1 for t in trad if t.get("host") == "Вікіпедія"))
            if trad:
                c.update(trad=trad, trad_day=d.isoformat(), trad_v=0)
            c["trad_h"], c["trad_t"] = 1, time.time()
        if not c.get("done"):
            c["trad_busy"] = time.time()
            self.store.set(key, c)
            trad, tday = await X.traditions(websearch.search_items, d, self.folk_holiday_of(d)), d
            c["trad_h"] = 1
            k = 1
            while not trad and k <= 5:  # на сьогодні нічого — найближчі дні (з позначкою «не на сьогодні»)
                tday = d + dt.timedelta(days=k)
                trad = await X.traditions(websearch.search_items, tday)
                k += 1
            c.update(trad=trad, trad_day=tday.isoformat() if trad else "", astro=await X.astro_news(websearch.search_items, d),
                     astrol=await X.astrol_news(websearch.search_items, d), done=1)
        if "astrol_fc" not in c:  # ♈ прогноз на день і те, що вже триває — з сайтів
            try:
                c["astrol_fc"] = await X.astrol_forecast(websearch.search_items, d)
            except Exception:  # noqa: BLE001
                c["astrol_fc"] = []
        if c.get("trad") and c.get("trad_v") != 2:  # 🪔 пояснюємо: до якого свята, що роблять і чому
            tday = dt.date.fromisoformat(c["trad_day"]) if c.get("trad_day") else d
            c["trad_name"] = self.folk_holiday_of(tday)
            n0 = len(c["trad"])
            try:
                c["trad"] = await self.adapt_tips(c["trad"], MONTHS_NOM[tday.month - 1], kind="trad", topic=c["trad_name"], limit=10)
            except Exception:  # noqa: BLE001
                log.info("традиції: відбір не вдався", exc_info=True)
                c["trad"] = []  # без відбору ШІ сирі уривки не показуємо
            log.info("звичаї %s: ШІ відібрав %d з %d", tday, len(c["trad"]), n0)
            c["trad_t"] = time.time()
            c["trad_v"] = 2
        c.pop("trad_busy", None)  # пошук звичаїв завершено
        if time.time() - (c.get("aurora_t") or 0) > 3 * 3600:
            async def get(url):
                async with httpx.AsyncClient(timeout=15) as cl:
                    r = await cl.get(url)
                    r.raise_for_status()
                    return r.json()
            try:
                c["aurora"] = await X.aurora(get)
            except Exception:  # noqa: BLE001
                c["aurora"] = c.get("aurora")
            c["aurora_t"] = time.time()
        self.store.set(key, c)
        return c

    @staticmethod
    def trad_stale(x):
        """🪔 Звичаїв не знайшлось понад 3 год тому — час шукати знову."""
        return bool(x.get("done") and not x.get("trad") and x.get("trad_h") and time.time() - (x.get("trad_t") or 0) > 3 * 3600)

    def trad_searching(self, x):
        """🪔 Звичаї ще шукаються (чи от-от шукатимуться) — тоді «Шукаю…», а не «нічого не дали»."""
        busy = x.get("trad_busy") and time.time() - x["trad_busy"] < 600
        return bool(busy or not x.get("trad_h") or self.trad_stale(x) or (x.get("trad") and x.get("trad_v") != 2) or x.get("trad_folk") != 7)

    def extras_bg(self, d):
        t = getattr(self, "_extras_task", None)
        if t and not t.done():
            return

        async def go():
            try:
                await self.ensure_extras(d)
            except Exception:  # noqa: BLE001
                log.info("традиції/астрономія: збір не вдався", exc_info=True)
        try:
            self._extras_task = asyncio.get_running_loop().create_task(go())
        except RuntimeError:
            pass

    # ----- 🗓 контент-план (лише читаємо таблицю — ШІ в неї нічого не пише)
    CPLAN_DEFAULT = "https://docs.google.com/spreadsheets/d/1yni79g_IYhe1czePtvZgivrU8iSh2C9U/edit"

    def cplan_urls(self):
        v = self.store.get("cplan_urls")
        return v if isinstance(v, list) else [self.CPLAN_DEFAULT]

    FAKE_DAYS = ("день сайту", "день смм", "день блогу", "none")

    def purge_fake_days(self):
        """🧹 «день сайту / день СММ / день блогу» (і «None») я вигадав 05.12 з кольорових клітинок — таких днів не існує.
        Прибираємо всюди: з календаря тем (observances) і зі збереженого плану. Раз за запуск."""
        if getattr(self, "_fake_purged", False):
            return
        self._fake_purged = True
        try:
            self._oinit()
            with closing(self.store.db()) as con, con:
                ids = [r[0] for r in con.execute("SELECT rowid, title FROM observances")  # lower() у SQLite не знає кирилиці
                       if str(r[1] or "").strip().lower() in self.FAKE_DAYS]
                for i in ids:
                    con.execute("DELETE FROM observances WHERE rowid=?", (i,))
                n = len(ids)
            data = self.store.get("cplan_data") or {}
            clean = {k: [i for i in v if not i.get("mark") and str(i.get("title") or "").strip().lower() not in self.FAKE_DAYS]
                     for k, v in data.items()}
            clean = {k: v for k, v in clean.items() if v}
            if clean != data:
                self.store.set("cplan_data", clean)
            if n:
                log.info("прибрано вигаданих днів із календаря: %d", n)
        except Exception:  # noqa: BLE001
            log.warning("не вдалося прибрати вигадані дні", exc_info=True)

    async def ensure_cplan(self, force=False):
        """Завантажуємо .xlsx кожного плану (не частіше ніж раз на 3 год) і зберігаємо {дата: [теми]}."""
        from . import contentplan as CP
        self.purge_fake_days()
        if any(i.get("mark") for v in (self.store.get("cplan_data") or {}).values() for i in v):
            force = True  # у збереженому плані — хибні «день сайту / день СММ» (05.12): перечитуємо одразу
        wait = 3 * 3600 if self.store.get("cplan_data") else 600  # не вдалося — пробуємо знову за 10 хв, а не за 3 год
        if not force and time.time() - (self.store.get("cplan_t") or 0) < wait:
            return self.store.get("cplan_data") or {}
        merged, status = {}, []
        async with httpx.AsyncClient(timeout=30, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 OrionAI"}) as cl:
            for url in self.cplan_urls():
                for dl in CP.download_urls(url):
                    try:
                        r = await cl.get(dl)
                        if r.status_code != 200 or not r.content.startswith(b"PK"):
                            log.warning("контент-план: %s → HTTP %s, %s", dl, r.status_code, r.headers.get("content-type"))
                            status.append(f"{dl.split('/')[2]}: HTTP {r.status_code}, {(r.headers.get('content-type') or '?').split(';')[0]}")
                            continue
                        n0 = sum(len(v) for v in merged.values())
                        try:  # 💾 власна копія таблиці (остання версія) — на випадок, якщо доступ до неї зникне
                            keep = self.cplan_dir() / f"{CP.file_id(url)}.xlsx"
                            keep.write_bytes(r.content)
                        except Exception:  # noqa: BLE001
                            log.info("контент-план: копію не збережено", exc_info=True)
                        rep, cells = [], {}
                        # розбір великої таблиці (десятки аркушів) — в окремому потоці: інакше бот на кілька секунд
                        # «завмирає» і кнопки (зокрема «Назад») не відповідають
                        parsed = await asyncio.to_thread(CP.parse, r.content, rep, cells)
                        for day, items in parsed.items():
                            for it in items:
                                it["src"] = url
                            merged.setdefault(day, []).extend(items)
                        status.append(f"{dl.split('/')[2]}: ✅ завантажено, тем {sum(len(v) for v in merged.values()) - n0}")
                        self.store.set("cplan_sheets", rep[-40:])
                        self.store.set("cplan_cells", {"id": CP.file_id(url), "cells": cells})
                        log.info("контент-план, аркуші: %s", " | ".join(rep))
                        try:
                            import health
                            health.ok("cplan")
                        except Exception:  # noqa: BLE001
                            pass
                        break
                    except Exception as exc:  # noqa: BLE001
                        log.warning("контент-план: не вдалось завантажити %s", dl, exc_info=True)
                        try:
                            import health
                            health.fail("cplan", f"не завантажилась таблиця {dl[:80]}")
                        except Exception:  # noqa: BLE001
                            pass
                        status.append(f"{dl.split('/')[2]}: {type(exc).__name__}: {str(exc)[:80]}")
        try:  # 👤 постійні призначення (СММ — Олександр тощо): позначені дні без імені отримують виконавця рядка
            CP.fill_authors(merged)
        except Exception:  # noqa: BLE001
            log.info("контент-план: постійні призначення не застосовано", exc_info=True)
        log.info("контент-план: %d днів, %d тем", len(merged), sum(len(v) for v in merged.values()))
        prev = self.store.get("cplan_data") or {}
        # хибні «день сайту / день СММ» (кольорові клітинки, 05.12) — прибираємо мовчки, без «план змінився»
        prev = {k: [i for i in v if not i.get("mark")] for k, v in prev.items()}
        if merged:
            ch = await asyncio.to_thread(self.cplan_diff, prev, merged) if prev else []
            self._cplan_explained = await asyncio.to_thread(self.cplan_explain, prev, merged) if prev and ch else []
            if ch:
                hist = (self.store.get("cplan_hist") or [])[-30:]
                hist.append({"t": time.time(), "changes": ch[:40]})
                self.store.set("cplan_hist", hist)
                self._cplan_changes = ch
            self.store.set("cplan_data", merged)
            try:
                n = await asyncio.to_thread(self.cplan_sync, merged)
                if n:
                    log.info("контент-план: додано в календар днів: %d", n)
            except Exception:  # noqa: BLE001
                log.warning("контент-план: синхронізація з календарем", exc_info=True)
        elif not prev:
            self.store.set("cplan_data", {})
        self.store.set("cplan_t", time.time())
        self.store.set("cplan_status", status)
        return merged

    def cplan_screen(self, chat, ymd=None):  # noqa: C901
        """🗓 Контент-план як окремий календар (лише теми плану): місяць сіткою, під ним — теми обраного дня."""
        data = self.store.get("cplan_data") or {}
        today = self.today()
        sel = today
        if ymd and len(ymd) >= 6 and ymd.isdigit():
            try:
                sel = dt.date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8]) if len(ymd) == 8 else 1)
            except ValueError:
                pass
        day_mode = bool(ymd and len(ymd) == 8) or not ymd
        y, m = sel.year, sel.month
        prev = (dt.date(y, m, 1) - dt.timedelta(days=1)).strftime("%Y%m")
        nxt = (dt.date(y, m, 28) + dt.timedelta(days=5)).strftime("%Y%m")
        rows = [[("◀️ План: " + MONTHS[int(prev[4:]) - 1].lower(), self.cb("obcp", prev)),  # місяці — нагорі, щоб не ховались під «Показати ще»
                 (f"📆 {MONTHS[m - 1]} {y} ▾", self.cb("obcm", y)),
                 ("План: " + MONTHS[int(nxt[4:]) - 1].lower() + " ▶️", self.cb("obcp", nxt))],
                [("💬 Гасла до свят і сезонів", self.cb("slg"))]]
        week = []  # дати — по 3 в ряд (ширші за 7 вузьких), у кожній — день тижня
        summary = []
        red = self.host.extra.get("plugin", lambda pid: None)("red")
        gone = self.hidden_people()

        def initials(x, its):  # ✍️ перші літери виконавців дня (план + призначення «🗞 Редакції»)
            names = [i.get("author") for i in its]
            try:
                for pairs in (red.assigned(x.isoformat()) if red else {}).values():
                    names += [w for w, _where in pairs]
            except Exception:  # noqa: BLE001
                pass
            out = []
            for n in names:
                c = canon(n) if n else ""
                if c and c not in gone and c[:1].upper() not in out:
                    out.append(c[:1].upper())
            return out[:3]

        def plan_days(x, its):  # дні з плану, що вже є в календарі тем (картка дня їх показує) — рахуємо і на кнопці
            try:
                have = {self._tkey(i.get("title")) for i in its}
                return [r for r in self.obs_on(x) if r.get("source") == "Контент-план" and self._tkey(r.get("title")) not in have]
            except Exception:  # noqa: BLE001
                return []

        noai_ = bool(self.store.get("cplan_noai"))

        def found_days(x, its):  # теми дня, які бот знайшов сам (Вікіпедія, канали, ваші записи), без тих, що вже є в плані
            try:
                have = [i.get("title") for i in its]
                return [r for r in self.obs_on(x) if r["kind"] == "day" and r.get("source") != "Контент-план"
                        and r.get("title") and not self.in_titles(r["title"], have)]
            except Exception:  # noqa: BLE001
                return []

        found_n = 0
        for day in range(1, calendar.monthrange(y, m)[1] + 1):
            x = dt.date(y, m, day)
            its = data.get(x.isoformat(), [])
            its = its + [{"title": r["title"], "author": "", "where": ""} for r in plan_days(x, its)]
            # Telegram не дає зменшити шрифт кнопок — тому в клітинці лише вузькі знаки: С/Б/М замість емодзі (не обрізається)
            kinds = [CP_LETTER[w] for w in ("Сайт", "Блог", "Соцмережі") if any(i.get("where") == w for i in its)]
            mark = "ˣ" if len(kinds) == 3 else "".join(kinds)
            imp = IMP_MARK if any(self.db_imp_title(i.get("title")) for i in its) else ""
            found = [] if noai_ else found_days(x, its)
            found_n += len(found)  # 🔎 теми дня, які бот знайшов сам (не з плану) — теж позначаємо
            if not imp and any(r.get("imp_") or self.db_imp_title(r.get("title")) for r in found):
                imp = IMP_MARK
            suf = (imp + mark)[:2]
            # у клітинці — лише число (7 кнопок у ряд на телефоні вміщають 2–3 знаки); кількість і позначки — у тексті над календарем
            num = ((f"▹{day}" if x == today else f"›{day}" if (day_mode and x == sel) else f"{day}") + sub_count(len(its))
                   + (sup_count(len(found)) if found else "") + suf)
            ini = "".join(initials(x, its))  # виконавці — літерами на самій кнопці
            label = f"{WD[x.weekday()]} {num}" + (f" {ini}" if ini else "")  # день тижня — обов'язково, у кожній даті
            if x < today:  # минулі дні — без позначок (сам день лишається: торкнулись — видно, що там було)
                label = f"{WD[x.weekday()]} " + (f"›{day}" if (day_mode and x == sel) else f"{day}")
            elif not (its or found or ini):  # на день нічого: ні тем плану, ні тем дня, ні виконавців
                label += "❓"
            week.append((label, self.cb("obcp", x.strftime("%Y%m%d"))))
        rows += grid_rows(week)
        rest = fill_last(rows, [("📄 Файл", "url:" + self.cplan_urls()[0]), ("ℹ️ Стан", self.cb("obcps"))])
        rows.append(rest)  # може бути й порожнім — тоді прибираємо нижче (індекси rows[-2:-2] мають лишитися тими самими)
        rows.append([("« Теми дня", self.cb("obh", "m"))])
        month_n = sum(len(v) for k, v in data.items() if k.startswith(f"{y}-{m:02d}"))
        lines = [f"📋 <b>Контент-план · {MONTHS[m - 1]} {y}</b> · тем {month_n + found_n}"
                 + (f" (у файлі плану {month_n}, знайшов бот {found_n})" if found_n else ""),
                 "Біля числа — крихітні позначки: ˢ — на сайт · ᵇ — у блог · ᵐ — у соцмережі · ˣ — усе разом · ꜝ — важлива тема "
                 "(екологія, здоров'я, агро, енергетика, свята) · ₍₃₎ — скільки тем-завдань у плані · ⁽⁵⁾ — скільки тем дня знайшов бот сам (🤖) "
                 "(у режимі «без ШІ» не показується) · ❓ — на день ще нічого немає · ▹ — сьогодні · › — обраний день. Минулі дні — без позначок. Торкніться дня, щоб побачити план.", ""]
        if day_mode and self.host.is_admin(chat):  # ✏️ правки людини — у саму таблицю, з підтвердженням
            items_ = data.get(sel.isoformat(), [])
            # ✏️ правка тем — під однією кнопкою «Перепланувати»: там теми названі, а не пронумеровані олівці
            rows[-2:-2] = ([[("🔁 Перепланувати", self.cb("obcr", f"{sel:%Y%m%d}"))]] if items_ else []) + [
                [("➕ Тема", self.cb("obca", f"{sel:%Y%m%d}.topics")), ("➕ Сайт", self.cb("obca", f"{sel:%Y%m%d}.site")),
                 ("➕ Блог", self.cb("obca", f"{sel:%Y%m%d}.blog")), ("➕ Соцм.", self.cb("obca", f"{sel:%Y%m%d}.smm"))]]
        if day_mode:
            items = data.get(sel.isoformat(), [])
            try:  # теми днів, які бот знайшов сам, — частина зведення плану (і на рік уперед)
                obs = [r for r in self.obs_on(sel, chat) if r.get("title")]
            except Exception:  # noqa: BLE001
                obs = []
            if self.store.get("cplan_noai"):  # «без ШІ»: лише позначки з файлу контент-плану, нічого знайденого в інтернеті
                obs = [r for r in obs if r.get("source") == "Контент-план"]
            have_ = [i.get("title") for i in items]
            obs = [r for r in obs if not self.in_titles(r["title"], have_)]  # уже є в плані (хай і іншими словами) — не дублюємо
            lasting = [r for r in obs if r.get("kind") in ("week", "month", "year")]  # тижні/місяці/роки — не теми саме цього дня
            obs = [r for r in obs if r not in lasting]  # лічимо так само, як ⁽N⁾ на кнопці дня
            lines.append(f"<b>{'Сьогодні' if sel == today else f'{sel.day} {MONTHS_GEN[sel.month - 1]}'}, {WD[sel.weekday()]} · "
                         f"{len(items) + len(obs)}</b>")
            notes = Notes()
            try:
                known = [] if self.store.get("cplan_noai") else [r for r in self.obs_on(sel) if r.get("source") != "Контент-план" and str(r.get("url") or "").startswith("http")]
            except Exception:  # noqa: BLE001
                known = []
            order = sorted(enumerate(items, 1), key=lambda p: -self.db_imp_title(p[1].get("title")))  # ❗ важливе — першим
            gone = self.hidden_people()
            for k, it in order:
                if canon(it.get("author")) in gone:
                    it = {**it, "author": ""}
                im = self.db_imp_title(it.get("title"))
                lines.append(("‼️ " if im == 2 else "❗ " if im else "") + f"{k}. {esc(it['title'])}"
                             + (f" · ✍️ {DB.person(it['author'])}" if it.get("author") else "")
                             + (f" · {CP_ICON.get(it['where'], '📍')} {it['where']}" if it.get("where") else "") + self.cplan_sources(it, known, notes))
            if not items and not obs:
                lines.append("На цей день поки нічого: ні в файлі плану, ні серед знайдених тем дня.")
            if obs:  # одним списком із планом; 🤖 — знайшов бот (у плані такої теми немає)
                for k, r in enumerate(obs[:15], len(items) + 1):
                    lines.append(f"{k}. 🤖 " + self.obs_line(r, link=True))
                if len(obs) > 15:
                    lines.append(f"…і ще {len(obs) - 15}")
            if lasting:
                lines += ["", f"<b>⏳ Триває · {len(lasting)}</b>"] + [self.obs_line(r, link=True) for r in lasting[:8]]  # як і всюди: з посиланнями
            if day_mode:
                rp = next((r for r in rows if r and r[0][0] == "🔁 Перепланувати"), None)
                if rp is not None:  # в одному ряду, по дві: «🔁 Перепланувати» і «➕ Свій день»
                    rp.append(("➕ Свій день", self.cb("oba")))
                else:
                    rows.append([("➕ Свій день", self.cb("oba"))])
        noai = bool(self.store.get("cplan_noai"))
        rows.append([(("✅ " if noai else "▫️ ") + "Без ШІ: лише з файлу плану", self.cb("obcnoai"))])
        t = self.store.get("cplan_t")
        foot = (f"\n\n<i>Таблиця: оновлено {dt.datetime.fromtimestamp(t, self.host.tz).strftime('%d.%m %H:%M') if t else '—'}, "
                "перевіряю щопівгодини.</i>")
        # довгий день обрізаємо ДО підпису — інакше підпис «зникав» на днях з багатьма темами
        return html_cut("\n".join(lines), 4000 - len(foot)) + foot, [r for r in rows if r]

    def cplan_months(self, chat, year):
        """📆 Будь-який місяць контент-плану: 12 місяців року (✍️ N — скільки тем), рік — стрілками."""
        try:
            year = int(year)
        except (TypeError, ValueError):
            year = self.today().year
        data = self.store.get("cplan_data") or {}
        rows, line = [], []
        for mo in range(1, 13):
            n = sum(len(v) for k, v in data.items() if k.startswith(f"{year}-{mo:02d}"))
            line.append((MONTHS[mo - 1] + (f" ✍️{n}" if n else ""), self.cb("obcp", f"{year}{mo:02d}")))
            if len(line) == 3:
                rows.append(line)
                line = []
        rows.append([(f"◀️ {year - 1}", self.cb("obcm", year - 1)), ("Поточний місяць", self.cb("obcp")), (f"{year + 1} ▶️", self.cb("obcm", year + 1))])
        have = sorted({k[:7] for k in data})
        lines = [f"📆 <b>Контент-план · {year}</b>", "Оберіть місяць. ✍️N — скільки тем у плані на цей місяць.",
                 (f"У таблиці є місяці: {MONTHS[int(have[0][5:]) - 1].lower()} {have[0][:4]} — {MONTHS[int(have[-1][5:]) - 1].lower()} {have[-1][:4]}."
                  if have else "У таблиці поки немає жодного місяця.")]
        return "\n".join(lines), rows

    def cplan_sources(self, it, known, notes):
        """Джерела теми плану, як у «Сьогодні»: сайт, що підтверджує день (і ще до двох), плюс сама клітинка таблиці."""
        out = ""
        k = self._tkey(it["title"])
        r = next((r for r in known if self._tkey(r["title"]) == k or (len(k) > 8 and (k in self._tkey(r["title"]) or self._tkey(r["title"]) in k))), None)
        if r:
            host = str(r["url"]).split("/")[2].removeprefix("www.")
            out += notes.mark(r["url"], _src_label(r["url"], host))
            try:
                v = self.verified(r.get("id")) or {}
            except Exception:  # noqa: BLE001
                v = {}
            out += "".join(notes.mark(u, h) for u, h in (v.get("urls") or [])[:2] if u != r["url"])
        url = it.get("src") or (self.cplan_urls() or [""])[0]
        return out + notes.mark(url, "таблиця")

    # ----- ✏️ правки контент-плану людиною (ШІ нічого не вписує): правка → перегляд «було/стане» → підтвердження → запис
    def _cp_item(self, ymd, k):
        d = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}"
        items = (self.store.get("cplan_data") or {}).get(d, [])
        return items[k] if 0 <= k < len(items) else None

    def cplan_setup_text(self):
        from . import gsheets as G
        em = G.email()
        return ("✏️ <b>Редагування контент-плану</b>\n\nЩоб правки потрапляли просто в таблицю, потрібно один раз:\n"
                "1. У Google Диску відкрити файл → «Файл» → «Зберегти як Google Таблицю» і надіслати мені нове посилання.\n"
                "2. Додати в Railway змінну <code>GOOGLE_SERVICE_ACCOUNT_JSON</code> — ключ сервісного акаунта Google (Sheets API).\n"
                + (f"3. Поділитися таблицею з <code>{esc(em)}</code> як редактор.\n" if em else
                   "3. Поділитися таблицею з адресою сервісного акаунта (бот покаже її, щойно ключ буде доданий) як редактор.\n")
                + "\nБот змінює лише ту клітинку, яку ви відредагували, і тільки після вашого «✅ Зберегти».")

    def cplan_replan(self, chat, ymd):
        """🔁 Перепланувати день: кожна тема плану — кнопкою з її назвою; торкнулись — правите саме її."""
        ymd = ymd if ymd and len(ymd) == 8 and ymd.isdigit() else self.today().strftime("%Y%m%d")
        back = [[("« План дня", self.cb("obcp", ymd))]]
        if not self.host.is_admin(chat):
            return "Правити план можуть лише адміністратори.", back
        day = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:]}"
        items = (self.store.get("cplan_data") or {}).get(day, [])
        if not items:
            return f"🔁 <b>Перепланувати · {ymd[6:]}.{ymd[4:6]}</b>\n\nНа цей день у плані порожньо.", back
        rows = []
        for k, it in enumerate(items[:20]):
            t = str(it.get("title") or "")
            t = t if len(t) <= 30 else t[:29].rstrip() + "…"
            who = f" · {canon(it['author'])}" if it.get("author") else ""
            where = f"{CP_ICON.get(it['where'], '📍')} " if it.get("where") else ""
            rows.append([(f"✏️ {where}{t}{who}"[:60], self.cb("obce", f"{ymd}.{k}"))])
        return (f"🔁 <b>Перепланувати · {ymd[6:]}.{ymd[4:6]}</b>\n\nОберіть тему, яку змінити або прибрати. "
                "Правка йде просто в таблицю — лише після вашого «✅ Зберегти»."), rows + back

    async def cplan_edit_route(self, chat, a, x):
        from . import gsheets as G
        if not self.host.is_admin(chat):
            return "Правити план можуть лише адміністратори", None
        if not G.creds():
            return None, (self.cplan_setup_text(), [[("« Контент-план", self.cb("obcp"))]])
        ymd, _, rest = (x or "").partition(".")
        back = [[("« План дня", self.cb("obcp", ymd))]]
        if a == "obce":
            it = self._cp_item(ymd, int(rest or 0))
            if not it or not it.get("cell"):
                return "Не знайшов цю тему в таблиці — оновіть план", None
            self.ask(chat, "obce", {"op": "edit", "ymd": ymd, "k": int(rest)})
            return None, (f"✏️ <b>Правка теми</b>\nЗараз у таблиці: <code>{esc(it['orig'])}</code>\n\n"
                          "Надішліть новий текст (як у таблиці, напр. «Назва - Автор»).",
                          [[("🗑 Прибрати цю тему", self.cb("obcd", x))]] + back)
        if a == "obca":
            self.ask(chat, "obce", {"op": "add", "ymd": ymd, "slot": rest or "topics"})
            where = {"topics": "теми дня", "site": "рядка «Сайт»", "blog": "рядка «Блог»", "smm": "рядка «Соцмережі»"}.get(rest, "теми дня")
            return None, (f"➕ <b>Нова тема для {where}</b> · {ymd[6:8]}.{ymd[4:6]}\nНадішліть текст (напр. «Назва - Автор»).", back)
        if a == "obcd":
            it = self._cp_item(ymd, int(rest or 0))
            if not it:
                return "Не знайдено", None
            self._cpe = {**getattr(self, "_cpe", {}), chat: {"op": "del", "ymd": ymd, "k": int(rest), "new": None}}
            return None, (f"🗑 Прибрати з таблиці тему\n<code>{esc(it['orig'])}</code>?",
                          [[("✅ Так, прибрати з таблиці", self.cb("obcw")), ("✖️ Ні", self.cb("obcx", ymd))]])
        if a == "obcx":
            getattr(self, "_cpe", {}).pop(chat, None)
            self.host.cancel_input(chat)
            return "Скасовано", self.cplan_screen(chat, ymd)
        if a == "obcw":
            p = getattr(self, "_cpe", {}).pop(chat, None)
            if not p:
                return "Немає правки для збереження", None
            return await self.cplan_write(chat, p)
        return None, self.cplan_screen(chat, ymd)

    def cplan_preview(self, chat, p):
        was = ""
        if p["op"] in ("edit", "del"):
            it = self._cp_item(p["ymd"], p["k"]) or {}
            was = it.get("orig", "")
        self._cpe = {**getattr(self, "_cpe", {}), chat: p}
        text = ("✏️ <b>Перевірте правку перед записом у таблицю</b>\n\n" + (f"Було: <code>{esc(was)}</code>\n" if was else "")
                + f"Стане: <code>{esc(p['new'])}</code>")
        return text, [[("✅ Зберегти в таблицю", self.cb("obcw")), ("✖️ Скасувати", self.cb("obcx", p["ymd"]))]]

    async def cplan_write(self, chat, p):
        from . import contentplan as CP, gsheets as G
        meta = self.store.get("cplan_cells") or {}
        sid = meta.get("id") or CP.file_id(self.cplan_urls()[0])
        d = f"{p['ymd'][:4]}-{p['ymd'][4:6]}-{p['ymd'][6:8]}"
        try:
            if p["op"] == "add":
                cell = (meta.get("cells") or {}).get(d, {}).get(p.get("slot") or "topics")
                if not cell:
                    return "Не знайшов клітинку цього дня в таблиці", None
                cur = await G.get_cell(sid, *cell)
                await G.set_cell(sid, *cell, (cur + "\n" if cur.strip() else "") + p["new"])
            else:
                it = self._cp_item(p["ymd"], p["k"])
                if not it:
                    return "Тема вже змінилась — оновіть план", None
                cur = await G.get_cell(sid, *it["cell"])  # свіжий вміст: не затираємо чужих правок
                new, ok = CP.replace_line(cur, it["orig"], p["new"])
                if not ok:
                    return "⚠️ У таблиці цей рядок уже змінили — оновіть план і спробуйте ще раз", self.cplan_screen(chat, p["ymd"])
                await G.set_cell(sid, *it["cell"], new)
        except Exception as exc:  # noqa: BLE001
            log.warning("контент-план: запис", exc_info=True)
            return None, (f"⚠️ Не вдалося записати: {esc(str(exc)[:200])}\n\n" + self.cplan_setup_text(), [[("« План дня", self.cb("obcp", p["ymd"]))]])
        await self.ensure_cplan(force=True)
        return "✅ Записано в таблицю", self.cplan_screen(chat, p["ymd"])

    def cplan_status(self, chat):
        """ℹ️ Технічний стан завантаження: відповіді Google, аркуші, остання зміна."""
        data = self.store.get("cplan_data") or {}
        t = self.store.get("cplan_t")
        lines = ["ℹ️ <b>Контент-план · стан</b>", "Лише читаю таблицю — нічого в неї не пишу.", "",
                 f"Останнє завантаження: {dt.datetime.fromtimestamp(t, self.host.tz).strftime('%d.%m %H:%M') if t else 'ще не було'}"]
        lines += ["  " + esc(x) for x in self.store.get("cplan_status") or []]
        lines.append(f"Розібрано днів: {len(data)}, тем: {sum(len(v) for v in data.values())}")
        hist = self.store.get("cplan_hist") or []
        if hist:
            lines.append(f"Остання зміна: {dt.datetime.fromtimestamp(hist[-1]['t'], self.host.tz).strftime('%d.%m %H:%M')} · змін {len(hist[-1]['changes'])}")
        sheets = self.store.get("cplan_sheets") or []
        if sheets:
            lines += ["", "<b>Аркуші</b>:"] + [esc(x) for x in sheets[-40:]]
        return html_cut("\n".join(lines), 4000), [[("🔄 Завантажити зараз", self.cb("obcpr")), ("🔗 Змінити посилання", self.cb("obcu"))],
                                                    [("« Контент-план", self.cb("obcp"))]]

    DAYLIKE_RE = re.compile(r"(?i)\b(?:день|дня|тиждень|місяць|місячник|рік|свято|декада|ніч|година)\b")

    def cplan_sync(self, data):
        """📅 Дні з контент-плану → у календар (від учора на рік уперед), якщо такого дня там ще немає. Джерело — «контент-план»."""
        self._oinit()
        t0 = self.today()
        lo, hi = (t0 - dt.timedelta(days=1)).isoformat(), (t0 + dt.timedelta(days=400)).isoformat()
        added = 0
        for day, items in data.items():
            if not (lo <= day <= hi):
                continue
            d = dt.date.fromisoformat(day)
            have = [self._tkey(r["title"]) for r in self.obs_on(d)]
            for it in items:
                if it.get("mark") or str(it.get("title") or "").strip().lower() in self.FAKE_DAYS:
                    continue  # позначка сайту/СММ — завдання за темою клітинки, а не «день»
                if not self.DAYLIKE_RE.search(it["title"]):
                    continue  # статті для сайту/соцмереж без назви дня — це завдання, не дні
                k = self._tkey(it["title"])
                if any(k == h or (len(k) > 8 and (k in h or h in k)) for h in have):
                    continue
                if self.obs_add(it["title"], kind_of(it["title"]), day, day, 0, "Контент-план", it.get("src") or self.cplan_urls()[0]):
                    added += 1
                    have.append(k)
        return added

    def cplan_dir(self):
        from pathlib import Path
        p = Path(getattr(self, "dir", None) or ".") / "contentplan"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @staticmethod
    def cplan_diff(old, new):
        """Що змінилось у плані (від учора й далі): [("+"|"−", дата, тема)]."""
        since = (dt.date.today() - dt.timedelta(days=1)).isoformat()
        key = lambda i: f"{i['title']} · ✍️ {i['author']}" if i.get("author") else i["title"]  # noqa: E731
        out = []
        for day in sorted(set(old) | set(new)):
            if day < since:
                continue
            a = [key(i) for i in old.get(day, [])]
            b = [key(i) for i in new.get(day, [])]
            out += [("+", day, x) for x in b if x not in a] + [("−", day, x) for x in a if x not in b]
        return out

    @staticmethod
    def cplan_explain(old, new):
        """Які САМЕ зміни в плані (від учора й далі): [(значок, що сталося, день, текст)] — додано, видалено, змінився виконавець,
        змінився текст, перенесено на інший день, з'явилась примітка («(…)» чи «*…» у темі)."""
        import difflib
        since = (dt.date.today() - dt.timedelta(days=1)).isoformat()
        days = [d for d in sorted(set(old) | set(new)) if d >= since]
        gone, came, out = [], [], []
        note_rx = re.compile(r"\s*(?:\(([^)]{2,})\)|\*\s*(.+))\s*$")

        def base(t):
            return note_rx.sub("", t or "").strip().lower()
        for day in days:
            a = [dict(i) for i in old.get(day, [])]
            b = [dict(i) for i in new.get(day, [])]
            for x in list(b):  # без змін
                same = next((y for y in a if y["title"] == x["title"] and (y.get("author") or "") == (x.get("author") or "")), None)
                if same:
                    a.remove(same)
                    b.remove(x)
            for x in list(b):  # той самий текст — інший виконавець
                y = next((y for y in a if y["title"] == x["title"]), None)
                if y:
                    a.remove(y)
                    b.remove(x)
                    out.append(("👤", f"виконавець: {y.get('author') or '—'} → {x.get('author') or '—'}", day, x["title"]))
            for x in list(b):  # з'явилась примітка
                y = next((y for y in a if base(y["title"]) == base(x["title"]) and note_rx.search(x["title"])
                          and not note_rx.search(y["title"])), None)
                if y:
                    a.remove(y)
                    b.remove(x)
                    out.append(("📝", "з'явилась примітка", day, x["title"]))
            for x in list(b):  # змінено текст (схожий)
                y = max(a, key=lambda y: difflib.SequenceMatcher(None, base(y["title"]), base(x["title"])).ratio(), default=None)
                if y and difflib.SequenceMatcher(None, base(y["title"]), base(x["title"])).ratio() >= 0.6:
                    a.remove(y)
                    b.remove(x)
                    out.append(("✏️", f"змінено текст (було: «{y['title'][:60]}»)", day, x["title"]))
            gone += [(day, y) for y in a]
            came += [(day, x) for x in b]
        for day, x in list(came):  # перенесено на інший день
            hit = next(((d, y) for d, y in gone if d != day and y["title"] == x["title"]), None)
            if hit:
                gone.remove(hit)
                came.remove((day, x))
                out.append(("↔️", f"перенесено з {hit[0][8:]}.{hit[0][5:7]}", day, x["title"]))
        out += [("➕", "додано", d, x["title"] + (f" · ✍️ {x['author']}" if x.get("author") else "")) for d, x in came]
        out += [("➖", "видалено", d, y["title"] + (f" · ✍️ {y['author']}" if y.get("author") else "")) for d, y in gone]
        return sorted(out, key=lambda c: c[2])

    async def cplan_watch(self):
        """👁 Стежимо за таблицею: щопівгодини завантажуємо й повідомляємо адміністраторам, що змінилось."""
        await asyncio.sleep(90)
        while True:
            await __import__('sleepgate').wait()  # 😴 у режимі сну — лише після пробудження
            try:
                self._cplan_changes, self._cplan_explained = [], []
                await self.ensure_cplan(force=True)
                ch = getattr(self, "_cplan_changes", [])
                if ch:
                    text, rows = self.cplan_change_msg(getattr(self, "_cplan_explained", []) or
                                                       [("➕" if s == "+" else "➖", "додано" if s == "+" else "видалено", d, x) for s, d, x in ch])
                    for uid in dict.fromkeys(self.host.admins()):
                        await self.host.notify(uid, text, rows)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.warning("контент-план: стеження", exc_info=True)
            await asyncio.sleep(1800)

    def cplan_change_msg(self, ex):
        """Сповіщення «Контент-план змінився»: що саме сталося з кожною темою + кнопки на змінені дні (як «Сьогодні»)."""
        lines = ["🗓 <b>Контент-план змінився</b>", ""]
        for icon, what, day, x in ex[:25]:
            lines.append(f"{icon} <b>{day[8:]}.{day[5:7]}</b> · {esc(x[:90])}\n    <i>{esc(what)}</i>")
        if len(ex) > 25:
            lines.append(f"… ще змін: {len(ex) - 25}")
        try:
            lines.append(f'\n<a href="{esc(self.cplan_urls()[0])}">Відкрити таблицю</a>')
        except Exception:  # noqa: BLE001
            pass
        days = list(dict.fromkeys(d for _i, _w, d, _x in ex))[:9]
        btn = [(("Сьогодні" if d == self.today().isoformat() else f"{d[8:]}.{d[5:7]}"), self.cb("obdy", d.replace("-", ""))) for d in days]
        rows = [btn[i:i + 3] for i in range(0, len(btn), 3)] + [[("📋 Контент-план", self.cb("obcp"))]]
        return "\n".join(lines)[:4000], rows

    def cplan_bg(self):
        t = getattr(self, "_cplan_task", None)
        if t and not t.done():
            return

        async def go():
            try:
                await self.ensure_cplan()
            except Exception:  # noqa: BLE001
                log.info("контент-план: збій", exc_info=True)
        try:
            self._cplan_task = asyncio.get_running_loop().create_task(go())
        except RuntimeError:
            pass

    def hidden_people(self):
        """Люди з «🗞 Редакції», яких заархівували (вже не працюють) або видалили (додані помилково) — їх не показуємо в плані."""
        red = self.host.extra.get("plugin", lambda pid: None)("red")
        try:
            import names as N
            return ({canon(n) for n in red.people_off("archived") + red.people_off("removed")} if red else set()) | set(N.EXCLUDE)
        except Exception:  # noqa: BLE001
            return set()

    def cplan_on(self, d):
        return (self.store.get("cplan_data") or {}).get(d.isoformat(), [])

    @staticmethod
    def _tkey(t):
        k = re.sub(r"[^a-zа-яіїєґ0-9]+", " ", clean_title(t).lower()).strip()
        for a, b in SAME_DAY:  # одне свято різними назвами — один ключ
            k = re.sub(a, b, k)
        return k

    TOPIC_FILLER = {"всесвітній", "міжнародний", "всеукраїнський", "національний", "європейський", "день", "дня", "свято",
                    "україні", "україна", "в", "у", "та", "і", "й", "до", "з", "для", "або", "на", "оон"}

    @classmethod
    def _tstems(cls, t):
        return {w[:6] for w in re.findall(r"[a-zа-яіїєґ0-9']+", (cls._tkey(t) or "").lower()) if w not in cls.TOPIC_FILLER and len(w) > 1}

    @classmethod
    def same_topic(cls, a, b):
        """Одна й та сама тема різними словами: «Всесвітній день української хустки» = «День української хустки»."""
        if cls._tkey(a) == cls._tkey(b):
            return True
        x, y = cls._tstems(a), cls._tstems(b)
        if not x or not y:
            return False
        small, big = (x, y) if len(x) <= len(y) else (y, x)
        return len(small & big) >= max(1, len(small)) and len(small) >= min(2, len(big))  # одна назва цілком у другій

    def in_titles(self, title, titles):
        return any(self.same_topic(title, t) for t in titles)

    def holidays_bg(self):
        """Звірка рухомих свят — у фоні (пошук займає час), не частіше ніж раз на 6 год."""
        if time.time() - (getattr(self, "_hol_t", 0) or 0) < 6 * 3600:
            return
        self._hol_t = time.time()

        async def go():
            try:
                await self.ensure_holidays()
            except Exception:  # noqa: BLE001
                log.info("свята: звірка не вдалася", exc_info=True)
        try:
            asyncio.get_running_loop().create_task(go())
        except RuntimeError:
            pass

    def clean_db_titles(self):
        """Разово: вичистити вже збережені назви (сутності, пояснення з Вікіпедії, крапки перед роком)."""
        if self.store.get("titles_clean_v") == 1:
            return
        self._oinit()
        with closing(self.store.db()) as con, con:
            for rid, t in con.execute("SELECT id, title FROM observances").fetchall():
                c = clean_title(t)
                if c != t and len(c) >= 5:
                    con.execute("UPDATE observances SET title=? WHERE id=?", (c[:160], rid))
        self.store.set("titles_clean_v", 1)

    def obs_add(self, title, kind, start, finish, yearly, source, url="", owner=0):
        """Нова тема. Затінена (прихована) раніше не повертається: ключ той самий, INSERT OR IGNORE."""
        self._oinit()
        title = clean_title(title)[:160]
        if len(title) < 5:
            return None
        key = normalize(title)[:80] + "|" + start + (f"|u{owner}" if owner else "")
        with closing(self.store.db()) as con, con:
            cur = con.execute("INSERT OR IGNORE INTO observances(title,kind,start,finish,yearly,source,url,added,key,owner) VALUES(?,?,?,?,?,?,?,?,?,?)",
                              (title, kind, start, finish, int(yearly), source[:120], url[:500], time.time(), key, int(owner or 0)))
            return cur.lastrowid if cur.rowcount else None

    def obs_set(self, oid, **kw):
        with closing(self.store.db()) as con, con:
            con.execute(f"UPDATE observances SET {', '.join(k + '=?' for k in kw)} WHERE id=?", (*kw.values(), int(oid)))

    def favs(self, chat):
        if not chat:
            return set()
        self._oinit()
        with closing(self.store.db()) as con:
            return {r[0] for r in con.execute("SELECT oid FROM obs_fav WHERE user=?", (int(chat),))}

    def fav_toggle(self, chat, oid):
        with closing(self.store.db()) as con, con:
            if con.execute("DELETE FROM obs_fav WHERE user=? AND oid=?", (int(chat), int(oid))).rowcount:
                return False
            con.execute("INSERT INTO obs_fav(user, oid) VALUES(?,?)", (int(chat), int(oid)))
            return True

    # ----- довідник дня (події, народились, іменини…)
    def db_add(self, md, cat, text, url="", owner=0):
        text = re.sub(r"\s+", " ", __import__("html").unescape(text or "").replace("\xa0", " ")).strip()[:220]
        if len(text) < 3:
            return None
        key = f"{cat}|{md}|{normalize(text)[:90]}" + (f"|u{owner}" if owner else "")
        with closing(self.store.db()) as con, con:
            cur = con.execute("INSERT OR IGNORE INTO daybook(md,cat,text,url,owner,added,key) VALUES(?,?,?,?,?,?,?)",
                              (md, cat, text, url[:300], int(owner or 0), time.time(), key))
            return cur.lastrowid if cur.rowcount else None

    def db_items(self, md, cat, chat=None, hidden=False):
        self._oinit()
        with closing(self.store.db()) as con:
            rs = [dict(r) for r in con.execute("SELECT * FROM daybook WHERE md=? AND cat=? AND hidden=? AND owner IN (0, ?) ORDER BY owner DESC, id",
                                               (md, cat, 1 if hidden else 0, int(chat or 0)))]
        if cat == "trad" and not hidden:  # 🪔 звичаї — лише давні народні: сучасне (військові збори, «вшанування бійця») не показуємо
            rs = [r for r in rs if r.get("owner") or not self.MODERN_RE.search(r.get("text") or "")]
        out, seen = [], set()  # одне й те саме свято з двох джерел (Святвечір / Святий Вечір) — один пункт; спершу ваш запис
        for r in rs:
            k = DB.canon(DB.clean_text(r.get("text") or ""))
            if k and k in seen:
                continue
            seen.add(k)
            out.append(r)
        return out

    @staticmethod
    def db_imp(it):
        """❗ Важливість пункту: ручна позначка, інакше — автоматично за темою (екологія, здоров'я, агро, енергетика)."""
        v = it.get("imp")
        return int(v) if v is not None else (1 if DB.IMPORTANT_RE.search(it.get("text") or "") or DB.VERY_RE.search(it.get("text") or "") else 0)

    def db_line(self, it, notes=None):
        """Пункт списку дня: ❗ (якщо наша тема) + текст + джерело-гіперпосилання одразу після речення."""
        mark = "❗ " if self.db_imp(it) else ""
        src = ""
        if notes is not None:
            src = notes.mark(it.get("url"), _src_label(it.get("url"))) if str(it.get("url") or "").startswith("http") else \
                (" · <i>ваш запис</i>" if it.get("owner") else "")
        raw_ = __import__("html").unescape(it["text"] or "").replace("\xa0", " ")  # «1492&nbsp;—» з Вікіпедії → «1492 —»
        text = DB.clean_text(re.sub(r"\s*\([^)]*[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af][^)]*\)", "", raw_))  # ієрогліфи в дужках — геть
        if text.count("[") != text.count("]"):  # уламки посилань «]», «[» з вікі-розмітки — геть (як у DX.tidy)
            text = re.sub(r"\s{2,}", " ", text.replace("[", " ").replace("]", " ")).strip(" ,;:")
        emo = (DB.topic_emoji(text) + " " if it.get("cat") in ("born", "died", "history", "discover")
               else DB.lore_emoji(text, "🌿" if it.get("cat") == "lore" else "🪔") + " " if it.get("cat") in ("lore", "trad") else "")
        body = esc(text)
        if mark and notes is not None:  # ❗ наша тема — жирним (у списку ще й цитатою)
            body = f"<b>{body}</b>"
        return ("👤 " if it.get("owner") else "") + mark + emo + body + src

    def db_get(self, iid):
        with closing(self.store.db()) as con:
            r = con.execute("SELECT * FROM daybook WHERE id=?", (int(iid),)).fetchone()
        return dict(r) if r else None

    def db_set(self, iid, **kw):
        with closing(self.store.db()) as con, con:
            con.execute(f"UPDATE daybook SET {', '.join(k + '=?' for k in kw)} WHERE id=?", (*kw.values(), int(iid)))

    def can_edit(self, chat, owner):
        """Спільне редагують усі; особисте — лише той, хто його створив."""
        return not owner or int(owner) == int(chat or 0)

    def obs_on(self, d: dt.date, chat=None, hidden=False):
        """Теми, що припадають на дату d (дні цієї дати + тижні/місяці/роки, що тривають): спільні й особисті цієї людини.
        Порядок: ‼️ дуже важливі, ❗ важливі, ⭐ обрані, далі решта."""
        self._oinit()
        md, ymd = d.strftime("%m-%d"), d.isoformat()
        with closing(self.store.db()) as con:
            rows = [dict(r) for r in con.execute("SELECT * FROM observances WHERE hidden=? AND owner IN (0, ?)", (1 if hidden else 0, int(chat or 0)))]
        fav = self.favs(chat)
        out = []
        for r in rows:
            if r["yearly"]:
                a, b = r["start"][-5:], r["finish"][-5:]
                hit = (a <= md <= b) if a <= b else (md >= a or md <= b)
            else:
                hit = r["start"] <= ymd <= r["finish"]
            if hit:
                out.append(r)
        order = {"day": 0, "week": 1, "month": 2, "year": 3}
        for r in out:
            r["imp_"] = DB.importance(r)
            r["fav"] = r["id"] in fav
        out = sorted(out, key=lambda r: (order.get(r["kind"], 9), -r["imp_"], not r["fav"], not r.get("owner"), r["title"]))
        seen, uniq = set(), []  # «Святвечір» і «Святий Вечір» — одне свято: лишаємо перший (важливіший / свій) запис
        for r in out:
            k = (r["kind"], self._tkey(r["title"]))
            if k in seen:
                continue
            seen.add(k)
            uniq.append(r)
        return self.dedupe_days(uniq)

    def dedupe_days(self, rows):
        """Кожне свято — окремим рядком і один раз. «День святого Миколая та День ЗСУ» — це ДВА різні свята, які журналісти
        часто поєднують: розбиваємо на окремі (тих, яких ще немає), а спільний рядок не показуємо.
        «День святого Миколая» і «Всесвітній день святого Миколая» — те саме (лишаємо перший, важливіший)."""
        def parts(t):
            ps = [x.strip() for x in re.split(r"\s+(?:та|і|й|and)\s+(?=день\b|свят|міжнар|всесвіт)", clean_title(t), flags=re.I) if x.strip()]
            return ps if len(ps) > 1 else []
        keep = []
        for r in rows:
            if r["kind"] == "day" and parts(r["title"]):
                others = [o["title"] for o in rows if o is not r and o["kind"] == "day" and not parts(o["title"])]
                for p_ in parts(r["title"]):  # якого зі свят ще немає окремо — додаємо окремим рядком (з тими ж джерелами)
                    if not any(self.same_topic(p_, o) for o in others) and \
                            not any(k["kind"] == "day" and self.same_topic(p_, k["title"]) for k in keep):
                        keep.append(dict(r, title=p_))
                continue
            if r["kind"] == "day" and any(k["kind"] == "day" and self.same_topic(r["title"], k["title"]) for k in keep):
                continue
            keep.append(r)
        return keep

    def obs(self, oid):
        self._oinit()
        with closing(self.store.db()) as con:
            r = con.execute("SELECT * FROM observances WHERE id=?", (int(oid),)).fetchone()
        if not r:
            return None
        r = dict(r)
        r["imp_"] = DB.importance(r)
        return r

    # ----- збирання
    async def fetch_wiki_day(self, d: dt.date, client=None):
        page = f"{d.day} {MONTHS_GEN[d.month - 1]}"
        url = "https://uk.wikipedia.org/w/api.php"
        params = {"action": "parse", "page": page, "prop": "wikitext", "format": "json", "formatversion": "2", "redirects": "1", "maxlag": "5"}
        own = client is None
        c = client or httpx.AsyncClient(timeout=20, headers={"User-Agent": "OrionAI-Newsroom/2.1 (https://github.com/scathlast-code/OrionAI; Telegram bot calendar) httpx", "Accept": "application/json"})
        try:
            r = await c.get(url, params=params)
            if r.status_code == 429 or "json" not in r.headers.get("content-type", ""):
                # Вікіпедія відповіла не JSON (обмеження частоти чи блок) — це не «порожній день», а збій: хай вирішує prefetch
                raise RuntimeError(f"HTTP {r.status_code}, {r.headers.get('content-type', '?')}")
            wt = (r.json().get("parse") or {}).get("wikitext") or ""
        finally:
            if own:
                await c.aclose()
        n = 0
        url = f"https://uk.wikipedia.org/wiki/{page.replace(' ', '_')}"
        for title, flag in parse_wikitext(wt, bool(self.store.get("obs_countries"))):
            if self.obs_add(title, kind_of(title), d.strftime("%m-%d"), d.strftime("%m-%d"), 1, f"Вікіпедія {flag}", url):
                n += 1
        anchors = {"history": "#Події", "born": "#Народились", "died": "#Померли", "names": "#Іменини", "lore": ""}
        for cat, items in DB.parse_sections(wt).items():
            for txt in items[:80]:
                self.db_add(d.strftime("%m-%d"), cat, txt, url + anchors.get(cat, ""))
        return n

    async def prefetch(self, days=366, refresh_days=180):
        """Усі 366 дат року одразу (дні повторюються щороку, тож це покриває й наступні роки).
        Повторно дата оновлюється раз на refresh_days днів — щоб підхопити правки Вікіпедії."""
        done = self.store.get("obs_fetched_at") or {}
        if isinstance(done, list):
            done = {k: time.time() for k in done}
        if (self.store.get("obs_fetch_v") or 1) < FETCH_V:  # нові розділи — перечитуємо рік (старе не дублюється)
            done = {}
            self.store.set("obs_fetched_at", done)
            self.store.set("obs_fetch_v", FETCH_V)
        now, n = time.time(), 0
        t0 = self.today()
        order = [t0 + dt.timedelta(days=i) for i in range(366)]          # спершу найближчі
        seen = set()
        fails, first_err = 0, ""
        async with httpx.AsyncClient(timeout=20, headers={"User-Agent": "OrionAI-Newsroom/2.1 (https://github.com/scathlast-code/OrionAI; Telegram bot calendar) httpx", "Accept": "application/json"}) as c:
            for d in order[:days]:
                key = d.strftime("%m-%d")
                if key in seen or now - float(done.get(key, 0)) < refresh_days * 86400:
                    continue
                seen.add(key)
                try:
                    n += await self.fetch_wiki_day(d, c)
                    done[key] = now
                    fails = 0
                    if len(seen) % 20 == 0:
                        self.store.set("obs_fetched_at", done)
                except Exception as exc:  # noqa: BLE001
                    fails += 1
                    first_err = first_err or f"{key}: {exc}"
                    if fails >= 5:  # Вікіпедія зараз не відповідає — не засмічуємо журнал 366 рядками, спробуємо згодом
                        log.warning("wiki: 5 збоїв поспіль (перший — %s); календар допишеться пізніше", first_err)
                        break
                    await asyncio.sleep(3 * fails)
                await asyncio.sleep(1.0)
            if t0.year % 4 and "02-29" not in done:                       # 29 лютого — з високосного року
                try:
                    n += await self.fetch_wiki_day(dt.date(2028, 2, 29), c)
                    done["02-29"] = now
                except Exception:  # noqa: BLE001
                    pass
        self.store.set("obs_fetched_at", done)
        return n

    def obs_coverage(self):
        done = self.store.get("obs_fetched_at") or {}
        return len(done) if isinstance(done, dict) else len(done)

    def scan_post(self, text, source, url=""):
        """Шукає в дописі «Сьогодні — Всесвітній день …» тощо. Без ШІ."""
        if not text or not re.search(r"(?i)\b(день|тиждень|місячник|місяць|рік)\b", text):
            return 0
        low = text.lower()
        n = 0
        d = self.today()
        for m in POST_RE.finditer(text):
            title = m.group(1).strip()
            ctx = low[max(0, m.start() - 60): m.start() + 5]
            if not (re.search(r"сьогодні|сегодня|today|відзнача|триває|стартує|починається", ctx) or
                    re.match(r"(?i)(всесвітн|міжнародн|всеукраїнськ|європейськ)", title)):
                continue
            k = kind_of(title)
            if k == "day":
                a = b = d.strftime("%m-%d")
                yearly = 1
            else:
                a, b, yearly = d.isoformat(), (d + dt.timedelta(days=6 if k == "week" else 29 if k == "month" else 364)).isoformat(), 0
            if self.obs_add(title[:1].upper() + title[1:], k, a, b, yearly, f"канал: {source}"[:120], url):
                n += 1
        return n

    # ----- екрани
    def sourced(self, r):
        """Чи є в теми джерело: посилання, підтвердження з інтернету або це запис людини. Без джерела — не показуємо."""
        if r.get("owner") or str(r.get("url") or "").startswith("http"):
            return True
        v = self.verified(r.get("id"))
        return bool(v and v.get("urls"))

    def obs_line(self, r, with_dates=False, link=False, notes=None):
        span = ""
        if with_dates or r["kind"] != "day":
            fmt = lambda x: ".".join(reversed(x.split("-")[-2:]))
            span = f" · {fmt(r['start'])}" + (f"–{fmt(r['finish'])}" if r["finish"] != r["start"] else "")
        imp = r.get("imp_", DB.importance(r))
        marks = DB.IMP_MARK.get(imp, "") + ("⭐" if r.get("fav") else "") + ("👤" if r.get("owner") else "")
        title = esc(clean_title(r["title"]))
        notes = notes if notes is not None else Notes()  # джерело — завжди, на кожному екрані
        if notes is not None:  # 📎 джерела — у зносці під списком; ✅/⚠️ — скільки незалежних ресурсів підтверджують
            v = self.verified(r.get("id")) if not r.get("owner") else None
            check = (f" ✅{v['n']}" if v["n"] >= 2 else " ⚠️1") if v and (v.get("urls") or r.get("url")) else ""
            if r.get("source") == "Контент-план":
                try:
                    src = " · " + self.cplan_ref(dt.date.fromisoformat(r["start"]) if len(r["start"]) == 10 else self.today())
                except ValueError:
                    src = " · " + self.cplan_ref(self.today())
            else:
                url_ = r.get("url") or ""
                if not str(url_).startswith("http") and r.get("kind") in ("year", "week", "month", "decade"):
                    from urllib.parse import quote
                    url_ = "https://uk.wikipedia.org/w/index.php?search=" + quote(clean_title(r["title"]))  # 🔎 щоб і тут було джерело
                host = str(url_).split("/")[2].removeprefix("www.") if "//" in str(url_) else ""
                src = notes.mark(url_, _src_label(url_, host))  # джерело — сайт, звідки факт, а не наш календар
            src += "".join(notes.mark(u, host) for u, host in (v.get("urls") or [])[:2]) if v else ""
            return f"{KINDS.get(r['kind'], '•').split()[0]}{marks} {title}{span}{check}{src}"
        if link and str(r.get("url", "")).startswith("http"):
            title = f'<a href="{esc(r["url"])}">{title}</a>'
        return f"{KINDS.get(r['kind'], '•').split()[0]}{marks} {title}{span}"

    def plan_who(self, d):
        """✍️ Хто й де пише цей день за контент-планом (і за призначеннями в «🗞 Редакції»); ◽ — ніхто не відповідає."""
        by_t = {}
        for it in self.cplan_on(d):
            by_t.setdefault(self._tkey(it["title"]), []).append(it)
        red = self.host.extra.get("plugin", lambda pid: None)("red")
        try:
            extra_who = red.assigned(d.isoformat()) if red else {}
        except Exception:  # noqa: BLE001
            extra_who = {}
        for title, pairs in extra_who.items():  # призначені в «🗞 Редакції» — як автори з плану
            for w, where in pairs:
                by_t.setdefault(self._tkey(title), []).append({"title": title, "author": w, "where": where})

        def who(r):
            k = self._tkey(r["title"])
            hit = by_t.get(k) or next((v for kk, v in by_t.items() if len(kk) > 8 and (kk in k or k in kk)), None)
            if not hit:
                return ""
            gone = self.hidden_people()
            hit = [({**i, "author": ""} if canon(i.get("author")) in gone else i) for i in hit]
            hit = [i for i in hit if i.get("author")] or hit
            seen_ = set()
            key_ = lambda i: (canon(i.get("author")), i.get("where") or "")  # той самий автор (Лара = Лариса) — один раз
            hit = [i for i in hit if not (key_(i) in seen_ or seen_.add(key_(i)))]
            ref = "" if r.get("source") == "Контент-план" else " · " + self.cplan_ref(d)
            if not any(i.get("author") for i in hit):  # ◽ сірий — за день ніхто не відповідає (призначити — у «🗞 Редакція»)
                return " · ◽" + ref
            return " · ✍️ " + ", ".join(DB.person(i["author"]) + (f" ({esc(i['where'])})" if i.get("where") else "") for i in hit if i.get("author")) + ref
        return who

    FOLK_RE = re.compile(r"(?i)святого|святої|святих|свят[аеоі]\b|Різдв|Водохрещ|Хрещенн|Миколая|Андрія|Катерини|Варвари|Покров|Спас|Купал|"
                         r"Великд|Трійц|Зелені свята|Благовіщ|Стрітенн|Введенн|Масниц|Колодій|Маковія|Святвечір|Щедрий|Василя|Юрія|"
                         r"Іллі|Петра і Павла|Михайла|Дмитра|Параскеви|Семена|Пророка|Апостол|Богородиц|Вознесенн|Преображ|Здвиженн|Утятин|Обжинк")
    # 🪔 звичай тепер загальноукраїнський — не звужуємо «на Правобережжі», «у Галичині», «за старим стилем» (06.12: «діти на Правобережжі»)
    REGION_CUT = re.compile(r"(?i),?\s*(?:на|у|в)\s+(?:Правобережж\w*|Лівобережж\w*|Галичин\w*|Західн\w+\s+Україн\w*|Східн\w+\s+Україн\w*|"
                            r"заход\w*\s+України|сход\w*\s+України|західн\w+\s+регіон\w*|східн\w+\s+регіон\w*)\b|,?\s*за\s+старим\s+стилем\b")

    MODERN_RE = re.compile(r"(?i)військов|захисник|ЗСУ|Збройн|бійц|ветеран|волонтер|президент|\bуряд|\bдрон|\bфронт|окупант|хвилин\w* мовчанн|"
                           r"за кордоном|діаспор|\bшкол|квест|майстер-?клас|флешмоб|онлайн|меню залежить")

    def purge_auto_trad(self):
        """🧹 Раз: прибрати з «Звичаїв» усе, що бот сам додав із сайтів без відбору (лишаються ваші й додані вручну)."""
        if self.store.get("trad_purged_v5"):
            return
        self._oinit()
        with closing(self.store.db()) as con, con:
            con.execute("DELETE FROM daybook WHERE cat='trad' AND owner=0 AND COALESCE(url,'')<>''")
        self.store.set("trad_purged_v5", 1)

    def folk_holiday_of(self, d):
        """🪔 До якого НАРОДНОГО чи церковного свята звичаї цього дня (Миколая, Андрія, Купала…), а не до нових державних днів."""
        rs = [r for r in self.obs_on(d) if r["kind"] == "day" and self.FOLK_RE.search(clean_title(r["title"]))
              and not self.MODERN_RE.search(r["title"])]
        rs.sort(key=lambda r: -self.db_imp_title(r["title"]))
        return clean_title(rs[0]["title"]) if rs else ""

    def holiday_of(self, d):
        """Яке свято цього дня — щоб пояснити, до чого традиції (найважливіше з днів, що мають джерело)."""
        rs = [r for r in self.obs_on(d) if r["kind"] == "day" and self.sourced(r)]
        rs.sort(key=lambda r: -self.db_imp_title(r["title"]))
        return clean_title(rs[0]["title"]) if rs else ""

    @staticmethod
    def db_imp_title(title):
        return 2 if DB.HOLIDAYS_RE.search(title or "") else 1 if DB.IMPORTANT_RE.search(title or "") else 0

    @staticmethod
    def _ahead(items, d):
        """Лише події від цього дня й далі (минулі — не «найближчим часом»)."""
        return DX.dedupe([it for it in (items or []) if not it.get("date") or it["date"] >= d.isoformat()])

    def wiki_day_url(self, d):
        return f"https://uk.wikipedia.org/wiki/{d.day}_{MONTHS_GEN[d.month - 1]}"

    @staticmethod
    def _count_lines(lines):
        """Скільки пунктів справді є в розділі (те, що видно, і те, що під «… ще N»), — без заголовків і службових рядків."""
        n = 0
        for ln in lines or []:
            t = re.sub(r"<[^>]+>", "", ln or "").strip()
            m = re.match(r"…\s*ще\s+(\d+)", t)
            if m:
                n += int(m.group(1))
            elif t and not ln.lstrip().startswith("<b>") and not t.startswith(("↗️", "✅N", "⚠️1 —")):
                n += 1
        return n

    def today_count(self, chat=None):
        """🌅 Скільки днів відзначається сьогодні — те саме число, що в «📌 Сьогодні відзначається · N» (лише з джерелами)."""
        try:
            rs = [r for r in self.obs_on(self.today(), chat) if r["kind"] == "day" and self.sourced(r)]
            plan_t = [r["title"] for r in rs if r.get("source") == "Контент-план"]
            return sum(1 for r in rs if r.get("source") == "Контент-план" or not self.in_titles(r.get("title") or "", plan_t))
        except Exception:  # noqa: BLE001
            log.info("лічильник сьогодні", exc_info=True)
            return 0

    def sections(self, d, chat=None, with_links=True, notes=None, compact=False):
        """[(ключ, заголовок, [рядки])] — порожні списки пропускаємо. notes — зноски-джерела [n] до кожної частини."""
        md = d.strftime("%m-%d")
        out = []
        rs = self.obs_on(d, chat)
        unsrc = []
        if notes is not None:  # 🔎 без джерела нічого не показуємо — лише те, що можна перевірити
            unsrc = [r for r in rs if not self.sourced(r)]
            rs = [r for r in rs if self.sourced(r)]
            if unsrc:
                self.verify_bg(d)
        days = [r for r in rs if r["kind"] == "day"]
        plan_t = [r["title"] for r in days if r.get("source") == "Контент-план"]  # тема є в плані — знайдену ботом таку саму не дублюємо
        days = [r for r in days if r.get("source") == "Контент-план" or not self.in_titles(r.get("title") or "", plan_t)]
        ongoing = [r for r in rs if r["kind"] != "day"]
        plan = self.cplan_on(d) if notes is not None else []
        who = self.plan_who(d) if plan else (lambda r: "")
        lines = [self.obs_line(r, link=with_links, notes=notes) + who(r) for r in days[:60]]
        if ongoing:  # скільки триває — лише в підзаголовку «Триває», не в загальному рядку
            lines += (["", f"<b>⏳ Триває · {len(ongoing)}</b>"] if days else []) + [self.obs_line(r, link=with_links, notes=notes) + who(r) for r in ongoing[:40]]
        if notes is not None and lines:
            if any(self.verified(r["id"]) for r in days[:60] + ongoing[:40]):
                lines.append("<i>✅N — скільки незалежних ресурсів підтверджують (посилання — одразу після рядка) · ⚠️1 — лише одне джерело, звіряйте</i>")
        if lines:
            when_ = f"{WD[d.weekday()]} {d.day} {MONTHS_GEN[d.month - 1]}"
            out.append(("days", (f"📌 Сьогодні, {when_}, відзначається · {len(days)}" if d == self.today() else f"📌 {when_.capitalize()} відзначається · {len(days)}")
                        if days else f"⏳ Триває · {len(ongoing)}", lines))
        cnt = {}  # скільки елементів зібрано в кожному розділі — «Прикмети • 14»
        for cat in DB.LIST_CATS:
            items = self.db_items(md, cat, chat)
            if items:
                cap = {"history": 12, "born": 10, "died": 8, "discover": 10}.get(cat, 15)
                if compact:  # у зведенні дня — коротко: прикмети й традиції по 3, решта по 5 (повністю — у «📝 Списки»)
                    cap = 3 if cat in ("lore", "trad") else 5
                items = sorted(items, key=lambda it: -self.db_imp(it))  # ❗ важливе за нашими темами — першим
                per_item = notes is not None and len({it.get("url") or "" for it in items[:cap]}) > 1  # різні джерела — зноска під кожним
                body = []
                for it in items[:cap]:
                    body.append(self.db_line(it, notes))

                if len(items) > cap:
                    body.append(self.more_line(cat, len(items) - cap, d))
                out.append((cat, DB.CATS[cat][0], [x for x in body if x]))
                cnt[cat] = len(items)
        x = dict(self.store.get(f"dayx:{d.isoformat()}") or {})
        for k_ in ("astro", "astrol", "astrol_fc"):  # склеєні пункти, старі роки й повтори — прибираємо до показу
            if x.get(k_):
                x[k_] = DX.clean_items(x[k_], d)
        if x.get("astrol_fc"):  # «Гороскоп на 30 листопада» з двох сайтів — один пункт
            seen_fc, fc = set(), []
            for it in x["astrol_fc"]:
                k = " ".join(re.findall(r"[а-яіїєґa-z]{3,}", it.get("text", "").lower())[:4])
                if k not in seen_fc:
                    seen_fc.add(k)
                    fc.append(it)
            x["astrol_fc"] = fc
        if x.get("trad"):  # «Всесвітній день тварин» — це міжнародний день, а не народна традиція
            x["trad"] = [it for it in x["trad"] if not re.match(r"\s*(всесвітн|міжнародн|європейськ)\w*\s+(день|тиждень)", (it.get("head") or it.get("text") or ""), re.I)
                         and not self.MODERN_RE.search((it.get("head") or "") + " " + (it.get("text") or ""))]  # 🪔 лише давні народні звичаї
        if notes is not None and x.get("done") and ("astrol_fc" not in x or (x.get("trad") and x.get("trad_v") != 2) or (not x.get("trad") and not x.get("trad_h"))
                                                     or self.trad_stale(x) or x.get("trad_folk") != 7):
            self.extras_bg(d)  # пояснення традицій і прогноз астрології — у фоні
        if notes is not None and x.get("trad") and x.get("trad_v") == 2 and x.get("trad_folk") == 7:  # 🪔 давні звичаї з джерел, відібрані ШІ
            same = x.get("trad_day") == d.isoformat()
            tday = dt.date.fromisoformat(x["trad_day"]) if x.get("trad_day") else d
            body = [
                DB.lore_emoji(it.get("head", "") + " " + it["text"], "🪔") + " " + (f"<b>{esc(it['head'])}</b> — " if it.get("head") else "")
                + esc(DX.tidy(it["text"]) if not it.get("head") else it["text"]) + notes.mark(it["url"], it["host"])
                for it in x["trad"][:3 if compact else 8]]
            head_ = DB.CATS["trad"][0] + ("" if same else f" · на {tday.day} {MONTHS_GEN[tday.month - 1]} (не на сьогодні)")
            if not any(k == "trad" for k, _t, _l in out):
                out.insert(1 if out and out[0][0] == "days" else 0, ("trad", head_, body))
                cnt["trad"] = self._count_lines(body)
        elif notes is not None and x.get("done") and not any(k == "trad" for k, _t, _l in out):  # 🪔 розділ є завжди — чесно, якщо порожньо
            out.insert(1 if out and out[0][0] == "days" else 0,
                       ("trad", DB.CATS["trad"][0], ["<i>Шукаю звичаї цього дня в джерелах — з'являться тут, щойно знайдуться.</i>"
                                                     if self.trad_searching(x) else "<i>Джерела про звичаї цього дня нічого не дали.</i>"]))
        elif notes is not None and not x.get("done") and not any(k == "trad" for k, _t, _l in out):
            self.extras_bg(d)
        astro = [] if compact else DB.astro_lines(d, self.host.tz)
        if compact:  # лише найближчі події (3); немає — розділу немає
            if notes is not None:
                astro = [(f"📅 {it['date'][8:10]}.{it['date'][5:7]} · " if it.get("date") else "• ") + esc(DX.tidy(it["text"], it.get("date") or "")) + notes.mark(it["url"], it["host"])
                         for it in self._ahead(x.get("astro"), d)[:3]]
        elif notes is not None:
            astro = [ln + notes.mark("https://gml.noaa.gov/grad/solcalc/", "NOAA") for ln in astro]  # розрахунок за формулами NOAA
            if x.get("aurora"):
                astro.append("🌌 " + esc(x["aurora"]["text"]) + notes.mark(x["aurora"]["url"], x["aurora"]["host"]))
            if x.get("astro"):
                astro += ["", "<b>Найближчим часом:</b>"] + [
                    (f"📅 {it['date'][8:10]}.{it['date'][5:7]} · " if it.get("date") else "• ") + esc(DX.tidy(it["text"], it.get("date") or "")) + notes.mark(it["url"], it["host"])
                    for it in self._ahead(x["astro"], d)[:10]]
        if astro:
            out.append(("astro", DB.CATS["astro"][0], astro))
            cnt["astro"] = self._count_lines(astro)
        astrol = [] if compact else DB.astrol_lines(d)
        if compact:
            if notes is not None:
                astrol = [(f"📅 {it['date'][8:10]}.{it['date'][5:7]} · " if it.get("date") else "• ") + esc(DX.tidy(it["text"], it.get("date") or "")) + notes.mark(it["url"], it["host"])
                          for it in self._ahead(x.get("astrol"), d)[:3]]
                astrol += ["• " + esc(DX.tidy(it["text"])) + notes.mark(it["url"], it["host"]) for it in (x.get("astrol_fc") or [])[:3 - len(astrol)]]
                if not astrol:  # ні подій, ні прогнозу — знак Сонця й місячна доба
                    srcs = ["https://uk.wikipedia.org/wiki/Знаки_зодіаку", "https://uk.wikipedia.org/wiki/Місячний_календар", ""]
                    astrol = [ln + (notes.mark(u, "Вікіпедія") if u else "") for ln, u in zip(DB.astrol_lines(d), srcs)]
        elif notes is not None:
            srcs = ["https://uk.wikipedia.org/wiki/Знаки_зодіаку", "https://uk.wikipedia.org/wiki/Місячний_календар"]
            astrol = [ln + notes.mark(u, "Вікіпедія") for ln, u in zip(astrol, srcs)]
            if x.get("astrol_fc"):
                astrol += ["", "<b>Прогноз на день:</b>"] + ["• " + esc(DX.tidy(it["text"])) + notes.mark(it["url"], it["host"]) for it in x["astrol_fc"][:6]]
            if x.get("astrol"):
                astrol += ["", "<b>Найближчим часом:</b>"] + [(f"📅 {it['date'][8:10]}.{it['date'][5:7]} · " if it.get("date") else "• ")
                                                             + esc(DX.tidy(it["text"], it.get("date") or "")) + notes.mark(it["url"], it["host"])
                                                             for it in self._ahead(x["astrol"], d)[:8]]
        if astrol:
            out.append(("astrol", DB.CATS["astrol"][0], astrol))
            cnt["astrol"] = self._count_lines(astrol)
        g = (self.store.get("garden_cache3") or {}).get(self.garden_key(d))
        if g:
            body = []
            for it in (g if isinstance(g, list) else [])[:3 if compact else None]:
                body.append("• " + (f"<b>{esc(it['head'])}</b> — " if it.get("head") else "") + esc(it["text"])
                            + (notes.mark(it["url"], it["url"].split("/")[2].removeprefix("www.")) if notes is not None else ""))
            if body:
                out.append(("garden", DB.CATS["garden"][0], body))
                cnt["garden"] = self._count_lines(body)
        hol = ""
        for k, _t, ls in out:
            if k == "trad" and ls and not ls[0].startswith("<i>"):
                tday = dt.date.fromisoformat(x["trad_day"]) if (x or {}).get("trad_day") and "не на сьогодні" in _t else d
                hol = (x or {}).get("trad_name") if tday != d else self.folk_holiday_of(d)
                break
        # 🪔 до чого звичаї: свято й дата — першим рядком у самому (згорнутому) списку, разом зі звичаями
        return [(k, t + (f" • {cnt[k]}" if cnt.get(k) else ""),
                 ([f"🗓 <b>{esc(hol)}</b>, {d.day} {MONTHS_GEN[d.month - 1]}"] + ls) if k == "trad" and hol else ls) for k, t, ls in out]

    NOUNS = {"lore": ("прикмета", "прикмети", "прикмет"), "trad": ("традиція", "традиції", "традицій"),
             "names": ("ім'я", "імені", "імен"), "born": ("людина", "людини", "людей"), "died": ("людина", "людини", "людей"),
             "history": ("подія", "події", "подій"), "discover": ("відкриття", "відкриття", "відкриттів")}

    @staticmethod
    def plural(n, forms):
        return forms[0] if n % 10 == 1 and n % 100 != 11 else forms[1] if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else forms[2]

    # ↗️ «відкрити X»: переносить до кнопки X (вона блимає), а вже кнопка відкриває розділ
    JUMP = {  # ключ → (назва в «відкрити …», підпис кнопки)
        "days": ("Дні", "📅 Дні"), "up": ("Дні", "📅 Дні"), "wx": ("Погоду", "🌤 Погода"), "lore": ("Прикмети", "📜 Прикмети"),
        "garden": ("Сад-город", "🌱 Сад-город"), "astro": ("Астрономію", "🔭 Астрономія"), "astrol": ("Астрологію", "♈ Астрологія"),
        "trad": ("Звичаї", "🪔 Звичаї"), "born": ("Народились", "🎂 Народились"), "died": ("Померли", "🕯 Померли"),
        "history": ("Історію", "🏛 Історія"), "discover": ("Відкриття", "🔬 Відкриття"), "cplan": ("Контент-план", "📋 Контент-план"),
    }

    def jump_link(self, key, d):
        name = self.JUMP.get(key, ("", ""))[0]
        if not name:
            return ""
        try:
            return f'<a href="https://t.me/{self.host.bot().username}?start=obb_{key}_{d:%Y%m%d}">відкрити {name}</a>'
        except Exception:  # noqa: BLE001 — бот ще не ініціалізований (тести)
            return f"відкрити {name}"

    def cplan_ref(self, d):
        """Джерело «контент-план» → переносить до кнопки «📋 Контент-план» (блимає); там план у боті й посилання на оригінал."""
        try:
            return f'<a href="https://t.me/{self.host.bot().username}?start=obb_cplan_{d:%Y%m%d}">контент-план</a>'
        except Exception:  # noqa: BLE001
            return "контент-план"

    def more_line(self, cat, n, d):
        """«… ще 11 прикмет · відкрити Прикмети»."""
        what = f"{n} {self.plural(n, self.NOUNS.get(cat, ('пункт', 'пункти', 'пунктів')))}"
        return f"… ще {what} · {self.jump_link(cat, d)}"

    def jump_target(self, key, d):
        """Куди веде кнопка розділу: (підпис, callback)."""
        ymd = f"{d:%Y%m%d}"
        label = self.JUMP.get(key, ("", key))[1]
        if key in ("days", "up"):
            return label, self.cb("obdy", ymd)
        if key == "wx":
            return label, "m:pl:wx"
        if key == "cplan":
            return label, self.cb("obcp", ymd)
        if key in ("astro", "astrol", "garden"):
            return label, self.cb("obsec", f"{key}.{ymd}")
        return label, self.cb("obl", f"{key}.{ymd}")

    def jump_rows(self, d, hot=None, on=True):
        keys = ["days", "wx", "lore", "garden", "astro", "astrol", "trad", "history", "born", "died", "discover", "cplan"]
        btns = []
        for k in keys:
            label, cbd = self.jump_target(k, d)
            if k == hot or (hot == "up" and k == "days"):
                label = f"👉 {label} 👈" if on else f"▫️ {label} ▫️"
            btns.append((label, cbd))
        rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
        return rows + [[("« Теми дня", self.cb("obh"))]]

    async def jump(self, chat, key, ymd):
        """Із «відкрити X» у зведенні: окреме повідомлення з кнопками розділів, потрібна блимає кілька разів."""
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        try:
            d = dt.date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8]))
        except ValueError:
            d = self.today()

        def mk(on):
            return InlineKeyboardMarkup([[InlineKeyboardButton(t, url=c[4:]) if c.startswith("url:") else InlineKeyboardButton(t, callback_data=c)
                                          for t, c in row] for row in self.jump_rows(d, key, on)])
        name = self.JUMP.get(key, ("", key))[1]
        bot = self.host.bot()
        msg = await bot.send_message(chat, f"👇 Кнопка <b>{esc(name)}</b> — натисніть, щоб відкрити ({d.day} {MONTHS_GEN[d.month - 1]}).",
                                     parse_mode="HTML", reply_markup=mk(True))
        started = time.time()
        touched = self.host.extra.get("touched_since", lambda c, t: False)
        for k in range(6):  # блимає: 👉…👈 ↔ ▫️…▫️ — доки не натиснули (інакше старі кнопки затирали відкритий екран)
            await asyncio.sleep(0.6)
            if touched(chat, started):
                break
            try:
                await bot.edit_message_reply_markup(chat, msg.message_id, reply_markup=mk(k % 2 == 1))
            except Exception:  # noqa: BLE001
                break
        return msg

    MON_SECTIONS = [("alerts", "⚠️ Попередження"), ("official", "🇺🇦 Офіційно"), ("world", "🌍 Світ"),
                    ("sci_ua", "🔬 Наука · Україна"), ("sci_world", "🔬 Наука · світ"), ("nature", "🌲 Заповідники й нацпарки"),
                    ("space_ua", "🚀 Космос · Україна"), ("space_world", "🚀 Космос · світ"), ("media", "📰 Світові медіа")]

    def mon_screen(self, chat):
        """📡 Моніторинг за добу: міністерства, служби, Рада й комітети, міжнародні організації, наука, космос, нацпарки, медіа."""
        from plugins.weather import official as OF
        OF.refresh_bg(getattr(self.host, "ask_ai", None))
        g = OF.split(OF.cached(), with_world="all")
        n = sum(len(v) for v in g.values())
        text = (f"📡 <b>Огляд джерел за добу</b> · {n}" if n else
                "📡 <b>Огляд джерел за добу</b>\n\nДжерела ще читаються (це кілька хвилин після запуску) — відкрийте за хвилину.")
        btns = [(f"{t} · {len(g[k])}", self.cb("mon", k)) for k, t in self.MON_SECTIONS if g.get(k)]
        # 📋 ваші списки каналів і чатів — тут же, поруч із вбудованими джерелами (одне місце для всіх джерел)
        try:
            for l in self.lists.lists():
                if l["enabled"] and l["n_on"]:
                    btns.append((f"📋 {l['name'][:20]} · {l['taken']}", self.cb("Lo", l["id"])))
        except Exception:  # noqa: BLE001
            pass
        rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
        rows.append([("🗂 Що читає", self.cb("mon", "src")), ("📋 Усі списки", self.cb("L"))])
        rows.append([("« Теми дня", self.cb("obh"))])
        return text, rows

    def mon_section(self, chat, key):
        from plugins.weather import official as OF
        if key == "src":
            return ("📡 <b>Що читає моніторинг</b>\n\n" + OF.status_text(esc))[:4000], [[("« Огляд джерел", self.cb("mon"))]]
        g = OF.split(OF.cached(), with_world="all")
        items = g.get(key) or []
        title = dict(self.MON_SECTIONS).get(key, key)
        body = "\n".join(OF.lines(items, esc, cap=40)) or "За добу нічого."
        return html_cut(f"<b>{title} · {len(items)}</b>\n\n" + body, 4000), [[("« Огляд джерел", self.cb("mon"))]]

    def obs_section(self, chat, key, ymd):
        """Повний розділ дня (астрономія, астрологія, сад-город) — з джерелом після кожного рядка."""
        d = dt.date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8]))
        notes = Notes()
        for k, title, lines in self.sections(d, chat, notes=notes):
            if k == key:
                return html_cut(f"<b>{title} · {d.day} {MONTHS_GEN[d.month - 1]}</b>\n\n" + "\n".join(lines), 4000), self.jump_rows(d)
        return f"<b>{DB.CATS.get(key, (key,))[0]}</b>\n\nНа цей день у джерелах поки нічого.", self.jump_rows(d)

    @staticmethod
    def garden_key(d):
        return f"{d.month:02d}-{min(3, (d.day - 1) // 10 + 1)}"

    def upcoming(self, chat=None, days=30, min_imp=1):
        """Найближчі важливі дні (без сьогодні): [(дата, тема)]."""
        t0, out, seen = self.today(), [], set()
        for i in range(1, days + 1):
            x = t0 + dt.timedelta(days=i)
            for r in self.obs_on(x, chat):
                if r["kind"] == "day" and r["imp_"] >= min_imp and r["id"] not in seen and self.sourced(r):
                    seen.add(r["id"])
                    out.append((x, r))
        return out

    def fit(self, head, parts, tail, limit=3900):
        """Склеює частини в одне повідомлення Telegram. Частина — рядок або (повна, коротка): спершу всі коротко
        (щоб жоден розділ не випав), далі по черзі розгортаємо до повних, поки вміщається."""
        import html as _h
        vis = lambda x: len(_h.unescape(re.sub(r"<[^>]+>", "", x)))  # noqa: E731 — ліміт Telegram рахує видимий текст, не теги
        try:
            import uilayout
            if uilayout.SCOPE.get() == "app":  # у застосунку ліміту Telegram немає — усі розділи повністю
                limit = 60000
        except Exception:  # noqa: BLE001
            pass
        # Telegram виконує лише ~100 елементів розмітки (посилання, жирний, цитати) — далі все пласке, тому рахуємо і їх
        ent = lambda x: len(re.findall(r"<(?:a|b|i|u|s|code|blockquote|tg-spoiler)\b", x))  # noqa: E731
        elim = 100 if limit < 10000 else 10 ** 6
        full = [(p + (5,) if len(p) == 2 else p) if isinstance(p, tuple) else (p, p, 5) for p in parts]  # (повна, коротка, пріоритет[, мінімум])
        order = sorted(range(len(full)), key=lambda i: (full[i][2], i))  # спершу важливіше; показуємо — у звичному порядку

        def mini(x):  # найкоротший вигляд розділу: заголовок і 2 рядки без посилань — щоб жоден розділ не зник
            x = re.sub(r"<a\b[^>]*>(.*?)</a>", r"\1", x, flags=re.S)
            if "<blockquote" in x and "</blockquote>" in x:
                pre, rest = x.split("<blockquote", 1)
                tag, rest = rest.split(">", 1)
                body, post = rest.rsplit("</blockquote>", 1)
                ls = body.split("\n")
                x = pre + "<blockquote" + tag + ">" + "\n".join(ls[:2] + ([f"… ще {len(ls) - 2}"] if len(ls) > 2 else [])) + "</blockquote>" + post
            return x

        steps = [[(p_[3] if len(p_) > 3 else mini(p_[1])), p_[1], p_[0]] for p_ in full]  # кожен розділ росте: мінімум → коротко → повністю
        full = [p_[:3] for p_ in full]
        lvl = [-1] * len(full)
        used, ue = vis(head) + vis(tail), ent(head) + ent(tail)
        for i in order:  # 1) кожен розділ — хоча б мінімально (раніше великий перший розділ «з'їдав» місце й решта зникала)
            m_ = steps[i][0]
            if used + vis(m_) + 1 <= limit and ue + ent(m_) <= elim and len(m_) < 30000:
                lvl[i], used, ue = 0, used + vis(m_) + 1, ue + ent(m_)
        for stage in (1, 2):  # 2) усі — до короткого, 3) потім розгортаємо повністю, за важливістю
            for i in order:
                if lvl[i] != stage - 1:
                    continue
                cur, nxt = steps[i][stage - 1], steps[i][stage]
                if nxt == cur:
                    lvl[i] = stage
                    continue
                if used - vis(cur) + vis(nxt) <= limit and ue - ent(cur) + ent(nxt) <= elim:
                    used += vis(nxt) - vis(cur)
                    ue += ent(nxt) - ent(cur)
                    lvl[i] = stage
        body = "".join("\n" + steps[i][lvl[i]] for i in range(len(full)) if lvl[i] >= 0)
        return (head + body if head else body.lstrip("\n")) + tail  # без заголовка — без порожніх рядків на початку

    def obs_home(self, chat=None, open_="", weather="", only=None, limit=3900, extra=None):
        """Зведення дня: дні й погода першими, далі згорнуті списки; ✍️ теми, 📝 списки й ⚙️ меню — «гармоніками».
        Джерело кожного рядка — гіперпосиланням одразу після нього."""
        d = self.today()
        try:
            self.clean_db_titles()
        except Exception:  # noqa: BLE001
            log.info("очищення назв не вдалося", exc_info=True)
        try:
            self.ensure_church()  # ⛪ великі церковні свята — одразу, без пошуку
        except Exception:  # noqa: BLE001
            log.info("церковні свята не додано", exc_info=True)
        self.holidays_bg()
        self.cplan_bg()
        notes = Notes()
        head = ""  # «📅 Теми дня · …» нікому не показуємо: дата — у заголовку «📌 Сьогодні, сб 5 грудня, відзначається»
        secs = [x for x in self.sections(d, chat, notes=notes, compact=True)
                if x[0] in ("days", "lore", "garden", "astro", "astrol", "trad")]  # іменини, народились, історія, відкриття… — лише в «📝 Списки дня»
        if callable(weather):  # погода сама додає свою зноску (Open-Meteo) у спільний список
            weather = weather(notes)
        order = ["days", "wx", "alerts", "official", "world", "sci_ua", "sci_world", "nature", "space_ua", "space_world", "media", "lore", "garden", "astro", "astrol", "trad", "cplan"]  # дні → погода → попередження → …
        secs = sorted(secs + ([("wx", "", [weather])] if weather else []) + list(extra or []),
                      key=lambda s_: order.index(s_[0]) if s_[0] in order else len(order))
        if only:  # коротке зведення (напр. для /start): лише дні й погода
            secs = [x for x in secs if x[0] in only]
        parts = []
        for key, title, lines in secs:
            link = self.jump_link(key, d)
            if key == "wx":  # посилання — всередині розгортного блоку погоди
                w = lines[0]
                w_short = re.sub(r"\n\n<!--wdet-->.*?(?=</blockquote>)", "", w, flags=re.S)  # тісно — погода без розписаних попереджень
                w = w.replace("<!--wdet-->", "")
                w = w.replace("</blockquote>", f"\n↗️ {link}</blockquote>", 1) if link and "</blockquote>" in w else w + (f"\n↗️ {link}" if link else "")
                ws_ = w_short.replace("</blockquote>", f"\n↗️ {link}</blockquote>", 1) if link and "</blockquote>" in w_short else w_short
                # тісно (Telegram читає лише ~100 посилань і виділень на повідомлення) — 3 дні без посилань на міста й джерела,
                # але всі три дні; посилання — у «Погода детально»
                ws_ = re.sub(r"<a\b[^>]*>(.*?)</a>", r"\1", ws_, flags=re.S)
                if link:
                    ws_ = ws_.replace("↗️ " + re.sub(r"<a\b[^>]*>(.*?)</a>", r"\1", link), "↗️ " + link)
                parts.append((w, ws_, 1, ws_))  # погода — одразу після днів, завжди всі 3 дні (мінімум теж усі 3 дні, не 2 рядки)
            else:
                if link and not any("відкрити " in ln for ln in lines[-1:]):
                    lines = lines + [f"↗️ {link}"]
                body = [ln for ln in lines if "відкрити " not in ln and not ln.startswith("… ще")]
                short = body[:2] + ([f"… ще {len(body) - 2} · {link}"] if len(body) > 2 and link else [f"↗️ {link}"] if link else [])
                full_ = f"<b>{title}</b>\n<blockquote expandable>" + "\n".join(lines) + "</blockquote>"
                if key == "days":  # усі дні, що відзначаються сьогодні, і всі, що тривають, — повністю, але згорнутою цитатою
                    parts.append((full_, full_, 0))
                else:
                    mon_ = key in ("alerts", "official", "world", "sci_ua", "sci_world", "nature", "space_ua", "space_world", "media")
                    parts.append((full_, f"<b>{title}</b>\n<blockquote expandable>" + "\n".join(short) + "</blockquote>",
                                  6 if mon_ else 3))  # моніторинг — після днів, погоди й теми дня
        up = self.upcoming(chat, 30) if (not only or "up" in only) else []  # ⚠️ найближчі важливі дні — і в «Сьогодні» після /start
        tail = ""
        if up:
            more = (f"\n… ще {len(up) - 10} · " if len(up) > 10 else "\n↗️ ") + self.jump_link("up", d)
            ul = [f"{x.day:02d}.{x.month:02d} · {(x - d).days} дн. · {self.obs_line(r, notes=notes)}{self.plan_who(x)(r)}" for x, r in up[:10]]
            head_u = f"<b>⚠️ Найближчі важливі дні · {len(up)}</b>\n<blockquote expandable>"
            parts.append((head_u + "\n".join(ul) + more + "</blockquote>",
                          head_u + "\n".join(ul[:3]) + (f"\n… ще {len(up) - 3} · " if len(up) > 3 else "\n↗️ ") + self.jump_link("up", d) + "</blockquote>", 1))
        on = self.store.get("obs_morning") is not False
        cov = self.obs_coverage()
        hm = self.store.get("obs_time") or "07:30"
        try:
            who = "@" + self.host.bot().username
        except Exception:  # noqa: BLE001 — бот ще не ініціалізований або тести
            who = "OrionAI"
        tail += (f"\n\n<i>Підготував {esc(who)} · {dt.datetime.now(self.host.tz) if self.host.tz else dt.datetime.now():%d.%m %H:%M}"
                 f" · джерела: Вікіпедія, канали, ваші записи · 📚 {cov}/366{'' if cov >= 366 else ' вантажиться'}"
                 f" · ⏰ {hm if on else 'вимк.'}</i>")
        notes.cur = []
        if only:
            return self.fit(head, parts, "", limit=limit), []
        text = self.fit(head, parts, tail)
        open_ = open_ or ""
        t_open, m_open, l_open = "t" in open_, "m" in open_, "l" in open_
        flip = lambda flag: "".join(sorted(set(open_) ^ {flag})) or "-"
        rs = self.obs_on(d, chat)
        topics = rs[:8]
        rows = []
        if topics:
            rows.append([(f"✍️ Написати на тему · {len(topics)} {'▾' if t_open else '▸'}", self.cb("obh", flip("t")))])
            if t_open:
                rows += [[(f"✍️ {clean_title(r['title'])}", self.cb("ob", r["id"]))] for r in topics]  # скорочує kb() розумно
        # ✍️ окремих кнопок з іменами виконавців тут немає: вони вже є в контент-плані (побажання редакції 05.12)
        rows.append([(f"📝 Списки дня {'▾' if l_open else '▸'}", self.cb("obh", flip("l")))])
        if l_open:
            ymd = d.strftime("%Y%m%d")
            btns = [("📌 Відзначається", self.cb("obl", f"days.{ymd}"))]
            for k in ("wx", "lore", "garden", "astro", "astrol", "trad", "names", "born", "died", "history", "discover", "cplan"):
                if k == "names":
                    btns.append(("👤 Іменини", self.cb("obl", f"names.{ymd}")))
                else:
                    btns.append(self.jump_target(k, d))
            rows += [btns[i:i + 2] for i in range(0, len(btns), 2)]  # по 2 — щоб назви вміщались повністю
            rows.append([("⚠️ Важливі дні", self.cb("obup")), ("🔔 Попередження", self.cb("obws"))])
        rows.append([("📡 Огляд джерел", self.cb("mon")), (f"⚙️ Меню {'▾' if m_open else '▸'}", self.cb("obh", flip("m")))])
        if m_open:
            rows += [[("📅 Сьогодні", self.cb("obt", "day")), ("🗓 Тиждень", self.cb("obt", "week"))],
                     [("📆 Місяць", self.cb("obt", "month")), ("🎆 Рік", self.cb("obt", "year"))],
                     [("🗓 Календар", self.cb("obc", d.strftime("%Y%m"))), ("➕ Своя тема", self.cb("oba"))],
                     [("🌱 Поради саду", self.cb("obg")), ("📜 Усі прикмети з джерелами", self.cb("obj"))],
                     [("📋 Контент-план", self.cb("obcp")), ("🔄 Оновити з інтернету", self.cb("obu"))],
                     [(("⏰ " + hm) if on else "⏰ вимк.", self.cb("obm"))]]
        rows.append([("« Знайти й написати", self.cb("D"))])  # джерела — зносками під кожною частиною, не кнопками
        return text, rows

    # ----- 🔎 перевірка днів кількома незалежними джерелами
    def verified(self, rid):
        return (self.store.get("obs_verify") or {}).get(str(rid))

    async def verify_days(self, d, limit=20):
        """Кожен день зі списку дати шукаємо в інтернеті: скільки незалежних ресурсів (крім Вікіпедії, без .ru/.by/.ir)
        згадують його. Результат — «✅ підтверджено N джерелами» або «⚠️ лише одне джерело», посилання — у зносці.
        Кеш на рік (дні повторюються щороку)."""
        import websearch
        cache = self.store.get("obs_verify") or {}
        year, done = str(d.year), 0
        for r in self.obs_on(d):
            if r.get("owner") or done >= limit:  # дні, тижні, місяці, роки — усе звіряємо
                continue
            c = cache.get(str(r["id"]))
            if c and c.get("y") == year:
                continue
            done += 1
            title = re.sub(r"\s*\(\d{4}\)\s*$", "", r["title"])
            words = [w for w in re.findall(r"[а-яіїєґa-z]{4,}", title.lower()) if w not in ("день", "всесвітній", "міжнародний")]
            try:
                rows = await websearch.search_items(f"«{title}» {d.day} {MONTHS_GEN[d.month - 1]}" if r["kind"] == "day" else f"«{title}» {d.year}")
            except Exception:  # noqa: BLE001
                continue
            urls, hosts = [], set()
            for x in rows:
                host = (x["url"].split("/")[2] if "//" in x["url"] else "").removeprefix("www.")
                hay = (x.get("title", "") + " " + x.get("snippet", "")).lower()
                hit = sum(1 for w in words if w[:-2] in hay) >= max(1, round(len(words) * 0.6))
                if hit and host and "wikipedia.org" not in host and host not in hosts:
                    hosts.add(host)
                    urls.append([x["url"], host])
            base = 1 if str(r.get("url", "")).startswith("http") else 0
            if not base and urls:  # теми без джерела отримують перше знайдене незалежне джерело
                self.obs_set(r["id"], url=urls[0][0][:500])
                urls = urls[1:]
                base = 1
            cache[str(r["id"])] = {"y": year, "n": base + len(urls), "urls": urls[:4]}
            self.store.set("obs_verify", cache)
            await asyncio.sleep(0.5)

    async def obs_digest(self, chat, only=None, limit=3900):
        """Ранкове зведення: як головний екран, але з погодою одразу після днів і з довантаженими прикметами/порадами."""
        d = self.today()
        wx_text = ""
        wx = self.host.extra.get("plugin", lambda pid: None)("wx")
        if wx and wx.on():
            try:
                data = await wx.fetch([(la, lo) for _n, la, lo, _r in __import__("plugins.weather", fromlist=["UA_POINTS"]).UA_POINTS])
                extra = await wx.countries_text(chat) if hasattr(wx, "countries_text") else ""
                if wx.ua_day(data, 0):
                    times = (data[0].get("daily") or {}).get("time") or []

                    pts_ = [(n_, la_, lo_) for n_, la_, lo_, _r in __import__("plugins.weather", fromlist=["UA_POINTS"]).UA_POINTS]
                    short_w, det_w = await wx.warn_block() if hasattr(wx, "warn_block") else ("", "")

                    def wx_text(notes, data=data, extra=extra, times=times, pts_=pts_, short_w=short_w, det_w=det_w):  # 3 дні: сьогодні, завтра, післязавтра — стисло,
                        # щоб усі три вмістились (детально — «🌤 Погода детально»)
                        from plugins.weather import warnings as W_
                        ws_ = getattr(wx, "_ws", None) or []

                        def day_(i):  # у зведенні — лише сама погода; де/коли/що з попереджень — у повній погоді за кнопкою
                            return wx.day_summary(pts_, data, i) or ""
                        days_ = [f"<b>{wx.day_title(times[i], i)}</b>\n" + day_(i) for i in range(min(3, len(times))) if day_(i)]
                        wl = W_.word_line(ws_) if ws_ else ""  # ⚠️ одним рядком під заголовком: значок і слово
                        return ("<b>🌤 Погода по Україні · 3 дні</b>" + (f"\n{wl}" if wl else "") + "\n<blockquote expandable>"
                                + "\n\n".join(days_) + "</blockquote>" + (("\n" + extra) if extra else ""))
            except Exception:  # noqa: BLE001
                log.info("obs digest: weather failed", exc_info=True)
        await self.ensure_lore(d)
        await self.ensure_garden(d)
        self.verify_bg(d)  # перевірка джерелами — у фоні, щоб зведення відкривалось одразу
        self.extras_bg(d)  # традиції, астрономія, астрологія — теж у фоні
        try:  # 📡 моніторинг (міністерства, служби, світ, наука, космос…) — оновлюється у фоні; показ — окремим меню «📡 Огляд джерел»
            from plugins.weather import official as OF
            OF.refresh_bg(getattr(self.host, "ask_ai", None))
            self.official_to_newsroom(OF)
        except Exception:  # noqa: BLE001
            log.info("офіційні джерела", exc_info=True)
        extra = []
        return self.obs_home(chat, weather=wx_text, only=only, limit=limit, extra=extra)

    def official_to_newsroom(self, OF):
        """🏛 Ті самі офіційні канали — одним списком «🏛 Органи влади» в джерелах Новинарні (раз, коли канали вже знайдено)."""
        text = OF.newsroom_text()
        if not text or self.store.get("official_list_v1") == text or not hasattr(self, "lists"):
            return
        from .lists import parse_text
        groups, _err = parse_text(text)
        items = [e for _n, es in groups for e in es]
        if not items:
            return
        lid = (self.lists.find_list("🏛 Органи влади") or {}).get("id") or self.lists.create_list("🏛 Органи влади")
        self.lists.add_entries(lid, items)
        self.store.set("official_list_v1", text)

    def verify_bg(self, d):
        t = getattr(self, "_verify_task", None)
        if t and not t.done():
            return

        async def go():
            try:
                await self.verify_days(d)
            except Exception:  # noqa: BLE001
                log.info("перевірка днів не вдалася", exc_info=True)
        try:
            self._verify_task = asyncio.get_running_loop().create_task(go())
        except RuntimeError:
            pass

    async def ensure_lore(self, d):
        """Народні прикмети: розділ Вікіпедії; якщо там порожньо — дослівні уривки з українських сайтів із посиланнями
        (через плагін погоди). ШІ нічого не вигадує."""
        md = d.strftime("%m-%d")
        self._oinit()
        if self.store.get("lore_cache_v") != 5:  # згенероване ШІ й «сирі» уривки раніше — прибрати й зібрати наново
            self.store.set("lore_cache", {})
            self.store.set("garden_cache", {})
            with closing(self.store.db()) as con, con:
                con.execute("DELETE FROM daybook WHERE cat='lore' AND owner=0 AND url NOT LIKE '%wikipedia.org%'")
                for rid, txt in con.execute("SELECT id, text FROM daybook WHERE cat='lore' AND owner=0").fetchall():
                    if DB.NOT_LORE_RE.match(txt or ""):  # дні й свята, що потрапили в прикмети
                        con.execute("DELETE FROM daybook WHERE id=?", (rid,))
            self.store.set("lore_cache_v", 5)
        if self.db_items(md, "lore"):
            return
        wx = self.host.extra.get("plugin", lambda pid: None)("wx")
        if not wx:
            return
        try:
            items = await wx.lore(d)
        except Exception:  # noqa: BLE001
            return
        for it in items or []:
            if isinstance(it, dict) and str(it.get("url", "")).startswith("http"):
                self.db_add(md, "lore", it["text"], it["url"])

    @staticmethod
    def clean_snip(text, limit=420):
        """Уривок зі сторінки → охайний текст: без Markdown, «[…]», «Пов'язані теми», обірваних речень."""
        t = re.sub(r"#+\s*|\*\*|__|\[\s*(?:\.\.\.|…)\s*\]|\[[^\]]*\]\([^)]*\)", " ", text or "")
        t = re.split(r"(?i)пов['’]язані теми|читайте також|джерело:|фото:", t)[0]
        t = re.sub(r"\s+", " ", t).strip(" –—-")
        sents = re.findall(r"[^.!?…]+[.!?]", t)
        out = ""
        for x in sents:
            if len(out) + len(x) > limit:
                break
            out += x
        return out.strip() or ""

    async def ensure_garden(self, d, force=False):
        """🌱 Поради саду, городу, господарству й тваринам на цю пору — з українських джерел, GreenPost — першим (але не лише він).
        Уривки скорочуємо й пояснюємо (що робити, навіщо, коли) — лише фактами з уривка; посилання — після кожного пункту."""
        key = self.garden_key(d)
        cache = self.store.get("garden_cache3") or {}
        got = cache.get(key)
        if isinstance(got, list) and got and not force:
            return got
        part = ("на початку", "в середині", "наприкінці")[int(key[-1]) - 1]
        mon = MONTHS_NOM[d.month - 1]
        green, other = [], []
        try:
            import websearch
            for q in (f"site:greenpost.ua город сад {mon}", f"greenpost.ua що робити на городі {mon}",
                      f"що робити в саду і на городі {part} {mon}", f"роботи на присадибній ділянці {mon} поради"):
                for r in await websearch.search_items(q):
                    snip = self.clean_snip(r.get("snippet") or "")
                    url = r.get("url") or ""
                    if (len(snip) < 60 or len(re.findall(r"[іїєґ]", snip, re.I)) < 3 or any(url == x["url"] for x in green + other)
                            or re.search(r"youtube\.|youtu\.be|facebook\.|instagram\.|tiktok\.", url)):  # відео й соцмережі — не текстові джерела
                        continue
                    (green if "greenpost.ua" in url else other).append({"text": snip, "url": url, "title": (r.get("title") or "")[:80]})
        except Exception:  # noqa: BLE001
            log.info("поради саду: пошук не вдався", exc_info=True)
        items = green[:2] + other[: 6 - min(2, len(green))]  # GreenPost — першим, але завжди є й інші джерела
        if items:
            items = await self.adapt_tips(items, mon)
            cache[key] = items
            self.store.set("garden_cache3", cache)
        return items

    async def adapt_tips(self, items, mon, kind="garden", topic="", limit=3):
        """ШІ скорочує й пояснює кожен уривок: «Що робити — навіщо, коли» (традиції: «Що роблять — чому»). Лише факти з уривка;
        не вдалося — охайний уривок."""
        src = "\n".join(f"{i}. {it['text']}" for i, it in enumerate(items, 1))
        if kind == "trad":
            prompt = ("Ось уривки з сайтів" + (f" про свято «{topic}»" if topic else "") + f" ({mon}). Залиш ЛИШЕ ті, де описано "
                      "конкретний ДАВНІЙ НАРОДНИЙ звичай УКРАЇНЦІВ, що передається з покоління в покоління: що саме люди роблять чи чого не роблять "
                      "цього дня (обряди, заборони, страви з обрядовим значенням, подарунки, ворожіння тощо). Звичаї інших країн "
                      "(Нідерланди, Німеччина, США тощо) — відкинь. "
                      "Для такого уривку — один рядок «N. Цього дня …» (хто що робить і, якщо є в уривку, чому так заведено), до 220 символів, "
                      "українською, своїми словами, без Markdown, ЛИШЕ факти з уривку. Рядок має бути зрозумілий сам по собі: "
                      "без «тому», «вони», «він», «згодом» — назви, хто (діти, батьки, господиня…) і що робить. "
                      "Пиши про ВСІХ українців: давні обмеження регіоном чи календарем («на Правобережжі», «у Галичині», «на заході», "
                      "«за старим стилем», «раніше лише…») не згадуй — звичай тепер загальноукраїнський. Регіон лиш тоді, коли звичай "
                      "справді місцевий (напр., гуцульський обряд). "
                      "Для ВСІХ інших — «N. —»: сучасні заходи й вшанування (хвилина мовчання, військові, школи, квести, громади, діаспора, "
                      "українці за кордоном), загальні фрази («зі святом пов'язані звичаї», «меню залежить від регіону»), прикмети про погоду, "
                      "повтори вже сказаного.\n\n" + src)
        else:
            prompt = ("Ось уривки з українських сайтів про роботи в саду й на городі (" + mon + "). Для КОЖНОГО уривку напиши один рядок "
                      "у форматі «N. Коротка назва дії — пояснення: що саме зробити, навіщо й коли (якщо це є в уривку)». "
                      "До 200 символів, українською, своїми словами, без Markdown. Використовуй ЛИШЕ факти з уривку, нічого не додавай. "
                      "Якщо в уривку немає корисної поради або вона повторює пораду з попереднього уривку — напиши «N. —».\n\n" + src)
        try:
            ask = getattr(self.host, "ask_ai", None)
            text, _m = await ask(prompt, label="🪔 Традиції" if kind == "trad" else "🌱 Поради городникам") if ask else ("", None)
        except Exception:  # noqa: BLE001
            text = ""
        got = dict(re.findall(r"(?m)^\s*(\d+)[.)]\s*(.+?)\s*$", text or ""))
        out = []
        for i, it in enumerate(items, 1):
            line = re.sub(r"[*_#`]", "", got.get(str(i), "")).strip()
            if line in ("—", "-") or (kind == "trad" and not line):  # 🪔 звичаї — лише підтверджені ШІ, сирих уривків не показуємо
                continue
            if kind == "trad" and line:  # 🪔 звичай — одним зрозумілим реченням «Цього дня …», без «це», «тому», «вони»
                if re.match(r"(?i)(це|тому|він|вона|вони|згодом|отже|так)\b", line):
                    continue
                if not re.match(r"(?i)(цього дня|на |у ніч|в ніч|напередодні|увечері|ввечері|зранку|вранці|у цей день|в цей день)", line):
                    line = "Цього дня " + line[:1].lower() + line[1:]
                line = self.REGION_CUT.sub("", line).replace("  ", " ").replace(" ,", ",").replace(" .", ".")
                out.append({**it, "text": line[:240]})
                continue
            if line and " — " in line:
                head, _, tail = line.partition(" — ")
                out.append({**it, "head": head.strip()[:60], "text": tail.strip()[:220]})
            else:
                out.append(it)
        uniq = []
        for it in out:  # одна й та сама порада двічі — лишаємо першу (GreenPost іде першим)
            w = self._stems(it.get("head", "") + " " + it["text"])
            if any(len(w & self._stems(u.get("head", "") + " " + u["text"])) >= 0.5 * max(1, min(len(w), len(self._stems(u.get("head", "") + " " + u["text"])))) for u in uniq):
                continue
            uniq.append(it)
        return uniq[:limit]

    @staticmethod
    def _stems(text):
        return {w[:5] for w in re.findall(r"[а-яіїєґ']{4,}", (text or "").lower())}

    def obs_list(self, chat, cat, ymd, page=0):
        """📝 Редагований список дня: торкніться пункту — змінити, затінити, зробити особистим."""
        d = dt.date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8]))
        md = d.strftime("%m-%d")
        title = "📌 Відзначається" if cat == "days" else DB.CATS[cat][0]
        notes = Notes()  # джерело — посиланням одразу після кожного пункту
        if cat == "days":
            rs_ = self.obs_on(d, chat)
            if any(not self.sourced(r) for r in rs_):
                self.verify_bg(d)  # без джерела не показуємо — шукаємо його у фоні
            who = self.plan_who(d)  # ✍️ виконавці з контент-плану й Редакції — і тут
            items = [(r["id"], self.obs_line(r, notes=notes) + who(r)) for r in rs_ if self.sourced(r)]
            hidden = len(self.obs_on(d, chat, hidden=True))
        else:
            if cat == "trad":  # 🪔 традиції, знайдені для зведення, — і в цьому списку (з джерелом; можна правити)
                x = self.store.get(f"dayx:{d.isoformat()}") or {}
                if not x.get("done") or (not x.get("trad") and not x.get("trad_h")) or self.trad_stale(x) or x.get("trad_folk") != 7:
                    self.extras_bg(d)  # ще не шукали (чи не шукали за назвою свята) — шукаємо у фоні
                if x.get("trad") and x.get("trad_day") == d.isoformat() and x.get("trad_v") == 2 and x.get("trad_folk") == 7:  # лише відібрані ШІ давні звичаї
                    for it in x["trad"]:
                        self.db_add(md, "trad", (it["head"] + " — " + it["text"]) if it.get("head") else it["text"], it.get("url", ""))
            items = [(it["id"], self.db_line(it, notes)) for it in self.db_items(md, cat, chat)]
            hidden = len(self.db_items(md, cat, chat, hidden=True))
        per = 8
        page = max(0, min(int(page or 0), max(0, (len(items) - 1) // per)))
        chunk = items[page * per:(page + 1) * per]
        hol_ = self.folk_holiday_of(d) if cat == "trad" else ""
        lines = [f"<b>{title} · {d.day} {MONTHS_GEN[d.month - 1]}</b>" + (f"\n🗓 До свята: <b>{esc(hol_)}</b>" if hol_ else ""), ""]
        lines += [(f"<blockquote>{page * per + i + 1}. {t}</blockquote>" if ("❗" in t[:8] or "‼️" in t[:12]) else f"{page * per + i + 1}. {t}")
                  for i, (_id, t) in enumerate(chunk)] or [
            ("Шукаю народні звичаї цього дня" + (f" і свята «{esc(self.folk_holiday_of(d))}»" if self.folk_holiday_of(d) else "")
             + " у джерелах — відкрийте список ще раз за хвилину." if cat == "trad" else "Порожньо.")]  # ❗ важливе — окремою цитатою
        lines += ["", "Торкніться номера, щоб змінити. Затінене не повертається при оновленні; додане — повторюється щороку. "
                  "Спільне редагують усі, 👤 особисте — лише ви."]
        open_ = "ob" if cat == "days" else "obi"
        nums = [(str(page * per + i + 1), self.cb(open_, _id)) for i, (_id, _t) in enumerate(chunk)]
        rows = [nums[i:i + 4] for i in range(0, len(nums), 4)]
        nav = []
        if page > 0:
            nav.append(("◀️", self.cb("obl", f"{cat}.{ymd}", page - 1)))
        if (page + 1) * per < len(items):
            nav.append(("▶️", self.cb("obl", f"{cat}.{ymd}", page + 1)))
        if nav:
            rows.append(nav)
        rows.append([("➕ Спільне", self.cb("obn", f"{cat}.{ymd}", "0")), ("➕ Особисте", self.cb("obn", f"{cat}.{ymd}", "1"))])
        if hidden:
            rows.append([(f"🌑 Затінені · {hidden}", self.cb("obs", f"{cat}.{ymd}"))])
        rows.append([("« Теми дня", self.cb("obh", "l"))])
        from footnotes import html_cut
        return html_cut("\n".join(lines), 4000), rows

    def obs_shadow(self, chat, cat, ymd):
        d = dt.date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8]))
        if cat == "days":
            items = [(r["id"], r["title"]) for r in self.obs_on(d, chat, hidden=True)]
        else:
            items = [(it["id"], it["text"]) for it in self.db_items(d.strftime("%m-%d"), cat, chat, hidden=True)]
        lines = ["🌑 <b>Затінені</b> — не показуються й не повертаються при оновленні з інтернету.", ""]
        lines += [f"{i + 1}. {esc(t)}" for i, (_id, t) in enumerate(items[:20])] or ["Порожньо."]
        rows = [[(f"↩️ {i + 1}. {t[:30]}", self.cb("obr", f"{'o' if cat == 'days' else 'd'}{_id}", ymd))] for i, (_id, t) in enumerate(items[:20])]
        rows.append([("« Список", self.cb("obl", f"{cat}.{ymd}"))])
        return "\n".join(lines)[:4000], rows

    def db_card(self, chat, iid):
        it = self.db_get(iid)
        if not it:
            return "Не знайдено.", [[("« Теми дня", self.cb("obh"))]]
        m, dd = int(it["md"][:2]), int(it["md"][3:])
        ymd = f"{self.today().year}{m:02d}{dd:02d}"
        text = (f"{DB.CATS.get(it['cat'], ('•',))[0]} · {dd} {MONTHS_GEN[m - 1]}\n\n{esc(it['text'])}\n\n"
                + ("👤 Особисте — бачите лише ви." if it["owner"] else "👥 Спільне — бачать і редагують усі."))
        rows = []
        if self.can_edit(chat, it["owner"]):
            rows.append([("✏️ Змінити", self.cb("obe", f"d{iid}")), ("🌑 Затінити", self.cb("obx", f"d{iid}"))])
            auto = it.get("imp") is None
            rows.append([(("❗ Важливе" if self.db_imp(it) else "▫️ Звичайне") + (" (авто)" if auto else "") + " — змінити", self.cb("obq", iid))])
        if not it["owner"]:
            rows.append([("👤 Копію в особисті", self.cb("obp", f"d{iid}"))])
        if it["url"].startswith("http"):
            rows.append([("🔗 Джерело", "url:" + it["url"])])
        rows.append([("« Список", self.cb("obl", f"{it['cat']}.{ymd}"))])
        return text, rows

    def obs_days(self, chat, ymd=None):
        """📅 Дні одним екраном, розділено: 📌 відзначається цього дня · ⏳ уже триває · 🔜 скоро (7 днів) — з джерелами."""
        try:
            d = dt.date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8])) if ymd else self.today()
        except (ValueError, TypeError):
            d = self.today()
        notes = Notes()
        rs = self.obs_on(d, chat)
        if any(not self.sourced(r) for r in rs):
            self.verify_bg(d)
        rs = [r for r in rs if self.sourced(r)]
        rs.sort(key=lambda r: -(r.get("imp_") or 0))  # ❗ важливе — першим
        who = self.plan_who(d)
        days = [r for r in rs if r["kind"] == "day"]
        ongoing = [r for r in rs if r["kind"] != "day"]
        soon, seen = [], {r["id"] for r in rs}
        for i in range(1, 8):
            x = d + dt.timedelta(days=i)
            for r in self.obs_on(x, chat):
                if r["kind"] == "day" and r["id"] not in seen and self.sourced(r):
                    seen.add(r["id"])
                    soon.append((x, r))
        soon.sort(key=lambda p: (p[0], -(p[1].get("imp_") or 0)))
        when = "Сьогодні" if d == self.today() else f"{d.day} {MONTHS_GEN[d.month - 1]}"
        parts = [f"<b>📅 Дні · {when}</b>"]

        def block(head, lines, fold=True):
            if lines:
                body = "\n".join(lines)
                parts.append(f"\n<b>{head} · {len(lines)}</b>\n" + (f"<blockquote expandable>{body}</blockquote>" if fold else body))

        block("📌 Відзначається", [self.obs_line(r, notes=notes) + who(r) for r in days], fold=False)
        block("⏳ Уже триває", [self.obs_line(r, notes=notes) + who(r) for r in ongoing])
        block("🔜 Скоро", [f"{x.day:02d}.{x.month:02d} {WD[x.weekday()]} · " + self.obs_line(r, notes=notes) for x, r in soon])
        if len(parts) == 1:
            parts.append("\nНа цей день нічого з підтвердженим джерелом не знайшлося — шукаю у фоні, загляньте трохи згодом.")
        parts.append("\n<i>❗ — наша тема (екологія, здоров'я, агро, енергетика) · «Уже триває» і «Скоро» розгортаються дотиком.</i>")
        prev, nxt = (d - dt.timedelta(days=1)).strftime("%Y%m%d"), (d + dt.timedelta(days=1)).strftime("%Y%m%d")
        rows = [[("◀️ Учора" if d == self.today() else "◀️", self.cb("obdy", prev)), ("Сьогодні", self.cb("obdy", self.today().strftime("%Y%m%d"))),
                 ("Завтра ▶️" if d == self.today() else "▶️", self.cb("obdy", nxt))],
                [("✏️ Змінити список", self.cb("obl", f"days.{d:%Y%m%d}")), ("⚠️ Важливі попереду", self.cb("obup"))],
                [("🗓 Календар", self.cb("obc", d.strftime("%Y%m"))), ("« Теми дня", self.cb("obh"))]]
        from footnotes import html_cut
        return html_cut("\n".join(parts), 4000), rows

    def obs_upcoming(self, chat):
        d = self.today()
        up = self.upcoming(chat, 60)
        lines = [f"⚠️ <b>Важливі дні попереду · {len(up)} за 60 днів</b>", "‼️ дуже важливі · ❗ важливі", ""]
        lines += [f"{x.day:02d}.{x.month:02d} {WD[x.weekday()]} · через {(x - d).days} дн. · {self.obs_line(r, link=True)}{self.plan_who(x)(r)}" for x, r in up[:40]] or ["Немає."]
        rows = [[("🔔 Коли попереджати", self.cb("obws"))], [("« Теми дня", self.cb("obh", "l"))]]
        return "\n".join(lines)[:4000], rows

    def warn_cfg(self, chat):
        c = self.store.get(f"obs_warn:{chat}") or {}
        if c.get("v") != 2:  # 30.11: старі (типові) налаштування скинуто — тепер усе вимкнено, доки не ввімкнете
            c = {}
        return {k: list(c.get(k, v)) for k, v in WARN_DEFAULT.items()}

    def obs_warn_screen(self, chat):
        c = self.warn_cfg(chat)
        opts = {"1": [0, 1, 2, 3, 7], "2": [1, 2, 3, 4, 7, 14]}
        lines = ["🔔 <b>Попередження про важливі дні</b>", "",
                 "Позначте, за скільки днів нагадувати (можна кілька). 0 — у сам день (окремо від ранкового зведення).",
                 f"❗ Важливі: {', '.join(map(str, sorted(c['1']))) or 'ні'} · ‼️ Дуже важливі: {', '.join(map(str, sorted(c['2']))) or 'ні'}",
                 "Гучно чи тихо — 🎛 Поведінка → 🔔 Сповіщення → «Попередження»."]
        rows = []
        for lvl, mark in (("1", "❗"), ("2", "‼️")):
            rows.append([((("✅" if n in c[lvl] else "▫️") + f"{mark}{n}"), self.cb("obwt", lvl, n)) for n in opts[lvl]])
        rows.append([("« Важливі попереду", self.cb("obup"))])
        return "\n".join(lines), rows

    def obs_period(self, what, chat=None):
        d = self.today()
        if what == "day":
            return self.obs_home(chat)
        lines, rows = [], []
        if what == "week":
            lines.append("🗓 <b>Найближчі 7 днів</b>")
            for i in range(7):
                x = d + dt.timedelta(days=i)
                items = [r for r in self.obs_on(x, chat) if r["kind"] == "day"]
                lines.append(f"\n<b>{x.day} {MONTHS_GEN[x.month - 1]}, {WD[x.weekday()]}</b>")
                lines += [self.obs_line(r) for r in items[:8]] or ["—"]
            weeks = {r["id"]: r for i in range(7) for r in self.obs_on(d + dt.timedelta(days=i), chat) if r["kind"] == "week"}
            if weeks:
                lines += ["", "<b>Тижні:</b>"] + [self.obs_line(r, True) for r in weeks.values()]
        elif what == "month":
            last = calendar.monthrange(d.year, d.month)[1]
            lines.append(f"📆 <b>{MONTHS[d.month - 1]} {d.year}</b>")
            months = {r["id"]: r for r in self.obs_on(d, chat) if r["kind"] in ("month", "week")}
            if months:
                lines += ["<b>Місячники й тижні:</b>"] + [self.obs_line(r, True) for r in months.values()]
            for day in range(1, last + 1):
                x = dt.date(d.year, d.month, day)
                items = [r for r in self.obs_on(x, chat) if r["kind"] == "day"]
                if items:
                    mark = "▶️ " if x == d else ("· " if x < d else "")
                    lines.append(f"\n{mark}<b>{day}</b>: " + "; ".join(DB.IMP_MARK[r["imp_"]] + esc(r["title"][:60]) for r in items[:4])
                                 + (f" (+{len(items) - 4})" if len(items) > 4 else ""))
        else:
            lines.append(f"🎆 <b>{d.year}</b>")
            years = {r["id"]: r for r in self.obs_on(d, chat) if r["kind"] == "year"}
            lines += ["<b>Роки тем:</b>"] + ([self.obs_line(r) for r in years.values()] or ["—"])
            lines.append("\n<b>Місячники за рік:</b>")
            for m in range(1, 13):
                ms = {r["id"]: r for r in self.obs_on(dt.date(d.year, m, 15), chat) if r["kind"] == "month"}
                if ms:
                    lines.append(f"{MONTHS[m - 1]}: " + "; ".join(esc(r["title"][:60]) for r in ms.values()))
        rows.append([("🗓 Календар", self.cb("obc", d.strftime("%Y%m"))), ("« Теми дня", self.cb("obh"))])
        return "\n".join(lines)[:4000], rows

    def obs_calendar(self, ym, chat=None):
        y, m = int(ym[:4]), int(ym[4:6])
        today = self.today()
        rows = [[(w, "m:noop") for w in WD]]
        week = [(" ", "m:noop")] * dt.date(y, m, 1).weekday()
        summary = []
        for day in range(1, calendar.monthrange(y, m)[1] + 1):
            x = dt.date(y, m, day)
            rs = self.obs_on(x, chat)
            top = max((r["imp_"] for r in rs if r["kind"] == "day"), default=-1)
            mark = IMP_MARK * 2 if top == 2 else IMP_MARK if top == 1 else ("˟" if any(r["fav"] for r in rs) else "")
            label = (f"▸{day}" if x == today else str(day)) + sub_count(len(rs)) + mark  # надрядкові знаки — цифра завжди видна
            week.append((label, self.cb("obd", x.strftime("%Y%m%d"))))
            if len(week) == 7:
                rows.append(week)
                week = []
        if week:
            rows.append(week + [(" ", "m:noop")] * (7 - len(week)))
        prev = (dt.date(y, m, 1) - dt.timedelta(days=1)).strftime("%Y%m")
        nxt = (dt.date(y, m, 28) + dt.timedelta(days=5)).strftime("%Y%m")
        rows.append([("◀️ " + MONTHS[int(prev[4:]) - 1], self.cb("obc", prev)), (MONTHS[int(nxt[4:]) - 1] + " ▶️", self.cb("obc", nxt))])
        rows.append([("➕ Свій день", self.cb("oba")), ("« Теми дня", self.cb("obh"))])
        return (f"🗓 <b>{MONTHS[m - 1]} {y}</b>\nꜝꜝ дуже важливий · ꜝ важливий · ˟ обраний · ₍₃₎ — скільки днів · ▸ — сьогодні.\n"
                "Торкніться дня — теми, списки, додавання й редагування."), rows

    def obs_day(self, ymd, chat=None):
        x = dt.date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8]))
        rs = self.obs_on(x, chat)
        when = "минуло" if x < self.today() else ("сьогодні" if x == self.today() else f"через {(x - self.today()).days} дн.")
        lines = [f'📅 <b><a href="{self.wiki_day_url(x)}">{x.day} {MONTHS_GEN[x.month - 1]}</a> {x.year}</b> · {when}', ""]
        lines += [self.obs_line(r, link=True) for r in rs] or ["Тем немає."]
        rows = [[(f"✍️ {clean_title(r['title'])}", self.cb("ob", r["id"]))] for r in rs[:6]]
        rows.append([("📝 Список дня", self.cb("obl", f"days.{ymd}")), ("➕ До цього дня", self.cb("obn", f"days.{ymd}", "0"))])
        rows.append([("🗓 Календар", self.cb("obc", ymd[:6])), ("« Теми дня", self.cb("obh"))])
        return "\n".join(lines)[:4000], rows

    def obs_card(self, oid, chat=None):
        r = self.obs(oid)
        if not r:
            return "Тему не знайдено.", [[("« Теми дня", self.cb("obh"))]]
        r["fav"] = int(oid) in self.favs(chat)
        why, since = DB.why_since(r)
        text = (f"{self.obs_line(r, True, link=True)}\n\n{KINDS.get(r['kind'])} · {'щороку' if r['yearly'] else 'разово'}"
                f" · {DB.IMP_NAMES[r['imp_']]}" + (" (авто)" if r.get("imp") is None and r["imp_"] else "")
                + f"\n📍 Чому сьогодні: {esc(why) or '—'}" + (f"\n🕰 Відзначають з {esc(since)} р." if since else "")
                + f"\n{'👤 Особиста — бачите лише ви' if r.get('owner') else '👥 Спільна — редагують усі'}"
                + f"\nДжерело: {esc(r['source'])}")
        edit = self.can_edit(chat, r.get("owner"))
        rows = [[("📱 Коротко", self.cb("obw", oid, "short")), ("📰 Новина", self.cb("obw", oid, "news")), ("📚 Велика", self.cb("obw", oid, "big"))],
                [(("⭐ В обраному" if r["fav"] else "☆ В обране"), self.cb("obf", oid)), ("❗ Важливість", self.cb("obv", oid))]]
        if edit:
            rows.append([("✏️ Назва теми", self.cb("obe", f"o{oid}")), ("📍 Чому/відколи", self.cb("oby", oid))])
        rows.append([("➕ До зведення", self.cb("obz", oid))] + ([("🌑 Затінити", self.cb("obx", f"o{oid}"))] if edit else []))
        if not r.get("owner"):
            rows.append([("👤 Копію в особисті", self.cb("obp", f"o{oid}"))])
        if r["url"].startswith("http"):
            rows.append([("🔗 Джерело", "url:" + r["url"])])
        rows.append([("« Теми дня", self.cb("obh"))])
        return text, rows

    # ----- написання на тему дня
    async def write_observance(self, chat, oid, size):
        r = self.obs(oid)
        if not r:
            return
        from .desk_ui import Progress
        pg = await Progress(self.host, chat, f"Тема дня: {r['title'][:60]}").start("🔎 Крок 1 з 3: шукаю свіже про тему…")
        try:
            cands = await self.web_candidates([f"\"{r['title'][:80]}\""], 72)
            if not cands:
                cands = await self.web_candidates([r["title"][:80]], 24 * 30)
            did = None
            if cands:
                await pg.set(f"⭐ Крок 2 з 3: оцінюю знайдене ({len(cands)})…")
                scored = await self.score(cands)
                ids = await self.save_finds("mode", f"obs-{oid}", scored)
                fs = self.desk.finds(ids=ids, sort="prio", limit=5)
                if fs:
                    await pg.set("✍️ Крок 3 з 3: ШІ пише чернетку…")
                    from .digestmode import format_style
                    did = await self.compose(chat, fs, size, size, f"📅 До теми: {r['title']}.", style=format_style("gp_day"))
                    return await pg.done("✅ Чернетку готово — нижче" if did else "ℹ️ Чернетку не написано", self.prompt_rows())
            await pg.set("✍️ Крок 3 з 3: свіжих новин немає — ШІ пише тематичний допис…")
            fake = [{"id": 0, "title": r["title"], "url": r["url"], "source": r["source"], "published": time.time(),
                     "snippet": f"{r['title']} ({KINDS.get(r['kind'])}). Свіжих новин не знайдено — напиши тематичний допис: що це за "
                                "день/тиждень, навіщо він, що може зробити читач. Без вигаданих цифр і подій.", "story_id": None}]
            from .digestmode import format_style
            did = await self.compose(chat, fake, size, size, "📅 Тематичний допис без свіжих новин — перевірте факти.", style=format_style("gp_day"))
            await pg.done("✅ Тематичний допис готовий — нижче" if did else "ℹ️ Чернетку не написано", self.prompt_rows())
        except Exception as exc:  # noqa: BLE001
            log.exception("write_observance")
            await pg.done(f"⚠️ Не вдалося: {esc(exc)[:300]}", self.prompt_rows())

    # ----- фон
    async def _obs_loop(self):
        __import__("notify").KIND.set("morning")  # 🔔 тип сповіщень для режимів людини
        try:  # ранкова розсилка — завжди справжнім ботом у чат, ніколи не «перехоплювачем» Mini App
            import miniapp
            miniapp.CAPTURE.set(None)
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(50)
        sent_day = None
        while True:
            await __import__('sleepgate').wait()  # 😴 у режимі сну — лише після пробудження
            try:
                if self.on():
                    now = dt.datetime.now(self.host.tz) if self.host.tz else dt.datetime.now()
                    if now.hour == 3 or self.obs_coverage() < 300:
                        if self.store.get("obs_last_fetch") != now.date().isoformat():
                            await self.prefetch()
                            self.store.set("obs_last_fetch", now.date().isoformat())
                    hm = self.store.get("obs_time") or "07:30"
                    today = now.date().isoformat()
                    hh, mm = (int(x) for x in hm.split(":"))
                    late = (now.hour * 60 + now.minute) - (hh * 60 + mm)
                    # не точна хвилина, а вікно 0–20 хв: інакше довге завантаження (контент-план, прогноз) о 07:29
                    # «перескакувало» 07:30 — і зведення того дня не приходило зовсім
                    if (self.store.get("obs_morning") is not False and 0 <= late <= 20 and sent_day != now.date()
                            and self.store.get("obs_sent") != today):  # один раз на день, навіть після перезапуску
                        sent_day = now.date()
                        self.store.set("obs_sent", today)
                        log.info("ранкове зведення «Сьогодні»: час %s, запізнення %d хв", hm, late)
                        await self.send_digest()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.exception("observances loop")
            await asyncio.sleep(30)

    def morning_digest_for(self, uid):
        """Чи отримує людина повне ранкове зведення («Сьогодні») — тоді окремий погодний ранковий звіт не дублюємо."""
        return bool(self.on() and self.store.get("obs_morning") is not False and uid in self.host.admins())

    async def send_digest(self):
        """Кожному — своє зведення (зі своїми особистими темами й обраним) і, окремо, попередження про важливі дні."""
        import notify
        d = self.today()
        try:  # ранкова розсилка — уже з перевіркою днів кількома джерелами
            await self.verify_days(d)
        except Exception:  # noqa: BLE001
            log.info("перевірка днів не вдалася", exc_info=True)
        for uid in dict.fromkeys(self.host.admins()):
            try:
                with notify.kind("morning"):
                    if notify.wanted(uid, "morning"):  # те саме зведення, що й кнопка «🌅 Сьогодні» (дні, погода, прикмети, список дня)
                        today = self.host.extra.get("today_screen")
                        if today:
                            text, rows = await today(uid)
                        else:
                            text, rows = await self.obs_digest(uid)
                        sent = await self.host.notify(uid, text, rows)
                        mid = getattr(sent, "message_id", None)
                        real = type(sent).__name__ == "Message"
                        log.info("ранкове зведення надіслано %s: повідомлення %s (%s)", uid, mid, "Telegram" if real else type(sent).__name__)
                        if not real:  # не дійшло в чат (перехоплено чи бот недоступний) — повтор напряму
                            import miniapp
                            miniapp.CAPTURE.set(None)
                            sent = await self.host.notify(uid, text, rows)
                            log.warning("ранкове зведення: повторне надсилання %s -> %s", uid, getattr(sent, "message_id", None))
                        self.store.set(f"obs_sent_msg:{uid}", [self.today().isoformat(), mid])
                    else:
                        log.info("ранкове зведення: %s вимкнув ранкові сповіщення", uid)
                with notify.kind("warn"):
                    if not notify.wanted(uid, "warn"):
                        continue
                    cfg = self.warn_cfg(uid)
                    soon = []
                    for i in sorted({n for v in cfg.values() for n in v}):
                        x = d + dt.timedelta(days=i)
                        for r in self.obs_on(x, uid):
                            if r["kind"] == "day" and r["imp_"] >= 1 and i in cfg[str(r["imp_"])]:
                                soon.append((i, x, r))
                    if soon:
                        lines = ["⚠️ <b>Попередження про важливі дні</b>", ""]
                        lines += [f"{'Сьогодні' if i == 0 else f'Через {i} дн.'} · {x.day:02d}.{x.month:02d} · {self.obs_line(r, link=True)}" for i, x, r in soon]
                        await self.host.notify(uid, "\n".join(lines)[:4000],
                                               [[("⚠️ Важливі попереду", self.cb("obup")), ("🔔 Коли попереджати", self.cb("obws"))]])
            except Exception:  # noqa: BLE001
                log.exception("obs digest for %s", uid)

    # ----- маршрути
    @staticmethod
    def _cy(x):
        cat, _, ymd = (x or "").partition(".")
        return cat or "days", ymd or dt.date.today().strftime("%Y%m%d")

    def author_screen(self, name, days=45):
        """✍️ Найближчі завдання виконавця з контент-плану (сьогодні й далі) + що вже було за тиждень."""
        data = self.store.get("cplan_data") or {}
        today = self.today()
        up, past = [], []
        for d, items in sorted(data.items()):
            try:
                day = dt.date.fromisoformat(d)
            except ValueError:
                continue
            for it in items:
                if canon(it.get("author")) != canon(name):
                    continue
                if today <= day <= today + dt.timedelta(days=days):
                    up.append((day, it))
                elif today - dt.timedelta(days=7) <= day < today:
                    past.append((day, it))
        wd = ["пн", "вт", "ср", "чт", "пт", "сб", "нд"]
        L = [f"✍️ {DB.person(name)} · найближчі завдання з контент-плану", ""]
        if up:
            L.append(f"<b>Далі · {len(up)}</b> (на {days} днів)")
            L += [f"• {d:%d.%m} {wd[d.weekday()]} — {esc(clean_title(it.get('title') or ''))}"
                  + (f" ({esc(it['where'])})" if it.get("where") else "") for d, it in up[:30]]
        else:
            L.append(f"Найближчі {days} днів завдань у плані немає.")
        if past:
            L += ["", f"<b>За минулий тиждень · {len(past)}</b>"] + [f"• {d:%d.%m} — {esc(clean_title(it.get('title') or ''))}" for d, it in past[-10:]]
        return "\n".join(L)[:4000], [[("« Сьогодні", "m:today"), ("🏠", "m:home")]]

    async def obs_route(self, chat, a, x, y):
        if a == "obau" and x:
            return None, self.author_screen(x)
        if a == "obh":
            return None, self.obs_home(chat, "" if x in ("", "-") else x)
        if a == "obt":
            return None, self.obs_period(x, chat)
        if a == "obc":  # 🗓 загальний календар злито з контент-планом: той самий екран
            return None, self.cplan_screen(chat, x)
        if a == "obd":
            return None, self.obs_day(x, chat)
        if a == "ob":
            return None, self.obs_card(x, chat)
        if a == "obi":
            return None, self.db_card(chat, x)
        if a == "obq":  # ❗ ручна позначка: авто → важливе → звичайне → авто
            it = self.db_get(x)
            if it and self.can_edit(chat, it["owner"]):
                nxt = {None: 1, 1: 0, 0: None}[it.get("imp") if it.get("imp") in (0, 1) else None]
                with closing(self.store.db()) as con, con:
                    con.execute("UPDATE daybook SET imp=? WHERE id=?", (nxt, int(x)))
            return None, self.db_card(chat, x)
        if a == "obl":
            return None, self.obs_list(chat, *self._cy(x), y or 0)
        if a == "obs":
            return None, self.obs_shadow(chat, *self._cy(x))
        if a == "obup":
            return None, self.obs_upcoming(chat)
        if a == "obdy":
            return None, self.obs_days(chat, x or None)
        if a == "slg":
            return await self.slg_route(chat, x, y)
        if a == "obcp":
            return None, self.cplan_screen(chat, x)
        if a == "obcnoai":  # 🤖 «без ШІ»: у календарі лише те, що внесено в файл контент-плану
            self.store.set("cplan_noai", not self.store.get("cplan_noai"))
            return ("✅ Показую лише з файлу плану" if self.store.get("cplan_noai") else "Показую й знайдене в інтернеті"), self.cplan_screen(chat, x)
        if a == "obcm":
            return None, self.cplan_months(chat, x)
        if a == "obcps":
            return None, self.cplan_status(chat)
        if a == "obcu":
            if not self.host.is_admin(chat):
                return "Лише адміністратори", None
            self.ask(chat, "obcu")
            return None, ("🔗 Надішліть посилання на контент-план (Google Таблицю або файл у Google Диску).", [[("« Стан", self.cb("obcps"))]])
        if a in ("obce", "obca", "obcd", "obcw", "obcx"):
            return await self.cplan_edit_route(chat, a, x)
        if a == "obcr":
            return None, self.cplan_replan(chat, x)
        if a == "mon":
            if x == "src":
                from plugins.weather import official as OF
                t, rows = self.mon_section(chat, x)
                bal = await OF.apify_balance()
                return None, ((t + "\n\n" + bal)[:4000] if bal else t, rows)
            return None, (self.mon_section(chat, x) if x else self.mon_screen(chat))
        if a == "obsec":
            k, _, ymd = (x or "").partition(".")
            return None, self.obs_section(chat, k, ymd or self.today().strftime("%Y%m%d"))
        if a == "obcpr":
            try:
                await self.ensure_cplan(force=True)
            except Exception as exc:  # noqa: BLE001
                self.store.set("cplan_status", [f"{type(exc).__name__}: {str(exc)[:120]}"])
            return None, self.cplan_status(chat)
        if a == "obws":
            return None, self.obs_warn_screen(chat)
        if a == "obwt":
            c = self.warn_cfg(chat)
            n = int(y or 0)
            c[x] = sorted(set(c.get(x, [])) ^ {n})
            self.store.set(f"obs_warn:{chat}", dict(c, v=2))
            return None, self.obs_warn_screen(chat)
        if a == "obw":
            self._bg(self.write_observance(chat, int(x), y))
            return "✍️ Пишу…", ("✍️ <b>Пишу на тему дня</b>\nУ чаті з ботом видно хід роботи (крок і секунди), потім прийде чернетка. Якщо ШІ відмовиться — «📋 Промт для іншого ШІ» або «🔁 Іншою моделлю».", [[("« Теми дня", self.cb("obh"))]])
        if a == "obz":
            r = self.obs(x)
            n = self.add_collected(chat, "text", f"📅 Тема дня: {r['title']}", r["source"], r["url"])
            return f"➕ У зведенні: {n}", self.obs_card(x, chat)
        if a == "obf":
            on = self.fav_toggle(chat, x)
            return ("⭐ В обраному" if on else "Прибрано з обраного"), self.obs_card(x, chat)
        if a == "obv":  # важливість: авто → звичайна → важлива → дуже важлива → авто
            r = self.obs(x)
            cur = r.get("imp")
            nxt = {None: 0, 0: 1, 1: 2, 2: None}[cur if cur in (0, 1, 2) else None]
            self.obs_set(x, imp=nxt)
            r = self.obs(x)
            return f"Важливість: {DB.IMP_NAMES[r['imp_']]}" + (" (авто)" if nxt is None else ""), self.obs_card(x, chat)
        if a in ("obx", "obr", "obp", "obe"):
            kind, iid = (x[:1], x[1:]) if x[:1] in ("o", "d") else ("o", x)
            item = self.obs(iid) if kind == "o" else self.db_get(iid)
            if not item:
                return "Не знайдено", self.obs_home(chat)
            if a == "obp":  # копія в особисті
                if kind == "o":
                    new = self.obs_add(item["title"], item["kind"], item["start"], item["finish"], item["yearly"], "особиста копія", item["url"], owner=chat)
                    return "👤 Додано в особисті", self.obs_card(new, chat) if new else self.obs_card(iid, chat)
                new = self.db_add(item["md"], item["cat"], item["text"], item["url"], owner=chat)
                return "👤 Додано в особисті", self.db_card(chat, new or iid)
            if not self.can_edit(chat, item.get("owner")):
                return "Це особисте — змінює лише автор", self.obs_home(chat)
            if a == "obe":
                self.ask(chat, "obe", [kind, int(iid)])
                return None, ("✏️ Напишіть новий текст.", [[("✖️ Скасувати", "m:cancel")]])
            hide = 1 if a == "obx" else 0
            (self.obs_set if kind == "o" else self.db_set)(iid, hidden=hide)
            if a == "obr":
                cat = "days" if kind == "o" else item["cat"]
                return "↩️ Повернуто", self.obs_shadow(chat, cat, y or self.today().strftime("%Y%m%d"))
            return "🌑 Затінено — не повернеться при оновленні", self.obs_home(chat, "l")
        if a == "oby":
            self.ask(chat, "oby", int(x))
            return None, ("📍 Чому саме цього дня й відколи? Формат: <code>пояснення | рік</code>\nНапр.: "
                          "<code>щороку в другий вівторок червня | 2004</code>", [[("✖️ Скасувати", "m:cancel")]])
        if a == "obn":
            cat, ymd = self._cy(x)
            self.ask(chat, "obn", [cat, ymd, y == "1"])
            who = "👤 особисте (бачите лише ви)" if y == "1" else "👥 спільне (бачать і редагують усі)"
            return None, (f"➕ Новий пункт, {who}. Повторюватиметься щороку цього дня.\nНапишіть текст"
                          + (" (для днів можна додати «| !» — важливий, «| !!» — дуже важливий)." if cat == "days" else "."),
                          [[("✖️ Скасувати", "m:cancel")]])
        if a == "obg":
            items = await self.ensure_garden(self.today(), force=True)
            body = "\n\n".join(f"• {esc(it['text'])} · <a href=\"{esc(it['url'])}\">{esc(it['url'].split('/')[2].removeprefix('www.'))}</a>"
                                for it in items) or "Порад у джерелах зараз не знайшлося — вигадувати їх бот не буде. Спробуйте згодом."
            return None, ("🌱 <b>Сад, город, господарство, тварини</b>\n\n" + body
                          + "\n\n<i>Дослівні уривки з українських сайтів; звіряйте з місцевими умовами.</i>",
                          [[("🔄 Пошукати ще", self.cb("obg")), ("« Теми дня", self.cb("obh"))]])
        if a == "obj":
            d = self.today()
            await self.ensure_lore(d)
            notes = Notes()
            parts = []
            for it in self.db_items(d.strftime("%m-%d"), "lore", chat):
                parts.append(esc(it["text"]) + (notes.mark(it.get("url"), _src_label(it.get("url"))) if it.get("url") else (" · <i>ваш запис</i>" if it.get("owner") else "")))
            body = "\n\n".join(parts) or "Для цього дня прикмет у джерелах не знайшлося — вигадувати їх бот не буде."
            return None, (f"📜 <b>Народний календар · {d.day} {MONTHS_GEN[d.month - 1]}</b>\n\n{body}"[:4000],
                          [[("📝 Редагувати", self.cb("obl", f"lore.{d.strftime('%Y%m%d')}")), ("« Теми дня", self.cb("obh"))]])
        if a == "obu":
            async def both():  # спершу найближче, далі — весь рік; усе у фоні, екран відповідає одразу
                await self.prefetch()
                await self.prefetch(refresh_days=0 if self.obs_coverage() >= 366 else 180)
            self._bg(both())
            return "🔄 Оновлюю у фоні — за хвилину-дві дані з'являться", self.obs_home(chat)
        if a == "obm":
            self.ask(chat, "obm")
            return None, ("⏰ О котрій надсилати теми дня? Напишіть час, напр. <code>07:30</code>, або «-», щоб вимкнути.", [[("✖️ Скасувати", "m:cancel")]])
        if a == "oba":
            self.ask(chat, "oba")
            return None, ("➕ Своя тема: <code>Назва | дата або період | щороку/разово | !/!!</code>\nНапр.:\n<code>День супу | 15.11</code>\n"
                          "<code>Тиждень інформування про грип | 01.11–07.11</code>\n<code>Місячник прибирання | 01.04–30.04 | щороку</code>\n"
                          "<code>День родини | 12.06 | щороку | !!</code> — ‼️ дуже важливий\n"
                          "Додайте «особисто», щоб бачили лише ви.",
                          [[("✖️ Скасувати", "m:cancel")]])
        return None, None

    async def obs_text(self, chat, key, data, text):
        t = text.strip()
        if key == "obcu":
            from . import contentplan as CP
            m = re.search(r"https://(?:docs|drive)\.google\.com/\S+", t)
            if not m or not CP.file_id(m.group(0)):
                return "Це не схоже на посилання Google Таблиці чи Диску", None
            self.store.set("cplan_urls", [m.group(0)])
            self.store.set("cplan_data", {})
            await self.ensure_cplan(force=True)
            return "🔗 Посилання збережено", self.cplan_status(chat)
        if key == "obce":  # ✏️ текст правки контент-плану — спершу перегляд, запис лише після «✅ Зберегти»
            return None, self.cplan_preview(chat, {**(data or {}), "new": t[:500]})
        if key == "obm":
            if t in ("-", "—"):
                self.store.set("obs_morning", False)
            elif re.fullmatch(r"\d{1,2}[:.]\d{2}", t):
                h, m = re.split(r"[:.]", t)
                self.store.set("obs_time", f"{int(h):02d}:{m}")
                self.store.set("obs_morning", True)
            return "Збережено", self.obs_home(chat)
        if key == "obe":
            kind, iid = data
            if kind == "o":
                self.obs_set(iid, title=t[:160])
                return "✏️ Змінено", self.obs_card(iid, chat)
            self.db_set(iid, text=t[:220])
            return "✏️ Змінено", self.db_card(chat, iid)
        if key == "oby":
            why, _, since = t.partition("|")
            self.obs_set(data, why=why.strip()[:120], since=re.sub(r"\D", "", since)[:4])
            return "📍 Збережено", self.obs_card(data, chat)
        if key == "obn":
            cat, ymd, personal = data
            md = f"{ymd[4:6]}-{ymd[6:8]}"
            owner = chat if personal else 0
            if cat == "days":
                title, _, flag = t.partition("|")
                oid = self.obs_add(title, kind_of(title) if kind_of(title) == "day" else "day", md, md, 1, "ваш запис", owner=owner)
                if oid and flag.strip() in ("!", "!!"):
                    self.obs_set(oid, imp=len(flag.strip()))
            else:
                self.db_add(md, cat, t, owner=owner)
            return "➕ Додано — повторюватиметься щороку", self.obs_list(chat, cat, ymd)
        if key == "oba":
            parts = [p.strip() for p in t.split("|")]
            dates = re.findall(r"(\d{1,2})[./](\d{1,2})(?:[./](\d{4}))?", parts[1] if len(parts) > 1 else "")
            if not parts[0] or not dates:
                return "Формат: Назва | 15.11 або 01.11–07.11", self.obs_home(chat)
            (d1, m1, y1), (d2, m2, y2) = dates[0], dates[-1]
            rest = " ".join(parts[2:]).lower()
            once = "раз" in rest or bool(y1)
            if once:
                yy = int(y1 or self.today().year)
                a, b = f"{yy}-{int(m1):02d}-{int(d1):02d}", f"{int(y2 or yy)}-{int(m2):02d}-{int(d2):02d}"
            else:
                a, b = f"{int(m1):02d}-{int(d1):02d}", f"{int(m2):02d}-{int(d2):02d}"
            oid = self.obs_add(parts[0], kind_of(parts[0]) if a == b or kind_of(parts[0]) != "day" else "week", a, b, 0 if once else 1,
                               "ваш запис", owner=chat if "особист" in rest else 0)
            imp = re.search(r"(!!|!)", rest)
            if oid and imp:
                self.obs_set(oid, imp=len(imp.group(1)))
            return "➕ Додано", self.obs_home(chat)
        return None, None
