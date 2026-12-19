"""📨 Переслане редакцією: новини, репости й посилання з редакційних чатів («Контент Грін Пост» тощо) — не окремими
завданнями, а підбіркою, розсортованою за темою, географією, тим, як часто ми таке публікуємо, і важливістю.

Без ШІ й без ключів: теми — ключові слова тем Новинарні (з правилами редакції: поранені від обстрілу — війна, ураження
струмом — енергетика), регіони — словник областей зі звіту, частота — наші публікації (сайт і канал) за 90 днів.
Голе посилання без тексту — бот читає заголовок сторінки; не вдалося — «❔ Несортовані».
"""
from __future__ import annotations

import re
import time
from contextlib import closing

from plugins import esc

URL_RE = re.compile(r"https?://\S+")
UNSORTED = "❔ Несортовані"
IMPORTANCE = [  # (ключ, назва, правило) — перший збіг
    ("fake", "⚠️ Може бути фейком", re.compile(r"(?i)\b(?:фейк\w*|чутк\w*|нібито|неперевірен\w*|кажуть|за непідтвердженими|ймовірно,? фейк|ипсо|іпсо)\b")),
    ("urgent", "🔴 Термінове", re.compile(r"(?i)\b(?:терміново|увага|щойно|блискавка|тривог\w*|вибух\w*|загинул\w*|загибл\w*|"
                                            r"евакуац\w*|надзвичайн\w*|аварі\w*|пожеж\w*|блекаут\w*|отруєнн\w*|breaking)\b")),
    ("important", "🟠 Важливе", re.compile(r"(?i)\b(?:уряд\w*|кабмін\w*|верховн\w* рад\w*|закон\w*|постанов\w*|міністерств\w*|"
                                           r"мінекології|рішення|штраф\w*|заборон\w*|тариф\w*|графік\w*)\b")),
    ("lasting", "🟢 Ще поживе", re.compile(r"(?i)\b(?:дослідженн\w*|науковц\w*|порад\w*|як \w+|чому|історі\w*|рейтинг\w*|огляд\w*)\b")),
]
ORDINARY = ("usual", "⚪️ Звичайна новина")
IMP_ORDER = [k for k, _n, _r in IMPORTANCE] + [ORDINARY[0]]
WORLD_RE = re.compile(r"(?i)\b(?:сша|європ\w*|єс\b|польщ\w*|німеччин\w*|франці\w*|британі\w*|китай\w*|інді\w*|япон\w*|"
                      r"туреччин\w*|світ\w*|оон\b|nasa|наса)\b")


def importance(text):
    for k, name, rx in IMPORTANCE:
        if rx.search(text or ""):
            return k, name
    return ORDINARY


def geography(text):
    """-> підпис місця: області України, «🇺🇦 Україна», «🌍 Світ» або «—»."""
    from plugins.newsroom.report import regions_of
    regs = regions_of(text)
    if regs:
        return "📍 " + ", ".join(regs[:2]) + ("…" if len(regs) > 2 else "")
    if WORLD_RE.search(text or ""):
        return "🌍 Світ"
    if re.search(r"(?i)україн", text or ""):
        return "🇺🇦 Україна"
    return "—"


def topic_of(text, topics, matches):
    """Перша тема Новинарні верхнього рівня, що підходить (з правилами редакції). -> (key, title) або (None, UNSORTED)."""
    low = (text or "").lower()
    for t in topics:
        if "_" in t["key"]:
            continue
        if matches(t, low):
            return t["key"], t["title"]
    return None, UNSORTED


def frequency(count):
    """Як часто ми про таке пишемо (наші публікації з теми за 90 днів)."""
    if count is None:
        return ""
    if count >= 30:
        return "📈 пишемо часто"
    if count >= 8:
        return "📊 пишемо іноді"
    if count >= 1:
        return "📉 пишемо рідко"
    return "🆕 у нас ще не було"


