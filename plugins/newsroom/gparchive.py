"""🌱 Архів GreenPost: усі дописи каналу @greenpostua (експорт Telegram від 22.03.2020) + нові дописи.

- Імпорт архіву (data/greenpost_archive.json.gz) у «наші публікації» (ours_posts) — один раз, у фоні.
- Повнота: нові дописи приходять самі (бот — адмін каналу), пропуски між експортом і сьогоднішнім днем
  та між перезапусками бот дотягує з вебпревʼю t.me/s/greenpostua (кожні 15 хв) (або службовим акаунтом, якщо він є).
- 🔎 Перевірка в архіві: чи було щось на тему, коли й скільки разів; відповідь на питання з архіву;
  знайдене — у збір для зведення «по минулих темах».
- Теми дня з архіву (data/greenpost_days.json) — у календар; дата з допису або з позначкою «неточна».
- Стиль: схожі давніші дописи GreenPost (з квітня 2022) — як зразок тону для нових текстів (не для фактів).
Публікувати бот сам нічого не публікує — лише чернетки на схвалення.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import gzip
import json
import logging
import re
import time
from contextlib import closing
from pathlib import Path

from plugins import esc

from .ourswrote import STOP, stems, words

log = logging.getLogger(__name__)
DATA = Path(__file__).parent / "data"
GP_SRC = "🌱GreenPost"
GP_USER = "greenpostua"
ARCH_V = 1
DAYS_V = 2  # +1: файл тем із архіву раніше був відсутній — імпорт ішов порожнім
STYLE_FROM = dt.datetime(2022, 4, 1).timestamp()
MONTHS_GEN = ["січня", "лютого", "березня", "квітня", "травня", "червня", "липня", "серпня", "вересня", "жовтня", "листопада", "грудня"]


def gstem(w):
    return w[:max(4, len(w) - 2)] if len(w) > 4 else w


def like_any(col, keys):
    """SQLite lower()/LIKE не знають кирилиці: шукаємо й з малої, й з великої літери."""
    cond = " OR ".join(f"{col} LIKE ? OR {col} LIKE ?" for _ in keys) or "1"
    args = []
    for k in keys:
        args += [f"%{k}%", f"%{k[:1].upper() + k[1:]}%"]
    return cond, tuple(args)


def post_url(pid, user=GP_USER):
    return f"https://t.me/{user}/{int(pid)}"


def load_archive():
    f = DATA / "greenpost_archive.json.gz"
    if not f.exists():
        return []
    with gzip.open(f, "rt", encoding="utf-8") as fh:
        return json.load(fh)  # [[id, unix, title, text], ...]


def load_days():
    f = DATA / "greenpost_days.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


def title_of(text, title=""):
    t = (title or (text or "").strip().split("\n")[0]).strip()
    return t[:300]


def day_source(d):
    """Позначка джерела теми дня з архіву: точна / неточна / перехідна."""
    if d["flag"] == "exact":
        return "архів GreenPost · дата з допису"
    if d["flag"] == "floating":
        return "архів GreenPost · ⚠️ перехідна дата" + (f" ({d['rule']})" if d.get("rule") else "") + ", перевірте"
    return "архів GreenPost · ⚠️ дата неточна (за днем публікації), перевірте"


def same_day(a: str, b: str) -> bool:
    """Чи це той самий день (для пропуску вже відомих): однакові назви або майже ті самі змістові основи."""
    na, nb = re.sub(r"[^\w]+", " ", a.lower()).strip(), re.sub(r"[^\w]+", " ", b.lower()).strip()
    if na == nb:
        return True
    sa = {w[:5] for w in na.split() if len(w) > 2 and w not in STOP}
    sb = {w[:5] for w in nb.split() if len(w) > 2 and w not in STOP}
    sa -= {"всесв", "міжна", "європ", "день", "тижде", "націо", "всеук"}
    sb -= {"всесв", "міжна", "європ", "день", "тижде", "націо", "всеук"}
    if not sa or not sb:
        return False
    return len(sa & sb) / len(sa | sb) >= 0.75


def year_stats(rows):
    by = {}
    for r in rows:
        y = dt.datetime.fromtimestamp(r["at"]).year
        by[y] = by.get(y, 0) + 1
    return " · ".join(f"{y}: {n}" for y, n in sorted(by.items()))


class GPArchiveUI:
    """Мікс до «Новинарні»."""

    # ----------------------------------------------------------- імпорт
    def gp_user(self):
        return (self.store.get("gp_channel") or GP_USER).lstrip("@").lower()

    def gp_import(self):
        """Архів -> ours_posts (раз; повторно — лише якщо зміниться ARCH_V). -> скільки додано."""
        if int(self.store.get("gp_arch_v") or 0) >= ARCH_V:
            return 0
        rows = load_archive()
        if not rows:
            return 0
        user = self.gp_user()
        n = 0
        with closing(self.desk.db()) as con, con:
            for pid, at, title, text in rows:
                url = post_url(pid, user)
                cur = con.execute("INSERT OR IGNORE INTO ours_posts(source,url,title,text,at,key,platform) VALUES(?,?,?,?,?,?,?)",
                                  (GP_SRC, url, title_of(text, title), text[:8000], float(at), "u:" + url, "tg"))
                n += cur.rowcount
        self.store.set("gp_arch_v", ARCH_V)
        self.store.set("gp_last_id", max(int(self.store.get("gp_last_id") or 0), max(r[0] for r in rows)))
        log.info("GreenPost archive: imported %s posts", n)
        return n

    def gp_days_import(self):
        """Теми дня з архіву -> календар. Уже відомі (будь-якою датою) пропускаємо. -> (додано, пропущено)."""
        if int(self.store.get("gp_days_v") or 0) >= DAYS_V:
            return 0, 0
        self._oinit()
        with closing(self.store.db()) as con:
            have = [r[0] for r in con.execute("SELECT title FROM observances")]
        added = skipped = 0
        user = self.gp_user()
        for d in load_days():
            if any(same_day(d["title"], h) for h in have):
                skipped += 1
                continue
            url = post_url(d["posts"][-1], user) if d.get("posts") else ""
            kind = "week" if d["title"].lower().startswith(("тиждень", "всесвітній тиждень", "міжнародний тиждень", "європейський тиждень")) else "day"
            if self.obs_add(d["title"], kind, d["md"], d["md"], 1, day_source(d), url):
                added += 1
                have.append(d["title"])
            else:
                skipped += 1
        self.store.set("gp_days_v", DAYS_V)
        self.store.set("gp_days_stat", [added, skipped])
        log.info("GreenPost days: +%s, skipped %s", added, skipped)
        return added, skipped

    async def _gp_boot(self):
        """Фоновий старт: імпорт архіву й тем дня, далі — дотягування пропусків кожні 30 хв."""
        await asyncio.sleep(20)
        try:
            await asyncio.to_thread(self.gp_import)
        except Exception:  # noqa: BLE001
            log.exception("GreenPost archive import failed")
        try:
            await asyncio.to_thread(self.gp_days_import)
        except Exception:  # noqa: BLE001
            log.exception("GreenPost days import failed")
        while True:
            await __import__('sleepgate').wait()  # 😴 у режимі сну — лише після пробудження
            try:
                await self.gp_sync()
            except Exception as exc:  # noqa: BLE001
                self.store.set("gp_sync_err", str(exc)[:200])
            await asyncio.sleep(900)  # кожні 15 хв: нові дописи й лічильники свіжих (🔥 сигнали)

    def gp_add(self, pid, text, at=None, metrics=None):
        """Один допис каналу -> архів. -> True, якщо новий."""
        text = (text or "").strip()
        if len(text) < 15:
            return False
        url = post_url(pid, self.gp_user())
        new = self.desk.add_ours(GP_SRC, url, title_of(text), text, at=at, key="u:" + url, metrics=metrics) is not None
        if int(pid) > int(self.store.get("gp_last_id") or 0):
            self.store.set("gp_last_id", int(pid))
        if new and (at is None or time.time() - at < 3 * 86400):  # свіжий допис каналу — звірити з чернетками
            try:
                self.gp_to_drafts(pid, text, url)
            except Exception:  # noqa: BLE001
                log.info("звірка допису з чернетками не вдалася", exc_info=True)
        return new

    def gp_to_drafts(self, pid, text, url=""):
        """📤 Опубліковане в каналі: чернетка про те саме — у «Опубліковані» (з «Нових» і «Схвалених» зникає);
        якщо такої чернетки не було — допис додається в «📤 Опубліковані». -> id чернетки."""
        post = {gstem(w) for w in words(text)}
        if not post:
            return None
        best, score = None, 0.0
        for d in self.store.drafts(("draft", "length_mismatch", "approved", "published"), since=time.time() - 21 * 86400, limit=300):
            if d.get("published_msg") and str(d["published_msg"]) == str(pid):
                return d["id"]  # бот сам опублікував — уже позначено
            head = {gstem(w) for w in words(d.get("headline") or "")}
            body = {gstem(w) for w in words((d.get("body") or "")[:1500])}
            sh = len(head & post) / len(head) if head else 0
            sb = len(body & post) / len(body | post) if body else 0
            sc = max(sh if len(head) >= 3 else 0, sb * 2)
            if sc > score:
                best, score = d, sc
        if best and score >= 0.6:
            if best["status"] != "published":
                self.store.update_draft(best["id"], keep_version=True, status="published", published_msg=int(pid))
            return best["id"]
        return self.store.add_draft(None, {"headline": title_of(text), "body": text, "sources": [url] if url else [],
                                           "notes": "Опубліковано в каналі напряму (не з чернеток бота)"}, status="published")

    def gp_drafts_backfill(self, days=7):
        """Разово: дописи каналу за останній тиждень, що вже були в архіві, — теж звірити з чернетками."""
        if self.store.get("gp_drafts_bf") == 1:
            return 0
        n = 0
        for r in self.desk.q("SELECT url, text FROM ours_posts WHERE source=? AND at>=? ORDER BY at", (GP_SRC, time.time() - days * 86400)):
            m = re.search(r"/(\d+)$", r["url"] or "")
            if m and self.gp_to_drafts(int(m.group(1)), r["text"], r["url"]):
                n += 1
        self.store.set("gp_drafts_bf", 1)
        return n

    async def gp_sync(self, pages=15):
        """Дотягує дописи, яких ще немає в архіві: вебпревʼю t.me/s/<канал> (сторінками назад до останнього відомого)."""
        try:
            self.gp_drafts_backfill()
        except Exception:  # noqa: BLE001
            log.info("звірка чернеток з каналом не вдалася", exc_info=True)
        from .collectors import parse_preview
        last = int(self.store.get("gp_last_id") or 0)
        user = self.gp_user()
        got, before = [], None
        c = await self.web._c()
        fresh = []  # перша сторінка — щоразу: оновлюємо лічильники свіжих дописів (для «🔥 незвично швидко набирає»)
        for _ in range(pages):
            r = await c.get(f"https://t.me/s/{user}" + (f"?before={before}" if before else ""))
            if r.status_code != 200:
                raise RuntimeError(f"t.me/s: HTTP {r.status_code}")
            _t, posts = parse_preview(r.text)
            if not posts:
                break
            if before is None:
                fresh = posts
            got += [p for p in posts if p["id"] > last]
            if posts[0]["id"] <= last + 1:
                break
            before = posts[0]["id"]
            await asyncio.sleep(1.5)
        added = 0
        for p in sorted({p["id"]: p for p in got}.values(), key=lambda p: p["id"]):
            at = None
            try:
                at = dt.datetime.fromisoformat(p["date"]).timestamp() if p.get("date") else None
            except ValueError:
                pass
            added += self.gp_add(p["id"], p["text"], at=at, metrics=p.get("metrics"))
        for p in fresh:
            if p.get("metrics"):
                self.desk.set_metrics("u:" + post_url(p["id"], user), p["metrics"])
        self.store.set("gp_sync_at", time.time())
        self.store.set("gp_sync_err", "")
        try:
            await self.viral_check()
        except Exception:  # noqa: BLE001
            log.exception("viral check")
        return added

    VIRAL_K = 2.0  # у скільки разів більше за звичне

    def viral_candidates(self, now_=None):
        """Дописи до 36 год, які вже перевищили звичні для нас показники (медіана за останні ~60 дописів старших за 2 доби)."""
        now_ = now_ or time.time()
        base = self.desk.q("SELECT views, likes, reposts, comments FROM ours_posts WHERE source=? AND at<? AND metrics_at>0 "
                           "ORDER BY at DESC LIMIT 60", (GP_SRC, now_ - 2 * 86400))
        if len(base) < 10:
            return []

        def med(col):
            xs = sorted(int(r[col] or 0) for r in base)
            return xs[len(xs) // 2]
        norm = {c: med(c) for c in ("views", "likes", "reposts", "comments")}
        out = []
        for r in self.desk.q("SELECT id, url, title, at, views, likes, reposts, comments FROM ours_posts WHERE source=? AND at>? AND metrics_at>0",
                             (GP_SRC, now_ - 36 * 3600)):
            hrs = max(0.5, (now_ - r["at"]) / 3600)
            hits = [(c, int(r[c] or 0), norm[c]) for c in norm if norm[c] >= (3 if c != "views" else 50) and int(r[c] or 0) >= self.VIRAL_K * norm[c]]
            if hits:
                out.append((dict(r), hits, hrs))
        return out

    async def viral_check(self):
        """🔥 Сигнал: допис незвично швидко набирає перегляди, реакції, поширення чи коментарі."""
        seen = set(self.store.get("viral_seen") or [])
        names = {"views": "переглядів", "likes": "реакцій", "reposts": "поширень", "comments": "коментарів"}
        for r, hits, hrs in self.viral_candidates():
            key = f"{r['id']}:" + ",".join(c for c, _v, _n in hits)
            if key in seen:
                continue
            seen.add(key)
            what = "; ".join(f"{v} {names[c]} (звично ~{n}, ×{v / max(1, n):.1f})" for c, v, n in hits)
            await self.host.notify_admins(f"🔥 <b>Допис незвично швидко набирає</b> — за {hrs:.0f} год: {what}\n"
                                          f"<a href=\"{esc(r['url'])}\">{esc((r['title'] or '')[:120])}</a>",
                                          [[("📈 Статистика тижня", self.cb("ws"))]])
        self.store.set("viral_seen", list(seen)[-500:])

    # ----------------------------------------------------------- канал
    async def gp_channel_post(self, post):
        """Допис з нашого каналу (бот — адмін) -> архів. -> True, якщо це наш канал."""
        ch = post.chat
        if (ch.username or "").lower() != self.gp_user():
            return False
        text = post.text or post.caption or ""
        at = post.date.timestamp() if getattr(post, "date", None) else None
        self.gp_add(post.message_id, text, at=at)
        return True

    async def on_my_chat_member(self, update, ctx):
        m = update.my_chat_member
        if not m:
            return
        ch, st = m.chat, m.new_chat_member.status
        if ch.type not in ("channel", "supergroup", "group"):
            return
        name = esc(ch.title or ch.username or str(ch.id))
        ours = (ch.username or "").lower() == self.gp_user()
        if st in ("administrator", "member"):
            if ours:
                n = await self.gp_sync()
                txt = (f"🌱 Бота додано в канал <b>{name}</b>. Тепер кожен новий допис потрапляє в архів GreenPost автоматично; "
                       f"пропущене дотягнуто: +{n}. Публікує в канал лише користувач.")
            else:
                txt = f"📡 Бота додано в {'канал' if ch.type == 'channel' else 'групу'} <b>{name}</b>. Дописи звідти бот побачить з першого нового."
            await self.host.notify_admins(txt, [[("🔎 Архів GreenPost", self.cb("gps"))]] if ours else None)
        elif st in ("left", "kicked"):
            await self.host.notify_admins(f"⚠️ Бота прибрали з <b>{name}</b>" + (" — нові дописи дотягуватиму з вебпревʼю раз на 30 хв." if ours else "."))

    # ----------------------------------------------------------- пошук
    def gp_search(self, q, limit=12):
        """-> (всі збіги, найкращі limit). Ранжування: скільки слів запиту збіглося, далі — свіжіші."""
        ws = words(q)
        if not ws:
            return [], []
        cond, args = like_any("(title||' '||text)", [gstem(w) for w in ws])
        rows = self.desk.q(f"SELECT id,source,url,title,text,at,views FROM ours_posts WHERE {cond} ORDER BY at DESC LIMIT 5000", args)
        need = max(1, (len(ws) + 1) // 2) if len(ws) > 1 else 1
        scored = []
        for r in rows:
            low = (r["title"] + " " + r["text"]).lower()
            hit = sum(1 for w in ws if gstem(w) in low)
            if hit >= need:
                head = sum(1 for w in ws if gstem(w) in r["title"].lower())
                scored.append((hit, head, r["at"], r))
        scored.sort(key=lambda x: (-x[0], -x[1], -x[2]))
        allr = [r for *_k, r in scored]
        return allr, allr[:limit]

    def gp_line(self, i, r):
        t = esc((r["title"] or r["text"].split("\n")[0])[:110])
        link = f"<a href=\"{esc(r['url'])}\">{t}</a>" if r["url"] else t
        d = dt.datetime.fromtimestamp(r["at"]).strftime("%d.%m.%Y")
        return f"{i}. {d} · {link}"

    def gp_screen(self, chat, q=""):
        n = self.desk.ours_count()
        last = self.store.get("gp_sync_at")
        L = ["🔎 <b>Перевірка в архіві GreenPost</b>", ""]
        rows = []
        if not q:
            L.append(f"У базі {n} наших публікацій (канал GreenPost від березня 2020 і все, що бот бачить зараз). "
                     "Надішліть тему або питання — знайду, чи писали ми про це, коли й скільки разів.")
            if last:
                L.append(f"Остання звірка з каналом: {dt.datetime.fromtimestamp(last):%d.%m %H:%M}.")
        else:
            allr, top = self.gp_search(q)
            self.store.set(f"gpq:{chat}", q)
            if not allr:
                L.append(f"За «{esc(q)}» в архіві нічого не знайдено — схоже, тема нова.")
            else:
                L.append(f"За «{esc(q)}» — <b>{len(allr)}</b> дописів. По роках: {year_stats(allr)}.")
                first = min(allr, key=lambda r: r["at"])
                L.append(f"Уперше: {dt.datetime.fromtimestamp(first['at']):%d.%m.%Y}; востаннє: "
                         f"{dt.datetime.fromtimestamp(max(r['at'] for r in allr)):%d.%m.%Y}.")
                L.append("")
                L += [self.gp_line(i, r) for i, r in enumerate(top, 1)]
                rows += [[("🤖 Відповідь з архіву", self.cb("gpa")), ("📥 У збір для зведення", self.cb("gpc"))]]
        rows += [[("✍️ Тема або питання", self.cb("gpq"))], [("« Новинарня", self.cb())]]
        return "\n".join(L)[:4000], rows

    async def gp_answer(self, chat, q):
        _a, top = self.gp_search(q, limit=10)
        if not top:
            return "За цим запитом в архіві нічого немає."
        ctx = "\n\n".join(f"[{i}] {dt.datetime.fromtimestamp(r['at']):%d.%m.%Y} {r['url']}\n{r['text'][:1200]}" for i, r in enumerate(top, 1))
        prompt = (f"Питання редактора: {q}\n\nНижче — наші давніші дописи GreenPost з архіву. Дай коротку відповідь (до 900 знаків) "
                  "лише на основі цих дописів: що й коли ми писали, як розвивалась тема. Посилайся номерами [n]. "
                  "Якщо в дописах відповіді немає — так і скажи.\n\nДОПИСИ:\n" + ctx)
        text, model = await self.engine.ask_ai(prompt, system="Ти — архіваріус редакції GreenPost. Не вигадуєш нічого понад надані дописи.",
                                               label="🔎 Архів GreenPost")
        links = "\n".join(f"[{i}] {r['url']}" for i, r in enumerate(top, 1) if r["url"])
        return f"🤖 <b>З архіву</b> · {esc(model)}\n\n{esc((text or '').strip())[:3000]}\n\n{esc(links)}"

    def gp_examples(self, text, n=2, max_chars=1800):
        """Схожі дописи GreenPost з квітня 2022 — зразок тону (для промтів)."""
        mine = stems(text[:1500])
        if len(mine) < 3:
            return ""
        top = sorted(mine, key=len, reverse=True)[:6]
        cond, args = like_any("text", top)
        rows = self.desk.q(f"SELECT text FROM ours_posts WHERE source=? AND at>=? AND ({cond}) ORDER BY at DESC LIMIT 800",
                           (GP_SRC, STYLE_FROM, *args))
        scored = []
        for r in rows:
            th = stems(r["text"][:1500])
            c = len(mine & th)
            if c >= 3:
                scored.append((c / max(1, min(len(mine), len(th))), r["text"]))
        scored.sort(key=lambda x: -x[0])
        out, size = [], 0
        for _s, t in scored[:n]:
            t = t[:900]
            if size + len(t) > max_chars:
                break
            out.append(t)
            size += len(t)
        if not out:
            return ""
        return ("СХОЖІ ДАВНІШІ ДОПИСИ GREENPOST — лише зразок тону й будови, НЕ джерело фактів:\n"
                + "\n---\n".join(out))

    async def gp_site_examples(self, text, n=1, max_chars=3500):
        """📰 Великі статті сайту greenpost.ua (з моніторингу «Наших») — зразок стилю й будови для біг ньюз; повний текст — зі сторінки."""
        rows = self.desk.q("SELECT url, text FROM ours_posts WHERE url LIKE 'https://greenpost.ua/%' ORDER BY at DESC LIMIT 300")
        if not rows:
            return ""
        mine = stems((text or "")[:1500])
        scored = sorted(((len(mine & stems(r["text"][:1500])), r["url"]) for r in rows), key=lambda x: -x[0])
        picks = [u for c, u in scored[:n] if c >= 2] or [rows[0]["url"]]
        import httpx
        out = []
        for url in picks:
            full = self.store.get("gpsite:" + url)
            if not full:
                try:
                    async with httpx.AsyncClient(timeout=20, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 OrionAI"}) as c:
                        r = await c.get(url)
                    body = re.search(r"(?is)<article\b.*?</article>", r.text)
                    html_ = body.group(0) if body else r.text
                    paras = [re.sub(r"<[^>]+>", "", p_).strip() for p_ in re.findall(r"(?is)<(?:p|h2|h3)\b[^>]*>(.*?)</(?:p|h2|h3)>", html_)]
                    import html as _h
                    full = "\n\n".join(_h.unescape(p_) for p_ in paras if len(p_) > 30)[:6000]
                    if full:
                        self.store.set("gpsite:" + url, full)
                except Exception:  # noqa: BLE001
                    full = ""
            if full:
                out.append(full[:max_chars])
        if not out:
            return ""
        return ("ВЕЛИКА СТАТТЯ З САЙТУ GREENPOST.UA — зразок стилю, будови, підзаголовків і довжини абзаців для великої публікації; "
                "НЕ джерело фактів:\n" + "\n---\n".join(out))

    def gp_prompt(self):
        f = Path(__file__).parent / "formats" / "gp_prompt.txt"
        return f.read_text(encoding="utf-8").strip() if f.exists() else ""

    async def gp_prompt_file(self, chat):
        bot = self.host.bot()
        if not bot:
            return
        import io
        from telegram import InputFile
        await bot.send_document(chat, InputFile(io.BytesIO(self.gp_prompt().encode("utf-8")), filename="GreenPost_prompt.txt"),
                                caption="📥 Промт GreenPost для соцмереж — тон, наративи, стиль, будова дописів.")

    # ----------------------------------------------------------- 🗄 знайдене моніторингом (рік)
    FS_RANGES = (("7", "🆕 7 днів", 7), ("30", "📅 Місяць", 30), ("365", "🗄 Рік", 380))

    def fs_screen(self, chat, q=""):
        rng = self.store.get(f"fsr:{chat}") or "30"
        days = next((d for k, _l, d in self.FS_RANGES if k == rng), 30)
        L = ["🗄 <b>Знайдене моніторингом</b>", "Усе, що бот знайшов у джерелах, зберігається щонайменше рік — шукайте, "
             "щоб не моніторити заново.", ""]
        rows = [[(("● " if k == rng else "") + lab, self.cb("fsg", k)) for k, lab, _d in self.FS_RANGES]]
        if q:
            ws = words(q)
            cond, args = like_any("raw_text", [gstem(w) for w in ws]) if ws else ("1", ())
            items = self.store_rows(f"SELECT id, created, source_name, source_url, raw_text FROM items WHERE created>? AND ({cond}) "
                                    "ORDER BY id DESC LIMIT 15", (time.time() - days * 86400, *args))
            L.append(f"За «{esc(q)}» · {len(items)}" + (" (показано 15)" if len(items) == 15 else ""))
            for r in items:
                t = esc((r["raw_text"] or "").strip().split("\n")[0][:100])
                link = f'<a href="{esc(r["source_url"])}">{t}</a>' if r["source_url"] else t
                L.append(f"• {dt.datetime.fromtimestamp(r['created']):%d.%m.%y} · {esc(r['source_name'] or '')[:30]} · {link}")
            if not items:
                L.append("Нічого — спробуйте ширший період.")
        else:
            L.append("Надішліть тему чи слова для пошуку.")
        self.store.set(f"fsq:{chat}", q)
        rows += [[("✍️ Що шукати", self.cb("fsq"))], [("« Новинарня", self.cb())]]
        return "\n".join(L)[:4000], rows

    def store_rows(self, sql, args):
        import sqlite3
        with closing(self.store.db()) as con:
            con.row_factory = sqlite3.Row
            return [dict(r) for r in con.execute(sql, args).fetchall()]

    async def gp_route(self, chat, a, x, y):
        if a == "fs":
            return None, self.fs_screen(chat, self.store.get(f"fsq:{chat}") or "")
        if a == "fsg":
            self.store.set(f"fsr:{chat}", x)
            return None, self.fs_screen(chat, self.store.get(f"fsq:{chat}") or "")
        if a == "fsq":
            self.ask(chat, "fsq")
            return None, ("🗄 Що шукати у знайденому моніторингом?", [[("✖️ Скасувати", "m:cancel")]])
        if a == "gpp":  # 📥 промт GreenPost: текст одним блоком (торкніться — скопіюється) + файл
            await self.gp_prompt_file(chat)
            return None, (f"<pre>{esc(self.gp_prompt())}</pre>"[:4096],
                          [[("📄 Ще раз файлом", self.cb("gppf"))], [("« Налаштування новинарні", self.cb("H2"))]])
        if a == "gppf":
            await self.gp_prompt_file(chat)
            return "📄 Надіслано файлом", None
        if a == "gps":
            return None, self.gp_screen(chat)
        if a == "gpq":
            self.ask(chat, "gpq")
            return None, ("🔎 Надішліть тему або питання, напр. <code>зубри Карпати</code> або "
                          "<code>що ми писали про Каховську ГЕС</code>.", [[("✖️ Скасувати", "m:cancel")]])
        q = self.store.get(f"gpq:{chat}") or ""
        if a == "gpa":
            if not q:
                return None, self.gp_screen(chat)
            await self.host.notify(chat, "🤖 Шукаю відповідь в архіві…")
            ans = await self.gp_answer(chat, q)
            return None, (ans[:4000], [[("« До результатів", self.cb("gpr"))]])
        if a == "gpc":
            _a, top = self.gp_search(q, limit=10)
            k = 0
            for r in top:
                k = self.add_collected(chat, "archive", r["text"], GP_SRC + dt.datetime.fromtimestamp(r["at"]).strftime(" %d.%m.%Y"), r["url"])
            return f"📥 У зборі: {k}", ("📥 Додано до збору {} дописів з архіву. Відкрийте «🧾 Зведення», щоб зробити зведення по минулій темі "
                                     "(можна додати й свіжі матеріали).".format(len(top)), [[("🧾 Зведення", self.cb("dg"))], [("« До результатів", self.cb("gpr"))]])
        return None, self.gp_screen(chat, q)

    async def gp_text(self, chat, key, data, text):
        if key == "fsq":
            return None, self.fs_screen(chat, text.strip()[:120])
        return None, self.gp_screen(chat, text.strip()[:120])