async def link_title(url):
    """Заголовок сторінки за голим посиланням (коротко, безкоштовно). Не вийшло — ""."""
    try:
        import httpx
        async with httpx.AsyncClient(timeout=8, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 OrionAI"}) as c:
            r = await c.get(url)
        html = r.text[:200000]
        m = re.search(r'(?is)<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', html) or \
            re.search(r"(?is)<title[^>]*>(.*?)</title>", html)
        d = re.search(r'(?is)<meta[^>]+(?:property=["\']og:description["\']|name=["\']description["\'])[^>]+content=["\']([^"\']+)', html)
        return " ".join(x.group(1).strip() for x in (m, d) if x)[:600]
    except Exception:  # noqa: BLE001
        return ""


def bare_link(text):
    rest = URL_RE.sub("", text or "").strip(" \n\t—-:")
    return bool(URL_RE.search(text or "")) and len(rest) < 12


class SortUI:
    """Мікс до «🗞 Редакції»: тека «📨 Переслане редакцією» і її показ у Новинарні за темою."""

    def fw_news(self):
        with closing(self.db()) as con:
            return [dict(r) for r in con.execute("SELECT * FROM items WHERE kind='news' AND hidden=0 AND done=0 ORDER BY at DESC LIMIT 400")]

    def fw_sort(self, rows, freq=True):
        """-> [{item, topic, title, imp, imp_name, geo, freq}] для кожної новини. freq=False — без запитів до бази публікацій (швидко)."""
        news = self.news_plugin()
        desk = getattr(news, "desk", None)
        topics = desk.topics() if desk else []
        matches = (lambda t, low: desk.matches_topic(t, low)) if desk else (lambda t, low: False)
        cache, out = {}, []
        for r in rows:
            text = (r.get("text") or "") + " " + (r.get("reason") if r.get("reason", "").startswith("🔗") else "")
            key, title = topic_of(text, topics, matches)
            if freq and key and key not in cache and desk:
                cache[key] = self.fw_count(desk, next(t for t in topics if t["key"] == key))
            imp, imp_name = importance(text)
            out.append({"item": r, "topic": key, "title": title, "imp": imp, "imp_name": imp_name, "geo": geography(text),
                        "freq": frequency(cache.get(key)) if key else ""})
        return out

    @staticmethod
    def fw_count(desk, topic):
        """Скільки наших публікацій (сайт, канал) з теми за 90 днів — за ключовими словами теми."""
        kws = [k.strip().lower() for k in (topic["keywords"] or "").split(",") if len(k.strip()) >= 4][:8]
        if not kws:
            return None
        cond = " OR ".join("lower(title||' '||text) LIKE ?" for _ in kws)
        try:
            r = desk.q(f"SELECT COUNT(*) AS n FROM ours_posts WHERE at>? AND ({cond})", (time.time() - 90 * 86400, *[f"%{k}%" for k in kws]))
            return int(r[0]["n"]) if r else 0
        except Exception:  # noqa: BLE001
            return None

    async def fw_enrich(self, limit=12):
        """Голі посилання без тексту — дочитуємо заголовок сторінки, щоб розсортувати (зберігається в reason як «🔗 …»)."""
        todo = [r for r in self.fw_news() if bare_link(r.get("text")) and not (r.get("reason") or "").startswith("🔗")][:limit]
        for r in todo:
            t = await link_title(URL_RE.search(r["text"]).group(0))
            with closing(self.db()) as con, con:
                con.execute("UPDATE items SET reason=? WHERE id=?", ("🔗 " + t if t else "🔗", r["id"]))
        return len(todo)

    def fw_screen(self, chat, topic="", group="imp"):
        rows_all = self.fw_sort(self.fw_news())
        if topic:
            rows_all = [x for x in rows_all if x["topic"] == topic]
        tname = next((x["title"] for x in rows_all), topic) if topic else ""
        head = f"📨 <b>Переслане редакцією{(' · ' + esc(tname)) if topic else ''} · {len(rows_all)}</b>"
        lines = [head, "<i>Новини, репости й посилання з редакційних чатів — підбіркою, не окремими завданнями.</i>", ""]
        if group == "topic":
            keyf, order = (lambda x: x["title"]), None
        elif group == "geo":
            keyf, order = (lambda x: x["geo"]), None
        else:
            keyf, order = (lambda x: x["imp_name"]), [n for _k, n, _r in IMPORTANCE] + [ORDINARY[1]]
        groups = {}
        for x in rows_all:
            groups.setdefault(keyf(x), []).append(x)
        names = sorted(groups, key=lambda g: (order.index(g) if order and g in order else 99, g == UNSORTED, g == "—", g))
        shown = 0
        for g in names:
            lines.append(f"<b>{esc(g)} · {len(groups[g])}</b>")
            for x in groups[g][:6]:
                r = x["item"]
                txt = (r.get("text") or "").strip()
                if bare_link(txt) and (r.get("reason") or "").startswith("🔗 "):
                    txt = r["reason"][2:]
                txt = URL_RE.sub("", txt).strip() or "посилання"
                meta = " · ".join(v for v in ((x["title"] if group != "topic" else ""), (x["geo"] if group != "geo" and x["geo"] != "—" else ""),
                                              (x["imp_name"].split(" ", 1)[0] if group != "imp" else ""), x["freq"]) if v)
                m = URL_RE.search(r.get("text") or "")
                link = r.get("url") or (m.group(0) if m else "")
                name = esc(txt[:90])
                item = '<a href="' + esc(link) + '">' + name + "</a>" if link else name
                lines.append("• " + item + (f"\n  <i>{esc(meta)}</i>" if meta else ""))
                shown += 1
            if len(groups[g]) > 6:
                lines.append(f"  <i>…і ще {len(groups[g]) - 6}</i>")
            lines.append("")
        if not rows_all:
            lines.append("Поки порожньо — щойно в редакційних чатах перешлють новину чи посилання, вона з'явиться тут."
                         if not topic else "З цієї теми редакція ще нічого не пересилала.")
        t = topic or "-"
        rows = [[(("• " if group == k else "") + n, self.cb("fw", t, k)) for k, n in (("imp", "⭐ Важливість"), ("topic", "🏷 Тема"), ("geo", "📍 Місце"))],
                [("🔗 Дочитати посилання", self.cb("fw", t, group, "en"))]]
        rows.append([("« Новинарня", "m:pl:news:D")] if topic else [("« Редакція", self.cb())])
        from footnotes import html_cut
        return html_cut("\n".join(lines).strip(), 4000), rows

    def fw_count_topic(self, topic):
        """Лише лічильник для кнопки в темі Новинарні — без частоти й без запитів до бази публікацій, щоб тема відкривалась так само швидко."""
        return sum(1 for x in self.fw_sort(self.fw_news(), freq=False) if x["topic"] == topic)
