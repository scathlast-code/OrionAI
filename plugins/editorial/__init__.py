"""🗞 Редакція: тихо збирає з редакційних чатів переслані новини, завдання, рішення й обговорення — списками з посиланнями
на конкретні повідомлення й відповідальними; плюс завдання з контент-плану (сайт, блог, соцмережі) з виконавцями.

У редакційні чати бот НІЧОГО не пише сам: ні уточнень, ні звітів, ні помилок. Усе редагують люди — будь-хто й будь-коли."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import re
import sqlite3
import time
from contextlib import closing

from plugins import Plugin as Base, esc

from .sorting import SortUI

log = logging.getLogger("orion.plugins.editorial")

SCHEMA = """
CREATE TABLE IF NOT EXISTS chats (id INTEGER PRIMARY KEY, title TEXT, username TEXT, on_ INTEGER NOT NULL DEFAULT 0, seen REAL);
CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY AUTOINCREMENT, chat INTEGER, msg INTEGER, kind TEXT, text TEXT,
    author TEXT, who TEXT DEFAULT '', url TEXT DEFAULT '', at REAL, done INTEGER DEFAULT 0, hidden INTEGER DEFAULT 0,
    day TEXT DEFAULT '', reason TEXT DEFAULT '', where_ TEXT DEFAULT '', key TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS people (name TEXT PRIMARY KEY, src TEXT, added REAL);
CREATE TABLE IF NOT EXISTS posts (id INTEGER PRIMARY KEY AUTOINCREMENT, chats TEXT, text TEXT, mode TEXT, at REAL, hm TEXT,
    last REAL DEFAULT 0, on_ INTEGER DEFAULT 1, by INTEGER, created REAL);
CREATE TABLE IF NOT EXISTS links (name TEXT PRIMARY KEY, uid INTEGER, username TEXT, at REAL);
CREATE TABLE IF NOT EXISTS accounts (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, uid INTEGER, username TEXT DEFAULT '', at REAL);
CREATE TABLE IF NOT EXISTS uprefs (uid INTEGER PRIMARY KEY, data TEXT NOT NULL DEFAULT '{}');
"""
# ⚙️ Особисте в «Редакції» — у кожного своє: порядок і фільтр списків, сповіщення, нагадування
UDEF = {"mine_first": True, "only_mine": False, "notify_assigned": True, "notify_new": "off", "remind": "", "show_done": False}
NEW_MODES = {"off": "вимкнено", "tasks": "лише нові завдання", "all": "усе нове з чатів"}
KINDS = {"news": "📰 Новини", "task": "✅ Завдання", "decision": "📌 Рішення", "talk": "💬 Обговорення"}
TALK = "💬 Обговорення й рішення"  # рішення й обговорення — один список (рішення позначені 📌)
TASK_RE = re.compile(r"(?i)\b(?:треба|потрібно|необхідно|зробити|зроби|зробіть|напиши|напишіть|додай|додайте|перевір\w*|опублікуй\w*|онови|оновіть|"
                     r"скинь|надішли\w*|переклади|змонтуй|зверстай|підготу\w*|завдання|дедлайн|до (?:завтра|понеділка|вівторка|"
                     r"середи|четверга|п.ятниці|суботи|неділі|\d{1,2}[.:]\d{2})|хто (?:візьме|напише|зробить)|візьм\w*|беру|прошу)\b")
DECISION_RE = re.compile(r"(?i)\b(?:вирішили|домовились|домовилися|рішення|затвердж\w*|погоджено|погодили|ухвалили|остаточно)\b")
TAKE_RE = re.compile(r"(?i)\b(?:я візьму|беру|візьму на себе|я напишу|я зроблю)\b")
WHERE_TASK = {"Сайт": "🌐 Сайт", "Блог": "✍️ Блог", "Соцмережі": "📱 Соцмережі", "SMM": "📱 Соцмережі"}
SOCIAL = {"Соцмережі", "SMM"}
# стан завдання: від «нове» до «готово»; для соцмереж — окремо по кожній мережі редакції
STATUS = {"new": "◽ Нове", "work": "🛠 У роботі", "review": "👀 На перевірці", "done": "✅ Готово"}
NET_STEP = {"new": "work", "work": "done", "done": "new"}
NET_MARK = {"new": "◽", "work": "🛠", "done": "✅"}
DRAFT_TO = {"draft": "work", "length_mismatch": "work", "approved": "review", "published": "done"}


def parse_day(t, today):
    """«30.11», «30.11.2026», «завтра», «сьогодні», «+3» → ISO-дата; «-» → None (без дедлайну); незрозуміле → False."""
    t = (t or "").strip().lower()
    if t in ("-", "—", "без"):
        return None
    if t in ("сьогодні",):
        return today.isoformat()
    if t in ("завтра",):
        return (today + dt.timedelta(days=1)).isoformat()
    if t in ("післязавтра",):
        return (today + dt.timedelta(days=2)).isoformat()
    m = re.fullmatch(r"\+\s*(\d{1,3})", t)
    if m:
        return (today + dt.timedelta(days=int(m[1]))).isoformat()
    m = re.fullmatch(r"(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?", t)
    if m:
        y = int(m[3]) + (2000 if m[3] and len(m[3]) == 2 else 0) if m[3] else today.year
        try:
            d = dt.date(y, int(m[2]), int(m[1]))
        except ValueError:
            return False
        if d < today - dt.timedelta(days=30) and not m[3]:
            d = d.replace(year=y + 1)
        return d.isoformat()
    return False


from .greet import GreetUI


TOP_HELP = ("🔝 <b>Найпопулярніші дописи для звіту</b>\n\nНадішліть таблицю — текстом (скопіюйте з Google Таблиць чи з відповіді Gemini) "
            "або файлом .xlsx / .csv. Перший рядок — заголовки:\n<code>Місяць | Соцмережа | Місце | Допис | Посилання | Дата | Охоплення | "
            "Реакції | Коментарі | Поширення | Збереження</code>\nОбов'язкові: «Соцмережа» і «Допис» або «Посилання». Місяць — ММ.РРРР "
            "(порожньо — місяць цього звіту). По 5–10 дописів на мережу. Бот лише розставить готове під кожну мережу.")


class Plugin(SortUI, GreetUI, Base):
    id = "red"
    icon = "🗞"
    title = "Редакція"
    version = "1.0"
    admin_only = False
    summary = ("Новини, завдання, рішення й обговорення з редакційних чатів — списками з посиланнями на повідомлення й відповідальними; "
               "завдання з контент-плану з виконавцями. У чати бот сам нічого не пише.")
    VIEWS = {"", "l", "i", "ch", "chc", "pp", "pc", "rep", "who", "po", "me", "parc", "prem", "pmg", "gr"}

    def is_view(self, args):
        if args and args[0] == "rep":
            return len(args) < 2 or args[1] in ("m", "q", "y", "e", "er", "x")
        if args and args[0] == "gr":  # 🎉 екран і «👁 що буде» — перегляд; вибір чату й перемикач — зміни
            return len(args) == 1 or args[1] in ("p", "q")
        return not args or args[0] in self.VIEWS
    REPORT_URL = "https://docs.google.com/presentation/d/1akz9pZoUv576-nLXmIJ-4nQBHTElNLcP/edit"

    def wake_times(self):
        """😴 Щоденні заплановані повідомлення в чати."""
        from sleepgate import before
        try:
            with closing(self.db()) as con:
                return sorted({before(r["hm"], 1) for r in con.execute("SELECT hm FROM posts WHERE on_=1 AND mode='daily' AND hm<>''")})
        except Exception:  # noqa: BLE001
            return []

    def wake_at(self):
        """😴 Одноразові заплановані повідомлення в чати."""
        try:
            with closing(self.db()) as con:
                rows = [dict(r) for r in con.execute("SELECT id, at FROM posts WHERE on_=1 AND mode='once' AND at>?", (time.time(),))]
            return [(f"post{r['id']}", dt.datetime.fromtimestamp(r["at"] - 60, self.tz())) for r in rows[:20]]
        except Exception:  # noqa: BLE001
            return []

    def __init__(self, host):
        super().__init__(host)
        self.db_path = self.dir / "editorial.db"
        with closing(self.db()) as con, con:
            con.executescript(SCHEMA)
            cols = {r[1] for r in con.execute("PRAGMA table_info(items)")}
            for col, typ in (("status", "TEXT DEFAULT ''"), ("nets", "TEXT DEFAULT ''"), ("news", "INTEGER DEFAULT 0")):
                if col not in cols:
                    con.execute(f"ALTER TABLE items ADD COLUMN {col} {typ}")
            if not con.execute("SELECT 1 FROM accounts LIMIT 1").fetchone():  # одна прив'язка на ім'я → кілька акаунтів
                con.execute("INSERT INTO accounts(name,uid,username,at) SELECT name,uid,COALESCE(username,''),at FROM links")

    def db(self):
        con = sqlite3.connect(self.db_path, timeout=15)
        con.row_factory = sqlite3.Row
        if not getattr(self, "_wal", False):  # WAL: читання не чекають на запис (фонові завдання не тримають кнопки)
            try:
                con.execute("PRAGMA journal_mode=WAL")
                self._wal = True
            except sqlite3.Error:
                pass
        return con

    # ---------------------------------------------------------------- люди
    def people(self):
        names = set()
        news = self.host.extra.get("plugin", lambda pid: None)("news")
        if news:
            for items in (news.store.get("cplan_data") or {}).values():
                names.update(i["author"] for i in items if i.get("author"))
        with closing(self.db()) as con:
            names.update(r[0] for r in con.execute("SELECT name FROM people"))
            gone = {r[0] for r in con.execute("SELECT name FROM people WHERE src IN ('removed', 'archived')")}
        from names import canon, excluded
        gone_u = {canon(g) for g in gone}
        out = {}
        for n in names:  # «Лариса», «ЛАРИСА», «Лара» — одна людина (показуємо одне ім'я)
            if n and canon(n) not in gone_u and not excluded(n):
                k = canon(n)
                if k not in out or (n.strip().upper() == k and not out[k].strip().upper() == k):
                    out[k] = n.strip()
        return sorted(out.values())

    def people_off(self, src):
        """🗄 архів (уже не працюють) або 🗑 видалені (додані помилково)."""
        with closing(self.db()) as con:
            return sorted(r[0] for r in con.execute("SELECT name FROM people WHERE src=?", (src,)))

    OWNER = "ОЛЕКСАНДР"  # власник і розробник бота (Саша, Василіск, itescvh): ніколи не видаляється й не архівується

    def set_person(self, name, src):
        from names import canon
        if src in ("removed", "archived") and canon(name) == self.OWNER:
            return
        with closing(self.db()) as con, con:
            con.execute("INSERT INTO people(name,src,added) VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET src=excluded.src", (name, src, time.time()))
            if src == "removed":  # помилково додане — прибираємо прив'язки й з усіх завдань
                con.execute("DELETE FROM accounts WHERE name=?", (name,))
                con.execute("UPDATE items SET who='' WHERE upper(who)=upper(?)", (name,))
            elif src == "archived":  # уже не працює — відкриті завдання звільняються (виконані лишаються в історії з іменем)
                con.execute("UPDATE items SET who='' WHERE upper(who)=upper(?) AND done=0", (name,))

    def open_tasks_of(self, name):
        from names import canon
        c = canon(name)
        with closing(self.db()) as con:
            return sum(1 for r in con.execute("SELECT who FROM items WHERE kind='task' AND hidden=0 AND done=0 AND who!=''") if canon(r[0]) == c)

    # ---------------------------------------------------------------- 📥 тихий збір із чатів
    @staticmethod
    def msg_url(chat, msg_id):
        if chat.username:
            return f"https://t.me/{chat.username}/{msg_id}"
        cid = str(chat.id)
        return f"https://t.me/c/{cid[4:] if cid.startswith('-100') else cid.lstrip('-')}/{msg_id}"

    @staticmethod
    def addressed(post, text):
        """Чи звернено повідомлення до конкретної людини: @згадка, відповідь іншій людині, ім'я когось із редакції, «хто візьме»."""
        import names as N
        if re.search(r"@\w{3,}", text) or re.search(r"(?i)\bхто (?:візьме|напише|зробить)\b", text):
            return True
        rep = getattr(post, "reply_to_message", None)
        if rep is not None and getattr(rep, "from_user", None) and getattr(post, "from_user", None) \
                and rep.from_user.id != post.from_user.id and not rep.from_user.is_bot:
            return True
        words = {w.upper() for w in re.findall(r"[A-Za-zА-ЯІЇЄҐа-яіїєґ']{3,}", text)}
        stems = {a for v in N.ALIASES.values() for a in v}
        return any(w in stems or any(w.startswith(a[:-1]) and len(a) > 3 for a in stems) for w in words)

    @staticmethod
    def classify(post, text):
        """Завдання — лише справжнє доручення: явне «завдання/дедлайн/доручаю» або прохання-дія, звернене до когось.
        Просто «треба було б…» без адресата, строку й того, хто бере, — обговорення."""
        if getattr(post, "forward_origin", None) is not None or getattr(post, "forward_date", None):
            return "news"
        if DECISION_RE.search(text):
            return "decision"
        if re.search(r"(?i)\b(?:завдання|дедлайн|доручаю|доручення)\b", text):
            return "task"
        deadline = re.search(r"(?i)\bдо (?:завтра|понеділка|вівторка|середи|четверга|п.ятниці|суботи|неділі|\d{1,2}[.:]\d{2}|кінця)", text)
        if TASK_RE.search(text) and (Plugin.addressed(post, text) or TAKE_RE.search(text) or deadline):  # кому / хто бере / до коли
            return "task"
        return "talk"

    async def on_channel_post(self, update, ctx):
        post = update.message if update.message and update.message.chat.type in ("group", "supergroup") else None
        if not post or (post.from_user and post.from_user.is_bot):
            return None
        ch = post.chat
        with closing(self.db()) as con, con:
            r = con.execute("SELECT on_ FROM chats WHERE id=?", (ch.id,)).fetchone()
            if not r:
                con.execute("INSERT INTO chats(id,title,username,on_,seen) VALUES(?,?,?,0,?)", (ch.id, ch.title or "", ch.username or "", time.time()))
        if not r:  # новий чат — питаємо адміністраторів ПРИВАТНО (у сам чат нічого не пишемо)
            await self.host.notify_admins(f"🗞 <b>Редакція</b>: бот бачить групу «{esc(ch.title or str(ch.id))}». Це редакційний чат? "
                                          "Якщо так — тихо збиратиму звідти новини, завдання, рішення й обговорення (у сам чат нічого не пишу).",
                                          [[("✅ Так, редакційний", self.cb("chon", ch.id)), ("💬 Чати", self.cb("ch"))]])
            return None
        if not r["on_"]:
            return None
        text = post.text or post.caption or ""
        if not text.strip():
            return None
        kind = self.classify(post, text)
        author = post.from_user.full_name if post.from_user else (post.sender_chat.title if post.sender_chat else "")
        who = ""
        mentions = re.findall(r"@(\w{4,})", text)
        if kind == "task" and TAKE_RE.search(text):
            who = author
        elif kind == "task" and mentions:
            who = "@" + mentions[0]
        with closing(self.db()) as con, con:
            con.execute("INSERT OR IGNORE INTO items(chat,msg,kind,text,author,who,url,at,key) VALUES(?,?,?,?,?,?,?,?,?)",
                        (ch.id, post.message_id, kind, text[:2000], author, who, self.msg_url(ch, post.message_id), time.time(),
                         f"m{ch.id}:{post.message_id}"))
            if author:
                con.execute("INSERT OR IGNORE INTO people(name,src,added) VALUES(?,?,?)", (author, "chat", time.time()))
            un = getattr(post.from_user, "username", None) if post.from_user else None
            if un:  # нікнейм, указаний для імені з плану, — тепер знаємо й ID людини
                con.execute("UPDATE accounts SET uid=? WHERE lower(username)=lower(?) AND uid IS NULL", (post.from_user.id, un))
        try:
            await self.notify_new(kind, text, self.msg_url(ch, post.message_id), ch.title or "")
        except Exception:  # noqa: BLE001
            pass
        return None

    # ---------------------------------------------------------------- 📋 завдання з контент-плану
    def sync_plan(self):
        """Позначки «сайт / блог / соцмережі» в плані — це завдання, імена — виконавці. Від сьогодні на 60 днів уперед."""
        if getattr(self, "_expired_on", None) != dt.date.today():  # ⏳ раз на день, у фоні — щоб кнопки не чекали
            try:
                asyncio.get_running_loop().run_in_executor(None, self._expire_safe)
            except RuntimeError:  # циклу немає (тести, скрипти) — одразу
                self._expire_safe()
        news = self.host.extra.get("plugin", lambda pid: None)("news")
        if not news:
            return
        data = news.store.get("cplan_data") or {}
        if not getattr(self, "_marks_cleaned", False):  # хибні «день сайту / день СММ» з кольорових клітинок (05.12) — раз за запуск
            self._marks_cleaned = True
            with closing(self.db()) as con, con:
                con.execute("DELETE FROM items WHERE chat=0 AND key LIKE 'p%' AND text IN ('день сайту','день СММ','день блогу','День сайту','День СММ','День блогу','None')")
        t0 = dt.date.today()
        lo, hi = t0.isoformat(), (t0 + dt.timedelta(days=60)).isoformat()  # минулі дні вже в архіві — не відроджуємо
        gone = {n.upper() for n in self.people_off("archived") + self.people_off("removed")}  # архівованим і видаленим завдань не даємо
        with closing(self.db()) as con, con:
            for day, items in data.items():
                if not (lo <= day <= hi):
                    continue
                topics = [i["title"] for i in items if not i.get("where")]
                for i in items:
                    where = i.get("where") or ""
                    reason = i["title"] if not where else (", ".join(topics[:2]) or "")
                    key = f"p{day}|{i['title']}|{where}"
                    con.execute("INSERT OR IGNORE INTO items(chat,msg,kind,text,author,who,url,at,day,reason,where_,key) "
                                "VALUES(0,0,'task',?,?,?,?,?,?,?,?,?)",
                                (i["title"], "контент-план", "" if str(i.get("author") or "").upper() in gone else (i.get("author") or ""),
                                 i.get("src") or "", time.time(), day, reason, where, key))

    def next_year_day(self, title, day):
        """Тема дня чи свято, що минуло: на яку дату вона випаде наступного року (той самий день чи перехідне свято —
        за календарем тем дня, ±40 днів). None — наступного року такої немає (або календар тем недоступний)."""
        news = self.host.extra.get("plugin", lambda pid: None)("news")
        if not (news and hasattr(news, "obs_on") and hasattr(news, "_tkey")):
            return None
        try:
            d0 = dt.date.fromisoformat(day)
            key = news._tkey(title)
            try:
                same = d0.replace(year=d0.year + 1)
            except ValueError:  # 29 лютого
                same = d0.replace(year=d0.year + 1, day=28)
            for off in [0] + [s * k for k in range(1, 41) for s in (1, -1)]:
                x = same + dt.timedelta(days=off)
                if any(news._tkey(r.get("title")) == key for r in news.obs_on(x) if r.get("kind") == "day"):
                    return x
        except Exception:  # noqa: BLE001
            log.info("наступний рік: не визначено «%s»", title, exc_info=True)
        return None

    def _expire_safe(self):
        try:
            self.expire_tasks()
        except Exception:  # noqa: BLE001
            log.warning("завдання: прострочені не оброблено", exc_info=True)

    def expire_tasks(self, today=None):
        """⏳ Прострочені завдання: теми дня й свята з плану — переносимо на їхню дату наступного року (без виконавця:
        люди оберуть самі), решту — в архів. Раз на день. → (перенесено, в архіві)."""
        today = today or dt.date.today()
        if getattr(self, "_expired_on", None) == today:
            return 0, 0
        self._expired_on = today
        moved = archived = 0
        with closing(self.db()) as con:  # читаємо й думаємо БЕЗ запису — щоб не тримати базу (кнопки чекали б на неї)
            rs = [dict(r) for r in con.execute("SELECT * FROM items WHERE kind='task' AND hidden=0 AND done=0 AND day<>'' AND day<?",
                                               (today.isoformat(),))]
        plan = [(r, self.next_year_day(r["text"], r["day"]) if r["chat"] == 0 and not r.get("where_") else None) for r in rs]
        with closing(self.db()) as con, con:  # короткий запис
            for r, nxt in plan:
                if nxt:  # тема дня / свято з плану — на дату наступного року, без виконавця
                    con.execute("INSERT OR IGNORE INTO items(chat,msg,kind,text,author,who,url,at,day,reason,where_,key) "
                                "VALUES(0,0,'task',?,?,'',?,?,?,?,'',?)",
                                (r["text"], r.get("author") or "контент-план", r.get("url") or "", time.time(), nxt.isoformat(),
                                 r.get("reason") or "", f"p{nxt.isoformat()}|{r['text']}|"))
                    moved += 1
                con.execute("UPDATE items SET hidden=2 WHERE id=?", (r["id"],))  # 2 — архів (не видалено: видно в історії)
                archived += 1
        if moved or archived:
            log.info("завдання: перенесено на наступний рік %d, в архів %d", moved, archived)
        return moved, archived

    def up(self, uid):
        with closing(self.db()) as con:
            r = con.execute("SELECT data FROM uprefs WHERE uid=?", (int(uid),)).fetchone()
        try:
            d = json.loads(r[0]) if r else {}
        except ValueError:
            d = {}
        return {**UDEF, **d}

    def set_up(self, uid, **kw):
        d = self.up(uid)
        d.update(kw)
        with closing(self.db()) as con, con:
            con.execute("INSERT INTO uprefs(uid, data) VALUES(?,?) ON CONFLICT(uid) DO UPDATE SET data=excluded.data",
                        (int(uid), json.dumps({k: d[k] for k in UDEF}, ensure_ascii=False)))
        return d

    def users_with(self, pred):
        with closing(self.db()) as con:
            uids = [r[0] for r in con.execute("SELECT uid FROM uprefs")]
        return [u for u in uids if pred(self.up(u))]

    def uids_of(self, name):
        """Акаунти Telegram, прив'язані до імені виконавця (може бути кілька)."""
        return sorted({a["uid"] for a in self.accounts(name) if a.get("uid")})

    def me_screen(self, chat):
        u = self.up(chat)
        names = self.my_names(chat)
        yn = lambda v: "так" if v else "ні"  # noqa: E731
        text = ("⚙️ <b>Мої налаштування редакції</b>\n<i>Лише для вас — інші бачать своє.</i>\n\n"
                f"🙋 Я в контент-плані й чатах: {', '.join(f'<code>{esc(n.upper())}</code>' for n in names) if names else 'ще не вказано — «👥 Люди» → своє ім’я → «🙋 Це я»'}\n"
                f"⬆️ Мої завдання першими: {yn(u['mine_first'])}\n"
                f"👤 Показувати лише мої: {yn(u['only_mine'])}\n"
                f"✅ Показувати й виконані: {yn(u['show_done'])}\n"
                f"🔔 Мене призначили виконавцем — сповіщати: {yn(u['notify_assigned'])}\n"
                f"📥 Нове з редакційних чатів — сповіщати: {NEW_MODES[u['notify_new']]}\n"
                f"⏰ Щоденне нагадування про мої завдання: {u['remind'] or 'вимкнено'}")
        nxt = {"off": "tasks", "tasks": "all", "all": "off"}[u["notify_new"]]
        rows = [[("⬆️ Мої першими: " + yn(u["mine_first"]), self.cb("mef", "mine_first")), ("👤 Лише мої: " + yn(u["only_mine"]), self.cb("mef", "only_mine"))],
                [("✅ Виконані: " + yn(u["show_done"]), self.cb("mef", "show_done")), ("🔔 Призначення: " + yn(u["notify_assigned"]), self.cb("mef", "notify_assigned"))],
                [("📥 Нове з чатів: " + NEW_MODES[u["notify_new"]], self.cb("men", nxt))],
                [("⏰ Нагадування: " + (u["remind"] or "вимк."), self.cb("met")), ("🙋 Хто я", self.cb("pp"))],
                [("« Редакція", self.cb())]]
        return text, rows

    async def notify_new(self, kind, text, url, chat_title):
        """📥 Сповіщення тим, хто сам цього захотів (у налаштуваннях) — лише в особисті, у редакційні чати нічого."""
        for uid in self.users_with(lambda u: u["notify_new"] == "all" or (u["notify_new"] == "tasks" and kind == "task")):
            await self.host.notify(uid, f"📥 <b>{KINDS.get(kind, kind)}</b> · {esc(chat_title)}\n{esc(text[:300])}"
                                   + (f'\n<a href="{esc(url)}">повідомлення</a>' if url else ""), [[("🗞 Редакція", self.cb())]])

    async def notify_assigned(self, iid, name, by=None):
        with closing(self.db()) as con:
            r = con.execute("SELECT * FROM items WHERE id=?", (int(iid),)).fetchone()
        if not r:
            return
        for uid in self.uids_of(name):
            if uid == by or not self.up(uid)["notify_assigned"]:
                continue
            await self.host.notify(uid, f"🔔 Вас призначено виконавцем: {esc(self.task_line(dict(r)))}", [[("✍️ Відкрити", self.cb("i", iid))]])

    async def remind_due(self, now):
        hm = now.strftime("%H:%M")
        for uid in self.users_with(lambda u: u["remind"] == hm):
            key = f"{uid}:{now.date()}"
            if key in getattr(self, "_reminded", set()):
                continue
            self._reminded = getattr(self, "_reminded", set()) | {key}
            rs = self.my_tasks(uid, None, now.date().isoformat(), 15)
            if rs:
                await self.host.notify(uid, f"⏰ <b>Ваші редакційні завдання</b> на сьогодні й прострочені · {len(rs)}\n\n"
                                       + "\n".join(f"• {esc(self.task_line(r))}" for r in rs), [[("✅ Завдання", self.cb("l", "task"))]])

    def my_open(self, chat):
        """(усі відкриті завдання, з них — на цю людину за іменем у Telegram)."""
        try:
            self.sync_plan()
        except Exception:  # noqa: BLE001
            pass
        names = self.my_names(chat)
        with closing(self.db()) as con:
            n = con.execute("SELECT COUNT(*) FROM items WHERE kind='task' AND hidden=0 AND done=0").fetchone()[0]
            from names import canon
            cs = {canon(x) for x in names}
            mine = sum(1 for r in con.execute("SELECT who FROM items WHERE kind='task' AND hidden=0 AND done=0 AND who!=''") if canon(r[0]) in cs)
        return n, mine

    def accounts(self, name):
        """Усі акаунти Telegram, прив'язані до людини (за будь-яким її іменем; одна людина може мати кілька акаунтів)."""
        from names import canon
        c = canon(name)  # SQLite upper() не знає кирилиці — порівнюємо в Python
        with closing(self.db()) as con:
            return [dict(r) for r in con.execute("SELECT * FROM accounts ORDER BY id") if canon(r["name"]) == c]

    def my_variants(self, chat):
        """Усі варіанти імен цієї людини великими літерами (Лара, Лариса, LARANIKOS…) — для пошуку в завданнях."""
        from names import all_names
        out = set()
        for n in self.my_names(chat):
            out |= {x.upper() for x in all_names(n)}
        return sorted(out)

    def my_names(self, chat):
        """Імена з плану/чатів, прив'язані до цього користувача Telegram (усі варіанти імені — як одне)."""
        from names import canon
        with closing(self.db()) as con:
            raw = [r[0] for r in con.execute("SELECT name FROM accounts WHERE uid=?", (int(chat),))]
        out = {}
        for n in raw:
            out.setdefault(canon(n), n)
        return sorted(out.values())

    def my_tasks(self, chat, day_from=None, day_to=None, limit=10):
        """Відкриті завдання, де ця людина — виконавець (за прив'язаними іменами): напр. «написати про день на сайт»."""
        names = self.my_names(chat)
        if not names:
            return []
        from names import canon
        cs = {canon(x) for x in names}
        q = "SELECT * FROM items WHERE kind='task' AND hidden=0 AND done=0 AND who!=''"
        args = []
        if day_from:
            q += " AND day>=?"
            args.append(day_from)
        if day_to:
            q += " AND day<=?"
            args.append(day_to)
        with closing(self.db()) as con:
            rs = [dict(r) for r in con.execute(q + " ORDER BY CASE WHEN day='' THEN 1 ELSE 0 END, day", args) if canon(r["who"]) in cs]
        return rs[:limit]

    @staticmethod
    def task_line(r):
        what = WHERE_TASK.get(r.get("where_") or "", "")
        head = f"{what}: " if what else ""
        verb = "написати про «" + r["text"] + "»" if r.get("chat") == 0 else r["text"]
        when = f" · до {r['day'][8:]}.{r['day'][5:7]}" if r.get("day") else ""
        why = f" (день «{r['reason'][:50]}»)" if r.get("reason") and r.get("where_") and r["reason"] != r["text"] else ""
        return head + verb[:140] + why + when

    def assigned(self, day):
        """Виконавці, призначені в боті, для днів контент-плану: {назва: [(хто, де)]}."""
        out = {}
        with closing(self.db()) as con:
            for r in con.execute("SELECT text, reason, who, where_ FROM items WHERE chat=0 AND day=? AND who<>'' AND hidden=0", (day,)):
                out.setdefault(r["reason"] if r["where_"] and r["reason"] else r["text"], []).append((r["who"], r["where_"]))
        return out

    # ---------------------------------------------------------------- екрани
    def counts(self):
        with closing(self.db()) as con:
            return {k: con.execute("SELECT COUNT(*) FROM items WHERE kind=? AND hidden=0 AND done=0", (k,)).fetchone()[0] for k in KINDS}

    def home(self, chat):
        try:
            self.sync_plan()
        except Exception:  # noqa: BLE001
            pass
        c = self.counts()
        with closing(self.db()) as con:
            on = con.execute("SELECT COUNT(*) FROM chats WHERE on_=1").fetchone()[0]
            nobody = con.execute("SELECT COUNT(*) FROM items WHERE kind='task' AND hidden=0 AND done=0 AND who=''").fetchone()[0]
        text = ("🗞 <b>Редакція</b>\n\n"
                f"Редакційних чатів: {on}" + ("" if on else " — додайте бота в редакційні чати, і він запитає вас тут, чи збирати з них") + "\n"
                + f"{KINDS['task']}: {c['task']}\n📰 Новини з чатів: {c['news']}\n{TALK}: {c['decision'] + c['talk']}" + (f"\n◽ Без відповідального: {nobody}" if nobody else ""))
        drafts = self.drafts_new()
        rows = [[(f"{KINDS['task']} · {c['task']}", self.cb("l", "task")), (f"📰 Новини · {c['news'] + drafts}", self.cb("l", "news"))],
                [(f"{TALK} · {c['decision'] + c['talk']}", self.cb("l", "talk")), (f"📨 Переслане · {c['news']}", self.cb("fw"))],
                [("💬 Редакційні чати", self.cb("ch")), ("👥 Люди", self.cb("pp"))],
                [("🎉 Привітання", self.cb("gr"))],
                [("📋 Контент-план", "m:pl:news:obcp"), ("📊 Звіт", self.cb("rep"))],
                [("⚙️ Мої налаштування", self.cb("me"))]]
        return text, rows

    def news_plugin(self):
        return self.host.extra.get("plugin", lambda pid: None)("news")

    def drafts_new(self):
        news = self.news_plugin()
        try:
            return int(news.store.stats()["new"]) if news else 0
        except Exception:  # noqa: BLE001
            return 0

    def list_screen(self, chat, kind, page=0, mode=None):
        u = self.up(chat)
        mode = mode or ("all" if u["show_done"] else "open")
        cond = "hidden=0 AND done=0" if mode == "open" else "hidden=0"
        if kind == "decision":
            kind = "talk"
        kinds = ("decision", "talk") if kind == "talk" else (kind,)
        with closing(self.db()) as con:
            rs = [dict(r) for r in con.execute(f"SELECT * FROM items WHERE kind IN ({','.join('?' * len(kinds))}) AND {cond} "
                                               "ORDER BY CASE WHEN day='' THEN 1 ELSE 0 END, day, at DESC", kinds)]
        from names import canon
        mine = {canon(x) for x in self.my_names(chat)}
        if u["only_mine"] and mine and kind == "task":
            rs = [r for r in rs if canon(r.get("who")) in mine]
        if u["mine_first"]:
            rs.sort(key=lambda r: canon(r.get("who")) not in mine)  # свої — першими, але видно всі
        per = 8
        page = max(0, min(int(page or 0), max(0, (len(rs) - 1) // per)))
        chunk = rs[page * per:(page + 1) * per]
        title = TALK if kind == "talk" else KINDS[kind]
        lines = [f"<b>{title} · {len(rs)}</b>", ""]
        if kind == "news":  # 📰 Новини: і з редакційних чатів, і вся робота з новинами (чернетки, пошук, джерела, архів)
            lines = [f"📰 <b>Новини</b>", "", f"📥 Нових чернеток: <b>{self.drafts_new()}</b> — перешліть сюди будь-який допис, і він стане чернеткою.",
                     "🔎 Теми нижче (🔥 гарячі, ♾ вічні, 🌿 екологія, 🌾 агро, 🩺 здоровʼя, ⚡️ енергетика…): бот знайде свіже, перевірить і напише.",
                     "", f"<b>З редакційних чатів · {len(rs)}</b>"]
        for n, r in enumerate(chunk, page * per + 1):
            lines.append(f"{n}. {'📌 ' if r['kind'] == 'decision' and kind == 'talk' else ''}{self.line(r)}")
        if not rs:
            lines.append("Поки порожньо." if kind != "news" else "Поки нічого — з'являться, щойно в редакційних чатах напишуть новину.")
        nums = [(str(page * per + k + 1), self.cb("i", r["id"])) for k, r in enumerate(chunk)]
        rows = [nums[i:i + 4] for i in range(0, len(nums), 4)]
        nav = ([("◀️", self.cb("l", kind, page - 1, mode))] if page else []) + ([("▶️", self.cb("l", kind, page + 1, mode))] if (page + 1) * per < len(rs) else [])
        if nav:
            rows.append(nav)
        rows.append([("👁 Усі, з виконаними" if mode == "open" else "👁 Лише відкриті", self.cb("l", kind, 0, "all" if mode == "open" else "open"))])
        news = self.news_plugin() if kind == "news" else None
        if news:
            try:  # 🔎 теми одразу тут: гарячі, вічні, провокації, блоги, екологія, агро, здоровʼя, енергетика… — і вся робота з чернетками
                back = news.cb()
                topics = [r for r in news.D_home(chat)[1] if not any(d == back for _, d in r)]
                rest = [[b for b in r if b[1] != news.cb("D")] for r in news.home(chat)[1]]
                rows += topics + [[("📊 Звіт: де просідаємо", news.cb("rp"))]] + [r for r in rest if r]
            except Exception:  # noqa: BLE001
                pass
        rows.append([("« Редакція", self.cb())])
        from footnotes import html_cut
        return html_cut("\n".join(lines), 4000), rows

    # ---------------------------------------------------------------- стан завдань
    def our_nets(self):
        """Мережі редакції — ті, що вибрані в «📲 Під мережі» Новинарні (там же їх і змінюють)."""
        news = self.news_plugin()
        try:
            from plugins.newsroom.crosspost import NETWORKS, ORDER
            nets = news.xp_cfg()["nets"] if news else ORDER
            return [(k, NETWORKS[k]) for k in ORDER if k in nets]
        except Exception:  # noqa: BLE001
            return []

    def nets_of(self, r):
        try:
            d = json.loads(r.get("nets") or "{}")
        except ValueError:
            d = {}
        if (r.get("where_") or "") in SOCIAL:
            for k, _v in self.our_nets():
                d.setdefault(k, "new")
            dr = self.draft_of(r) if r.get("news") else None
            if dr and dr["status"] == "published" and "tg" in d:
                d["tg"] = "done"  # опубліковано з Новинарні в Telegram-канал
        return d

    def draft_of(self, r):
        news = self.news_plugin()
        if not news or not r.get("news"):
            return None
        did = news.store.draft_for_item(int(r["news"]))
        return news.store.draft(did) if did else None

    def status_of(self, r):
        """Стан з урахуванням новини з Новинарні (чернетка → у роботі, схвалено → на перевірці, опубліковано → готово)
        і мереж (усі ✅ → готово)."""
        if r.get("done"):
            return "done"
        d = self.draft_of(r)
        st = r.get("status") or "new"
        nets = self.nets_of(r)
        if d:
            ds = DRAFT_TO.get(d["status"], "work")
            if nets and ds == "done":
                ds = "work"  # у соцмережах готово лише тоді, коли вийшло в усіх мережах (Telegram позначається сам)
            st = max(st, ds, key=list(STATUS).index)
        if nets and all(v == "done" for v in nets.values()):
            return "done"
        if nets and any(v != "new" for v in nets.values()) and st == "new":
            st = "work"
        return st

    def set_status(self, iid, st):
        with closing(self.db()) as con, con:
            con.execute("UPDATE items SET status=?, done=? WHERE id=?", (st, 1 if st == "done" else 0, int(iid)))

    def line(self, r):
        head = ""
        if r.get("day"):
            head = f"📅 {r['day'][8:]}.{r['day'][5:7]} · "
        if r.get("where_"):
            head += WHERE_TASK.get(r["where_"], r["where_"]) + ": "
        text = esc(re.sub(r"\s+", " ", r["text"])[:160])
        who = f" · 👤 <code>{esc(r['who'].upper())}</code>" if r.get("who") else " · ◽ ніхто"
        why = f" · до дня «{esc(r['reason'][:60])}»" if r.get("reason") and r.get("where_") else ""
        src = f' · <a href="{esc(r["url"])}">{"контент-план" if r["chat"] == 0 else "повідомлення"}</a>' if r.get("url") else ""
        mark = ""
        if r["kind"] == "task":
            st = self.status_of(r)
            mark = STATUS[st].split(" ")[0] + " "
            if r.get("day") and st != "done" and r["day"] < dt.date.today().isoformat():
                mark += "⏰ "
            nets = self.nets_of(r)
            if nets:
                icons = {k: v[0] for k, v in self.our_nets()}
                text += " · " + " ".join(icons.get(k, k) + NET_MARK[v] for k, v in nets.items() if k in icons)
        elif r.get("done"):
            mark = "✅ "
        return mark + head + text + why + (who if r["kind"] == "task" else (f" · ✍️ <code>{esc(r['author'].upper())}</code>" if r.get("author") else "")) + src

    def item_screen(self, chat, iid, note=""):
        with closing(self.db()) as con:
            r = con.execute("SELECT * FROM items WHERE id=?", (int(iid),)).fetchone()
        if not r:
            return self.home(chat)
        r = dict(r)
        text = f"<b>{KINDS[r['kind']]}</b>" + (f" · {TALK}" if r["kind"] in ("decision", "talk") else "") + f"\n\n{self.line(r)}" + (f"\n\n{note}" if note else "")
        if r["kind"] == "task":
            return self.task_screen(chat, r, text)
        rows = [[("👤 Відповідальний", self.cb("who", iid)), (("↩️ Не виконано" if r["done"] else "✅ Виконано"), self.cb("done", iid))],
                [("✏️ Текст", self.cb("ed", iid)), ("🔀 Тип", self.cb("kd", iid)), ("🗑 Прибрати", self.cb("hide", iid))],
                [("« До списку", self.cb("l", "talk" if r["kind"] == "decision" else r["kind"]))]]
        return text, rows

    def task_screen(self, chat, r, text):
        iid = r["id"]
        st = self.status_of(r)
        d = self.draft_of(r)
        nets = self.nets_of(r)
        lines = [text, "", f"Стан: <b>{STATUS[st]}</b>" + (f" · дедлайн {r['day'][8:]}.{r['day'][5:7]}" if r.get("day") else " · без дедлайну")]
        if d:
            lines.append(f"📰 Новина #{d['id']} у Новинарні: {esc(d['status'])} · «{esc(d['headline'][:80])}»")
        if nets:
            names = dict(self.our_nets())
            lines += ["", "<b>По мережах</b> (натискайте: ◽ → 🛠 → ✅):"] + [f"{names[k][0]} {names[k][1]}: {NET_MARK[v]}" for k, v in nets.items() if k in names]
        rows = [[((("● " if st == k else "") + v), self.cb("st", iid, k)) for k, v in STATUS.items()][:2],
                [((("● " if st == k else "") + v), self.cb("st", iid, k)) for k, v in STATUS.items()][2:]]
        if nets:
            names = dict(self.our_nets())
            btns = [(names[k][0] + NET_MARK[v], self.cb("nt", iid, k)) for k, v in nets.items() if k in names]
            rows += [btns[i:i + 4] for i in range(0, len(btns), 4)]
        news = self.news_plugin()
        if news:
            rows.append([(f"📰 Новина #{d['id']}", news.cb("d", d["id"]))] if d else [("📰 Написати новину", self.cb("wn", iid))])
        rows += [[("👤 Відповідальний", self.cb("who", iid)), ("📅 Дедлайн", self.cb("dl", iid))],
                 [("✏️ Текст", self.cb("ed", iid)), ("🔀 Тип", self.cb("kd", iid)), ("🗑 Прибрати", self.cb("hide", iid))],
                 [("« До списку", self.cb("l", "task"))]]
        return "\n".join(lines), rows

    def who_screen(self, chat, iid):
        btns = [(n, self.cb("set", iid, k)) for k, n in enumerate(self.people())][:24]
        rows = [btns[i:i + 3] for i in range(0, len(btns), 3)]
        rows += [[("✏️ Вписати інше ім'я", self.cb("whoask", iid)), ("◽ Нікого", self.cb("set", iid, "-"))], [("« Назад", self.cb("i", iid))]]
        return "👤 <b>Хто відповідальний?</b>\nСписок людей — з контент-плану й редакційних чатів (правиться в «👥 Люди»).", rows

    def set_who(self, iid, name):
        """Призначити; одну тему на сайт двоє не беруть."""
        with closing(self.db()) as con, con:
            r = con.execute("SELECT * FROM items WHERE id=?", (int(iid),)).fetchone()
            if not r:
                return "Не знайдено"
            if name and r["where_"] == "Сайт" and r["day"]:
                other = con.execute("SELECT who FROM items WHERE id<>? AND day=? AND where_='Сайт' AND text=? AND who<>'' AND hidden=0",
                                    (int(iid), r["day"], r["text"])).fetchone()
                if other and other["who"] != name:
                    return f"⚠️ Цю тему на сайт уже бере {other['who']} — двоє на одну тему для сайту не беруть"
            con.execute("UPDATE items SET who=? WHERE id=?", (name or "", int(iid)))
        return "👤 Призначено" if name else "◽ Без відповідального"

    def chats_screen(self, chat):
        with closing(self.db()) as con:
            rs = [dict(r) for r in con.execute("SELECT * FROM chats ORDER BY on_ DESC, title")]
            per = {}
            for p in con.execute("SELECT chats FROM posts WHERE on_=1"):
                for c in json.loads(p[0] or "[]"):
                    per[int(c)] = per.get(int(c), 0) + 1
        lines = ["💬 <b>Редакційні чати</b>", "", "Увімкнені — бот тихо збирає звідти новини, завдання, рішення й обговорення. "
                 "Писати в чат він не буде нічого, доки ви не задасте, що й коли, — у налаштуваннях саме цього чату (торкніться назви).", ""]
        rows = []
        for r in rs:
            n = per.get(int(r["id"]), 0)
            lines.append(f"{'✅' if r['on_'] else '▫️'} {esc(r['title'] or str(r['id']))}" + (f" · 📤 {n}" if n else ""))
            rows.append([(("✅ " if r["on_"] else "▫️ ") + (r["title"] or str(r["id"]))[:26] + " ›", self.cb("chc", r["id"]))])
        if not rs:
            lines.append("Поки жодного: додайте бота в редакційний чат — він з'явиться тут, а вам прийде питання в особисті.")
        rows.append([("➕ Із чатів, де є бот", self.cb("chadd")), ("👁 Де бот", "m:cm:tb")])
        if rs:
            rows.append([("🗑 Видалити групу", self.cb("chdel"))])
        rows.append([("« Редакція", self.cb())])
        return "\n".join(lines)[:4000], rows

    def chat_link(self, r):
        """🔗 Посилання, що відкриває саме цей чат у Telegram (з бота й із застосунку)."""
        if r.get("username"):
            return f"https://t.me/{r['username']}"
        cid = str(r["id"])
        with closing(self.db()) as con:
            last = con.execute("SELECT MAX(msg) FROM items WHERE chat=?", (int(r["id"]),)).fetchone()[0]
        return f"https://t.me/c/{cid[4:] if cid.startswith('-100') else cid.lstrip('-')}/{last or 1}"

    def chat_card(self, chat, cid):
        """⚙️ Налаштування одного редакційного чату: збирати чи ні, що й коли писати саме сюди, відкрити чат."""
        with closing(self.db()) as con:
            r = con.execute("SELECT * FROM chats WHERE id=?", (int(cid),)).fetchone()
            ps = [dict(p) for p in con.execute("SELECT * FROM posts ORDER BY on_ DESC, id DESC")]
        if not r:
            return self.chats_screen(chat)
        r = dict(r)
        mine = [p for p in ps if int(cid) in [int(c) for c in json.loads(p["chats"] or "[]")]]
        lines = [f"💬 <b>{esc(r['title'] or str(cid))}</b>", "",
                 ("✅ Бот збирає звідси новини, завдання й рішення (сам сюди нічого не пише)." if r["on_"] else
                  "▫️ Бот звідси нічого не збирає."), "", f"📤 <b>Що й коли писати саме сюди · {len([p for p in mine if p['on_']])}</b>"]
        for p in mine[:10]:
            when = {"daily": f"щодня о {p['hm']}", "once": dt.datetime.fromtimestamp(p["at"] or 0, self.tz()).strftime("%d.%m %H:%M")}.get(p["mode"], "одразу")
            lines.append(f"{'🟢' if p['on_'] else '⚪'} {esc(when)}: {esc(p['text'][:80])}")
        if not mine:
            lines.append("Нічого не заплановано — бот сюди не пише.")
        rows = [[("🔗 Відкрити чат", "url:" + self.chat_link(r))],
                [(("⏸ Не збирати звідси" if r["on_"] else "▶️ Збирати звідси"), self.cb("chct", cid))],
                [("➕ Що й коли писати сюди", self.cb("ponewc", cid))]]
        for p in mine[:10]:
            rows.append([(f"{'⏸' if p['on_'] else '▶️'} {p['text'][:18]}", self.cb("poon", p["id"], cid)), ("🗑", self.cb("podel", p["id"], cid))])
        rows.append([("« Редакційні чати", self.cb("ch"))])
        return "\n".join(lines)[:4000], rows

    def chats_del_screen(self, chat):
        with closing(self.db()) as con:
            rs = [dict(r) for r in con.execute("SELECT * FROM chats ORDER BY on_ DESC, title")]
        lines = ["🗑 <b>Видалити редакційну групу</b>", "",
                 "Оберіть групу. Бот вийде з неї, перестане збирати новини, завдання й обговорення і зникне зі списку. "
                 "Саму групу в Telegram це не чіпає."]
        rows = [[("🗑 " + (r["title"] or str(r["id"]))[:34], self.cb("chdelq", r["id"]))] for r in rs]
        rows.append([("« Чати", self.cb("ch"))])
        return "\n".join(lines)[:4000], rows

    def bot_chats_free(self):
        """Чати, де бот уже є (за даними спільнот), які ще не в списку редакційних."""
        get = self.host.extra.get("bot_chats", lambda: [])
        with closing(self.db()) as con:
            known = {r["id"] for r in con.execute("SELECT id FROM chats")}
        return [c for c in get() if c.get("id") not in known]

    def bot_chats_screen(self, chat):
        free = self.bot_chats_free()
        lines = ["➕ <b>Додати редакційний чат</b>", "", "Ось чати, де бот уже є учасником. Оберіть ті, з яких збирати новини, завдання й обговорення. "
                 "У сам чат бот нічого не пише."]
        rows = [[(f"{c.get('title') or c.get('id')}"[:40], self.cb("chaddo", c["id"]))] for c in free]
        if not free:
            lines.append("\nНових чатів немає: або всі вже в списку, або бот ще не доданий у жоден чат.")
        rows.append([("« Чати", self.cb("ch"))])
        return "\n".join(lines)[:4000], rows

    def people_screen(self, chat):
        ppl = self.people()
        lines = ["👥 <b>Люди редакції</b>", "", "Імена беруться з контент-плану й чатів. Торкніться імені, щоб прив'язати його до людини в Telegram "
                 "(або натисніть «Це я»), — тоді бот знатиме, чиї це завдання.", ""]
        for n in ppl:
            acc = self.accounts(n)
            tg = (" → " + ", ".join(("@" + esc(a["username"])) if a.get("username") else "акаунт" for a in acc)) if acc else ""
            from names import label
            lines.append(f"• <code>{esc(label(n))}</code>{tg}")
        btns = [(n, self.cb("pc", k)) for k, n in enumerate(ppl)][:30]
        arch, rem = self.people_off("archived"), self.people_off("removed")
        extra = ([(f"🗄 Архів · {len(arch)}", self.cb("parc"))] if arch else []) + ([(f"🗑 Видалені · {len(rem)}", self.cb("prem"))] if rem else [])
        rows = [btns[i:i + 3] for i in range(0, len(btns), 3)] + [[("➕ Додати людину", self.cb("ppadd"))]] + ([extra] if extra else []) + [[("« Редакція", self.cb())]]
        return "\n".join(lines)[:4000], rows

    def people_off_screen(self, chat, src):
        names = self.people_off(src)
        if src == "archived":
            head = ("🗄 <b>Архів людей</b>\n\nТі, хто вже не працює в редакції. Їх немає у списках, виборі відповідального й контент-плані "
                    "в боті; відкриті завдання звільнено, а виконані лишаються в історії з іменем. «↩️» — повернути.")
        else:
            head = ("🗑 <b>Видалені</b>\n\nІмена, додані помилково (або з помилкою в контент-плані). Бот більше їх не показує, "
                    "навіть якщо ім'я знову з'явиться в плані. «↩️» — повернути.")
        from names import all_names
        lines = [head, "«↩️» — повернути · «🗑» — видалити · «🔗» — поєднати з іншою людиною (одна людина, кілька імен).", ""]
        lines += [f"• <code>{esc(n.upper())}</code>" + (f" (ще: {esc(', '.join(x for x in all_names(n) if x != n.upper()))})"
                                                          if len(all_names(n)) > 1 else "") for n in names]
        rows = []
        for k, n in enumerate(names[:30]):
            r = [(f"↩️ {n}", self.cb("pback", src[:1], k)), ("🔗", self.cb("pmg", n[:24]))]
            if src == "archived":
                r.append(("🗑", self.cb("poffdel", n[:24])))
            rows.append(r)
        return "\n".join(lines)[:4000], rows + [[("« Люди", self.cb("pp"))]]

    def merge_screen(self, chat, name):
        """🔗 З ким поєднати: усі люди — у роботі й в архіві."""
        from names import all_names, canon
        pool = sorted(set(self.people()) | set(self.people_off("archived")), key=lambda x: x.upper())
        pool = [p for p in pool if canon(p) != canon(name)]
        lines = [f"🔗 <b>Поєднати <code>{esc(name.upper())}</code> з…</b>",
                 "Оберіть людину — після цього бот вважатиме обидва імена однією людиною в плані, завданнях, редакції й календарі.",
                 "Імена зараз: " + esc(", ".join(all_names(name)))]
        btns = [(p, self.cb("pmgo", name[:20], p[:20])) for p in pool[:40]]
        rows = [btns[i:i + 3] for i in range(0, len(btns), 3)]
        if len(all_names(name)) > 1:
            rows.append([(f"✂️ Відокремити {x}", self.cb("psplit", x[:24])) for x in all_names(name) if x != canon(name)][:2])
        return "\n".join(lines)[:4000], rows + [[("« Люди", self.cb("pp"))]]

    def merge_people(self, src, dst):
        """Поєднати src у dst: імена, завдання, акаунти. Архівний статус dst зберігається."""
        import names as N
        t = N.merge(dst, src)
        with closing(self.db()) as con, con:
            for r in con.execute("SELECT id, who FROM items WHERE who!=''").fetchall():
                if N.canon(r[1]) == t and r[1] != dst:
                    con.execute("UPDATE items SET who=? WHERE id=?", (dst, r[0]))
            for r in con.execute("SELECT id, name FROM accounts").fetchall():
                if N.canon(r[1]) == t and r[1] != dst:
                    con.execute("UPDATE accounts SET name=? WHERE id=?", (dst, r[0]))
        return t  # рядок людини src не видаляємо: його можна знову відокремити (✂️), а показ — одним іменем

    def person_screen(self, chat, k):
        ppl = self.people()
        if not (k is not None and str(k).isdigit() and int(k) < len(ppl)):
            return self.people_screen(chat)
        n = ppl[int(k)]
        acc = self.accounts(n)
        name_of = self.host.extra.get("user_name", lambda c: "")
        from names import label
        lines = [f"👤 <b><code>{esc(n.upper())}</code></b>", "Імена: " + esc(label(n)), "", f"Акаунти Telegram · {len(acc)}:" if acc else "Акаунти Telegram: не прив'язано"]
        for a in acc:
            has = self.host.extra.get("has_access", lambda u: False)
            lines.append("• " + (f"@{esc(a['username'])}" if a.get("username") else "") + (f" {esc(name_of(a['uid']))} · ID {a['uid']}" if a.get("uid") else "")
                         + (" · ✅ має доступ до бота" if a.get("uid") and has(a["uid"]) else "")
                         + ("" if a.get("uid") else " (ID стане відомий, щойно людина напише в редакційному чаті)"))
        lines += ["", "Прив'язувати може будь-хто; в однієї людини може бути кілька акаунтів."]
        rows = [[("🙋 Це я", self.cb("pme", k)), ("➕ @нікнейм або ID", self.cb("pnick", k))]]
        has = self.host.extra.get("has_access")
        if self.host.is_admin(chat) and has:
            for a in acc:
                if not (a.get("uid") and has(a["uid"])):
                    who = ("@" + a["username"]) if a.get("username") else str(a.get("uid"))
                    rows.append([(f"🔓 Дати доступ до бота й застосунку: {who}", self.cb("pgrant", k, a["id"]))])
        rows += [[(f"🔓 Відв'язати {('@' + a['username']) if a.get('username') else 'акаунт ' + str(i + 1)}", self.cb("punl", k, a["id"]))]
                 for i, a in enumerate(acc)][:8]
        n_open = self.open_tasks_of(n)
        if n_open:
            lines.append(f"\n📌 Відкритих завдань: {n_open}")
        rows += [[("📋 Виконує", self.cb("pdo", k))],
                 [("✏️ Імена (кілька одразу)", self.cb("pnames", k)), ("🔗 Поєднати", self.cb("pmg", n[:24]))],
                 [("🗄 Архівувати (вже не працює)", self.cb("parch", k))], [("🗑 Видалити (додано помилково)", self.cb("pdelq", k))],
                 [("« Люди", self.cb("pp"))]]
        return "\n".join(lines), rows

    def does_of(self, name):
        """📋 Що виконує людина: дні контент-плану, де вона автор, і завдання, призначені на неї. → (заплановане, відкриті, виконані)."""
        from names import canon
        c = canon(name)
        t0 = dt.date.today()
        lo = t0.replace(day=1).isoformat()
        plan, seen = [], set()
        news = self.host.extra.get("plugin", lambda pid: None)("news")
        data = (news.store.get("cplan_data") or {}) if news else {}
        for day in sorted(data):
            if day < lo:
                continue
            for i in data[day]:
                if i.get("author") and canon(i["author"]) == c:
                    seen.add((day, i["title"]))
                    plan.append({"day": day, "text": i["title"], "where_": i.get("where") or "", "chat": 0, "reason": ""})
        opened, done = [], []
        with closing(self.db()) as con:
            for r in con.execute("SELECT * FROM items WHERE kind='task' AND hidden=0 AND who!='' ORDER BY day, at"):
                if canon(r["who"]) != c:
                    continue
                r = dict(r)
                if r["done"]:
                    done.append(r)
                    continue
                if r.get("chat") == 0:  # завдання з плану: «інше» лише якщо людину призначили в боті саме на нього й день ще не минув
                    if (r.get("day"), r["text"]) in seen or not r.get("day") or r["day"] < t0.isoformat():
                        continue
                    plan_who = {canon(i.get("author") or "") for i in data.get(r["day"], []) if i.get("title") in (r["text"], r.get("reason"))}
                    if c in plan_who or not plan_who and r.get("author") == "контент-план" and not r.get("where_"):
                        continue  # ім'я стоїть у самому плані (тема дня) — це не окреме призначення
                opened.append(r)
        return plan, opened, done[-5:]

    def does_screen(self, chat, k):
        ppl = self.people()
        if not (k is not None and str(k).isdigit() and int(k) < len(ppl)):
            return self.people_screen(chat)
        n = ppl[int(k)]
        plan, opened, done = self.does_of(n)
        lines = [f"📋 <b>Виконує: <code>{esc(n.upper())}</code></b>"]
        if plan:
            lines += ["", f"🗓 <b>За контент-планом · {len(plan)}</b>"]
            for r in plan[:25]:
                lines.append(f"• {r['day'][8:]}.{r['day'][5:7]} — " + esc(self.task_line({**r, "day": ""})))
            if len(plan) > 25:
                lines.append(f"…і ще {len(plan) - 25}")
        if opened:
            lines += ["", f"📌 <b>Інші завдання · {len(opened)}</b>"]
            lines += ["• " + esc(self.task_line(r)) for r in opened[:20]]
            if len(opened) > 20:
                lines.append(f"…і ще {len(opened) - 20}")
        if done:
            lines += ["", "✅ <b>Нещодавно виконано</b>"] + ["• " + esc(self.task_line(r)) for r in done]
        if not (plan or opened or done):
            lines += ["", "Поки ні на що не призначено: ні в контент-плані (з початку місяця), ні в завданнях редакції."]
        return "\n".join(lines)[:4000], [[("« " + n[:20], self.cb("pc", k)), ("« Люди", self.cb("pp"))]]

    def add_account(self, name, uid=None, username=""):
        with closing(self.db()) as con, con:
            if username and uid is None:  # нік без ID до людини, в якої вже є акаунт без ніка — доповнюємо, а не дублюємо
                r = con.execute("SELECT id FROM accounts WHERE name=? AND (username='' OR username IS NULL) ORDER BY id LIMIT 1", (name,)).fetchone()
                if r:
                    con.execute("UPDATE accounts SET username=? WHERE id=?", (username, r[0]))
                    return True
            if uid is not None and username:
                r = con.execute("SELECT id FROM accounts WHERE name=? AND uid=? AND (username='' OR username IS NULL)", (name, uid)).fetchone()
                if r:
                    con.execute("UPDATE accounts SET username=? WHERE id=?", (username, r[0]))
                    return True
            if uid is not None and con.execute("SELECT 1 FROM accounts WHERE name=? AND uid=?", (name, uid)).fetchone():
                return False
            if username and con.execute("SELECT 1 FROM accounts WHERE name=? AND lower(username)=lower(?)", (name, username)).fetchone():
                return False
            con.execute("INSERT INTO accounts(name,uid,username,at) VALUES(?,?,?,?)", (name, uid, username or "", time.time()))
        return True

    # ---------------------------------------------------------------- 📤 що й коли писати в редакційні чати (лише за вказівкою)
    def tz(self):
        return self.host.tz or dt.timezone(dt.timedelta(hours=2))

    def chats_on(self):
        with closing(self.db()) as con:
            return [dict(r) for r in con.execute("SELECT * FROM chats WHERE on_=1 ORDER BY title")]

    def posts_screen(self, chat):
        with closing(self.db()) as con:
            ps = [dict(r) for r in con.execute("SELECT * FROM posts ORDER BY on_ DESC, id DESC")]
        names = {c["id"]: c["title"] for c in self.chats_on()}
        lines = ["📤 <b>Що й коли писати в редакційні чати</b>", "",
                 "Бот пише в редакційні чати лише те й тоді, що ви тут задали, — і нічого більше (ні уточнень, ні звітів, ні помилок).", ""]
        rows = []
        for p in ps[:20]:
            ch = ", ".join(names.get(c, "чат") for c in json.loads(p["chats"] or "[]"))
            when = {"daily": f"щодня о {p['hm']}", "once": dt.datetime.fromtimestamp(p["at"] or 0, self.tz()).strftime("%d.%m %H:%M")}.get(p["mode"], "одразу")
            lines.append(f"{'🟢' if p['on_'] else '⚪'} {esc(when)} → {esc(ch)}: {esc(p['text'][:80])}")
            rows.append([(f"{'⏸' if p['on_'] else '▶️'} {p['text'][:20]}", self.cb("poon", p["id"])), ("🗑", self.cb("podel", p["id"]))])
        if not ps:
            lines.append("Поки нічого не заплановано.")
        rows += [[("➕ Нове повідомлення", self.cb("ponew"))], [("« Редакційні чати", self.cb("ch"))]]
        return "\n".join(lines)[:4000], rows

    def draft_screen(self, chat):
        d = self._pd.get(chat) or {}
        sel = set(d.get("chats", []))
        chats = self.chats_on()
        rows = [[(("✅ " if c["id"] in sel else "▫️ ") + (c["title"] or str(c["id"]))[:30], self.cb("pochat", c["id"]))] for c in chats]
        rows += [[("⚡ Надіслати зараз", self.cb("powhen", "now")), ("🕐 Один раз…", self.cb("powhen", "once"))],
                 [("🔁 Щодня о…", self.cb("powhen", "daily"))], [("✖️ Скасувати", self.cb("po"))]]
        text = (f"📤 <b>Нове повідомлення</b>\n\n<blockquote>{esc(d.get('text', ''))[:1500]}</blockquote>\n"
                "Оберіть чати (✅) і коли надіслати." + ("" if chats else "\n\n⚠️ Немає увімкнених редакційних чатів — увімкніть у «💬 Редакційні чати»."))
        return text, rows

    def confirm_screen(self, chat):
        d = self._pd.get(chat) or {}
        names = {c["id"]: c["title"] for c in self.chats_on()}
        when = {"now": "одразу", "daily": f"щодня о {d.get('hm')}",
                "once": dt.datetime.fromtimestamp(d.get("at") or 0, self.tz()).strftime("%d.%m %H:%M")}.get(d.get("mode"), "?")
        return (f"📤 <b>Перевірте</b>\n\nКуди: {esc(', '.join(names.get(c, 'чат') for c in d.get('chats', [])))}\nКоли: {when}\n\n"
                f"<blockquote>{esc(d.get('text', ''))[:1500]}</blockquote>"), [[("✅ Підтвердити", self.cb("pook")), ("✖️ Скасувати", self.cb("po"))]]

    async def send_post(self, p):
        bot = self.host.bot()
        for c in json.loads(p["chats"] or "[]"):
            try:
                await bot.send_message(int(c), p["text"][:4096])
            except Exception:  # noqa: BLE001 — у чат про помилку НЕ пишемо; лише адмінам у приватні
                await self.host.notify_admins(f"⚠️ Редакція: не вдалося надіслати заплановане повідомлення в чат {c}.")

    async def posts_loop(self):
        while True:
            await __import__('sleepgate').wait()  # 😴 у режимі сну — лише після пробудження
            await asyncio.sleep(30)
            try:
                now = dt.datetime.now(self.tz())
                try:
                    await self.remind_due(now)
                except Exception:  # noqa: BLE001
                    pass
                with closing(self.db()) as con:
                    ps = [dict(r) for r in con.execute("SELECT * FROM posts WHERE on_=1")]
                for p in ps:
                    due = False
                    if p["mode"] == "once" and p["at"] and p["at"] <= now.timestamp() and not p["last"]:
                        due = True
                    elif p["mode"] == "daily" and p["hm"] == now.strftime("%H:%M") and now.timestamp() - (p["last"] or 0) > 3600:
                        due = True
                    if due:
                        await self.send_post(p)
                        with closing(self.db()) as con, con:
                            con.execute("UPDATE posts SET last=?, on_=CASE WHEN mode='once' THEN 0 ELSE on_ END WHERE id=?", (now.timestamp(), p["id"]))
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                pass

    async def start(self):
        self._pd = {}
        self._loop = asyncio.get_running_loop().create_task(self.posts_loop())
        self._rep = asyncio.get_running_loop().create_task(self.report_watch())
        self._greet = asyncio.get_running_loop().create_task(self.greet_loop())

    # ---------------------------------------------------------------- 📊 звіт (лише читаємо; правки — людьми)
    def report_file(self):
        return self.dir / "report.json"

    def report_data(self):
        try:
            return json.loads(self.report_file().read_text())
        except Exception:  # noqa: BLE001
            return {}

    @staticmethod
    def parse_pptx(data: bytes):
        """Презентація → [[рядки слайда 1], [рядки слайда 2], …] (текст з усіх написів)."""
        import io
        import zipfile
        from html import unescape
        z = zipfile.ZipFile(io.BytesIO(data))
        names = sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=lambda n: int(re.findall(r"\d+", n)[0]))
        slides = []
        for n in names:
            xml = z.read(n).decode("utf-8", "ignore")
            paras = []
            for para in re.findall(r"<a:p>(.*?)</a:p>", xml, re.S):
                t = "".join(unescape(x) for x in re.findall(r"<a:t>(.*?)</a:t>", para, re.S)).strip()
                if t:
                    paras.append(t)
            slides.append(paras)
        return slides

    async def report_fetch(self):
        """Завантажити звіт (файл у Google Диску або Google Презентацію), розібрати й порівняти з попередньою версією."""
        import httpx
        fid = re.search(r"/d/([\w-]{20,})", self.REPORT_URL).group(1)
        urls = [f"https://docs.google.com/presentation/d/{fid}/export/pptx", f"https://drive.google.com/uc?export=download&id={fid}"]
        status = []
        async with httpx.AsyncClient(timeout=40, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 OrionAI"}) as cl:
            for u in urls:
                try:
                    r = await cl.get(u)
                    if r.status_code == 200 and r.content.startswith(b"PK"):
                        slides = self.parse_pptx(r.content)
                        old = self.report_data()
                        changed = [i + 1 for i in range(max(len(slides), len(old.get("slides", []))))
                                   if (slides[i] if i < len(slides) else None) != (old.get("slides", [])[i] if i < len(old.get("slides", [])) else None)]
                        (self.dir / "report.pptx").write_bytes(r.content)  # 💾 власна копія останньої версії
                        self.report_file().write_text(json.dumps({"slides": slides, "t": time.time(), "status": [f"{u.split('/')[2]}: ✅"]}, ensure_ascii=False))
                        return changed if old else []
                    status.append(f"{u.split('/')[2]}: HTTP {r.status_code}")
                except Exception as exc:  # noqa: BLE001
                    status.append(f"{u.split('/')[2]}: {type(exc).__name__}")
        d = self.report_data()
        d["status"] = status
        self.report_file().write_text(json.dumps(d, ensure_ascii=False))
        return []

    async def report_watch(self):
        await asyncio.sleep(120)
        while True:
            await __import__('sleepgate').wait()  # 😴 у режимі сну — лише після пробудження
            try:
                ch = await self.report_fetch()
                auto = await self.rep_autofill()
                if auto:
                    await self.host.notify_admins(auto, [[("📊 Звіт", self.cb("rep"))]])
                if ch:
                    await self.host.notify_admins("📊 <b>Звіт по SMM оновився</b> — нові цифри й аналітика всередині.",
                                                  [[("📊 Звіт", self.cb("rep"))]])
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                pass
            await asyncio.sleep(1800)

    def report_hist(self, save=None):
        """🗂 Історія звітів по місяцях: {"2026-11": {"title", "nets", "t"}} — для кварталів і років."""
        f = self.dir / "report_hist.json"
        if save is not None:
            f.write_text(json.dumps(save, ensure_ascii=False))
            return save
        try:
            return json.loads(f.read_text())
        except Exception:  # noqa: BLE001
            return {}

    def report_current(self):
        """Поточний звіт → розібрана таблиця; кладемо в історію за його місяцем. -> (ключ місяця, звіт)."""
        from plugins.editorial import smmreport as S
        d = self.report_data()
        lines = [x for sl in (d.get("slides") or []) for x in sl]
        if not lines:
            return None, None
        rep = S.parse(lines)
        when = dt.datetime.fromtimestamp(d.get("t") or time.time(), self.tz())
        key = S.period_key(rep.get("period"), when)
        h = self.report_hist()
        changed = False
        if rep["nets"] and (h.get(key) or {}).get("nets") != rep["nets"]:
            old = h.get(key) or {}
            vers = list(old.get("versions") or [])
            if old.get("nets"):  # 🗄 попередні цифри місяця не губляться, навіть якщо в презентації їх стерли й записали нові
                vers.append({"t": old.get("t"), "nets": old["nets"]})
            h[key] = dict(old, title=rep["title"], nets=rep["nets"], t=d.get("t"), versions=vers)  # 🔝 топ-дописи місяця зберігаються; кожна редакція звіту лишається назавжди (без обмеження кількості)
            changed = True
        if rep.get("older"):  # застаріла верхня частина звіту — це минулий місяць: доповнюємо його історію
            y, m = map(int, key.split("-"))
            pk = f"{y - (m == 1)}-{(m - 2) % 12 + 1:02d}"
            ph = h.setdefault(pk, {"title": rep["title"], "nets": [], "t": d.get("t")})
            have = {n["name"] for n in ph["nets"]}
            add = [n for n in rep["older"] if n["name"] not in have]
            if add:
                ph["nets"] += add
                changed = True
        if changed:
            self.report_hist(h)
        return key, rep

    def report_screen(self, chat, mode=None, key=None):
        """📊 Суцільний звіт з аналітикою: місяць (типово — поточний), квартал або рік."""
        from footnotes import html_cut
        from plugins.editorial import smmreport as S
        cur_key, cur = self.report_current()
        h = self.report_hist()
        d = self.report_data()
        rows = []
        if not cur and not h:
            text = ("📊 <b>Звіт</b>\n\nЩе не завантажено." + ("\n" + "\n".join(esc(x) for x in d.get("status", [])) if d.get("status") else ""))
        elif mode == "q" and key:
            ks = sorted(k for k in h if S.quarter(k) == key)
            rep = S.aggregate([h[k] for k in ks])
            y, q = key.split("-Q")
            text = S.render_pretty(rep, f"{q} квартал {y}" + (f" · дані за {len(ks)} з 3 міс." if len(ks) < 3 else ""))
        elif mode == "y" and key:
            ks = sorted(k for k in h if k.startswith(key + "-"))
            rep = S.aggregate([h[k] for k in ks])
            text = S.render_pretty(rep, f"{key} рік" + (f" · дані за {len(ks)} міс." if len(ks) < 12 else ""))
        else:
            key = key if mode == "m" and key in h else cur_key
            rep = h.get(key) or cur
            t = (h.get(key) or {}).get("t") or d.get("t")
            ctxf = self.host.extra.get("smm_context")
            try:
                sctx = ctxf(key) if ctxf else {}
            except Exception:  # noqa: BLE001
                sctx = {}
            y_, m_ = map(int, key.split("-"))
            pk = f"{y_ - (m_ == 1)}-{(m_ - 2) % 12 + 1:02d}"
            prev = h.get(pk) if (h.get(pk) or {}).get("nets") else None
            text = S.render_pretty(rep, S.key_label(key), sctx, prev=prev, prev_label=S.key_label(pk).lower())  # «поруч» і поради — згорнуті внизу
            if S.visible_len(text) > 3780:  # лише коли справді не влазить у повідомлення Telegram — UTM, канал і поради кнопкою
                text = S.render_pretty(rep, S.key_label(key), sctx, extras=False, prev=prev, prev_label=S.key_label(pk).lower())
                rows.append([("🔎 UTM, канал і 💡 поради", self.cb("rep", "x", key))])
            text = text + (f"\n\n<i>Оновлено {dt.datetime.fromtimestamp(t, self.tz()).strftime('%d.%m %H:%M')} · "
                                                     "бот лише читає звіт і щопівгодини перевіряє зміни.</i>" if t else "")
        months = sorted(h, reverse=True)
        if months:
            rows.append([(("● " if (mode in (None, "m") and k == (key or cur_key)) else "") + S.key_label(k)[:3] + " " + k[2:4], self.cb("rep", "m", k))
                         for k in months[:4]])
            qs = sorted({S.quarter(k) for k in months}, reverse=True)[:2]
            ys = sorted({k[:4] for k in months}, reverse=True)[:2]
            rows.append([(f"📅 {q.split('-Q')[1]} кв. {q[2:4]}", self.cb("rep", "q", q)) for q in qs] + [(f"🗓 {y}", self.cb("rep", "y", y)) for y in ys])
        rows.append([("🧠 Висновки ШІ", self.cb("rep", "ai", f"{mode or 'm'}~{key or cur_key or ''}")), ("🔄 Оновити звіт", self.cb("repr"))])
        if chat in list(self.host.admins()) and (cur or h):
            rows.append([("📥 Найпопулярніші дописи (таблиця)", self.cb("rep", "top", key or cur_key or ""))])
        if chat in list(self.host.admins()) and cur:
            auto = self.rep_auto()
            rows.append([("✏️ Правити звіт", self.cb("rep", "e")), (("🤖 Самозаповнення: увімк" if auto else "🤖 Самозаповнення: вимк"), self.cb("rep", "auto"))])
        rows.append([("👁 Переглянути оригінал", "url:" + self.report_view_url()), ("📄 У Google", "url:" + self.REPORT_URL)])
        rows.append([("« Редакція", self.cb())])
        return html_cut(text, 4000), [r for r in rows if r]

    def report_fid(self):
        return re.search(r"/d/([\w-]{20,})", self.REPORT_URL).group(1)

    def report_view_url(self):
        """👁 Перегляд у браузері без скачування (попередній перегляд Google Диску)."""
        return f"https://drive.google.com/file/d/{self.report_fid()}/view"

    def rep_auto(self, val=None):
        f = self.dir / "report_auto.json"
        if val is not None:
            f.write_text(json.dumps({"on": bool(val)}))
            return bool(val)
        try:
            return bool(json.loads(f.read_text()).get("on"))
        except Exception:  # noqa: BLE001
            return False

    def rep_rows(self):
        """[(мережа, рядок, номер мережі, номер рядка)] поточного звіту."""
        _k, cur = self.report_current()
        return [(n, r, i, j) for i, n in enumerate((cur or {}).get("nets", [])) for j, r in enumerate(n["rows"])]

    def rep_edit_screen(self, chat, sel=None):
        """✏️ Правка звіту вручну: мережа й показник → поле → нове число → підтвердження → запис у файл презентації."""
        from plugins.editorial import smmreport as S
        rr = self.rep_rows()
        if sel is None:
            text = ("✏️ <b>Правка звіту</b>\n\nОберіть показник. Бот змінить лише цю клітинку у файлі презентації "
                    "(і перерахує «ріст/падіння»), після вашого підтвердження. ШІ нічого не пише.")
            btns = [(f"{S.icon(n['name'])} {n['name'].title()} · {r['type'] or r['goal']}"[:40], self.cb("rep", "er", f"{i}.{j}")) for n, r, i, j in rr]
            return text, [[b] for b in btns[:30]] + [[("« Звіт", self.cb("rep"))]]
        i, j = map(int, sel.split("."))
        hit = next(((n, r) for n, r, a, b in rr if a == i and b == j), None)
        if not hit:
            return self.report_screen(chat)
        n, r = hit
        text = (f"✏️ <b>{esc(n['name'].title())} · {esc(r['type'] or r['goal'])}</b>\n\n"
                + "\n".join(f"• {S.FIELDS[f]}: <b>{S.fmt(r.get(f))}</b>" for f in S.FIELDS if f in (r.get("idx") or {}))
                + "\n\nЩо змінити?")
        btns = [(S.FIELDS[f].capitalize(), self.cb("rep", "ef", f"{i}.{j}.{f}")) for f in S.FIELDS if f in (r.get("idx") or {})]
        return text, [btns[:2], btns[2:]] + [[("« Показники", self.cb("rep", "e"))]]

    async def rep_write(self, changes):
        from plugins.editorial import gdrive as D
        data = await D.download(self.report_fid())
        await D.upload(self.report_fid(), D.set_paragraphs(data, changes))
        await self.report_fetch()

    async def rep_autofill(self):
        """🤖 Лише якщо власник увімкнув самозаповнення: підписники телеграм-каналу GreenPost — з самого Telegram."""
        if not self.rep_auto():
            return None
        from plugins.editorial import smmreport as S
        row = next((r for n, r, _i, _j in self.rep_rows() if n["name"] == "TELEGRAM" and S.kind(r) == "subs"), None)
        if not row:
            return None
        try:
            cnt = await self.host.bot().get_chat_member_count("@greenpostua")
        except Exception:  # noqa: BLE001
            return None
        if not cnt or cnt == row["end"]:
            return None
        ch = S.changes_for(row, "end", cnt)
        if not ch:
            return None
        await self.rep_write(ch)
        return f"🤖 У звіт записано підписників телеграм-каналу: {S.fmt(row['end'])} → {S.fmt(cnt)}."

    def top_save(self, chat, rows, key):
        """🔝 Таблиця найпопулярніших дописів (з Gemini) → історія звіту за місяцями."""
        from plugins.editorial import smmreport as S
        getattr(self, "_wait_top", {}).pop(chat, None)
        default = key or self.report_current()[0] or S.report_month(dt.date.today()).strftime("%Y-%m")
        got = S.parse_top(rows, default)
        if not got:
            self.ask(chat, "reptop", key)
            return ("⚠️ Не розпізнав таблицю: потрібен рядок заголовків із колонками «Соцмережа» й «Допис» або «Посилання». "
                    "Надішліть ще раз (текстом або файлом .xlsx/.csv)."), None
        h = self.report_hist()
        n = 0
        for k, nets in got.items():
            e = h.setdefault(k, {"title": "Звіт по SMM", "nets": [], "t": time.time()})
            e.setdefault("top", {}).update(nets)
            n += sum(len(v) for v in nets.values())
        self.report_hist(h)
        k0 = sorted(got)[-1]
        return f"🔝 Додано дописів: {n} · {', '.join(S.key_label(k) for k in sorted(got))}", self.report_screen(chat, "m", k0)

    async def on_file(self, update, ctx):
        """📥 Таблиця найпопулярніших дописів файлом (.xlsx, .csv, .tsv, .txt) — лише коли бот на неї чекає."""
        m = update.effective_message
        chat = update.effective_chat.id
        wait = getattr(self, "_wait_top", {})
        doc = getattr(m, "document", None)
        if chat not in wait or not doc or not re.search(r"\.(xlsx|csv|tsv|txt)$", (doc.file_name or "").lower()):
            return False
        from plugins.editorial import smmreport as S
        data = bytes(await (await doc.get_file()).download_as_bytearray())
        rows = S.rows_from_xlsx(data) if doc.file_name.lower().endswith(".xlsx") else S._rows_from_text(data.decode("utf-8-sig", "ignore"))
        toast, screen = self.top_save(chat, rows, wait.get(chat))
        (getattr(self.host, "cancel_input", None) or (lambda c: None))(chat)
        text, rows_ = screen if screen else (toast, [])
        await m.reply_text((toast + "\n\n" + text) if screen else toast, parse_mode="HTML", disable_web_page_preview=True,
                           reply_markup=self.host.extra["kb"](rows_) if rows_ else None)
        return True

    async def report_ai(self, chat, mk):
        """🧠 Короткі висновки й поради ШІ (безкоштовні моделі) до звіту."""
        mode, _, key = mk.partition("~")
        text, _rows = self.report_screen(chat, mode, key)
        plain = re.sub(r"<[^>]+>", "", text)
        ask = getattr(self.host, "ask_ai", None)
        out = ""
        if ask:
            try:
                out, _m = await asyncio.wait_for(ask(
                    "Ось звіт по соцмережах екологічного медіа GreenPost разом із переходами за UTM-мітками й статистикою телеграм-каналу. "
                    "Дай 4–6 коротких висновків українською: що росте, що просідає, можлива причина й конкретна порада для кожної мережі "
                    "(час, формати, теми). Без вигаданих цифр — лише з того, що є.\n\n" + plain[:3500],
                    system="Ти — аналітик SMM.", label="📊 Звіт"), 90)
            except Exception:  # noqa: BLE001
                out = ""
        body = esc((out or "").strip()) or "ШІ зараз недоступний — спробуйте пізніше. Висновки без ШІ — у блоці «📈 Аналітика»."
        return (text + "\n\n🧠 <b>Висновки ШІ</b>\n<blockquote expandable>" + body[:1800] + "</blockquote>")[:4096], _rows

    # ---------------------------------------------------------------- маршрути
    async def route(self, update, ctx, chat, args):
        a = args[0] if args else ""
        x = args[1] if len(args) > 1 else None
        y = args[2] if len(args) > 2 else None
        if a == "fw":  # 📨 Переслане редакцією: fw / fw:<тема|-> / fw:<тема>:<групування>[:en]
            topic = "" if x in (None, "-") else x
            if len(args) > 3 and args[3] == "en":
                n = await self.fw_enrich()
                return (f"🔗 Дочитано посилань: {n}" if n else "Голих посилань без заголовка немає"), self.fw_screen(chat, topic, y or "imp")
            return None, self.fw_screen(chat, topic, y or "imp")
        if a == "l":
            return None, self.list_screen(chat, x or "task", y or 0, args[3] if len(args) > 3 else None)
        if a == "gr" and x == "m" and y:  # усі дії привітань — під «gr», щоб їх закривав/обмежував один пункт доступу
            c = self.gcfg()
            c["main_chat"] = int(y)
            self.gsave(c)
            return "🎉 Головний чат обрано", self.greet_screen(chat)
        if a == "gr" and x == "on":
            c = self.gcfg()
            c["on"] = not c["on"]
            self.gsave(c)
            return None, self.greet_screen(chat)
        if a == "gr" and not x:
            return None, self.greet_screen(chat)
        if a == "gr" and x == "q" and y:
            _c, q = self.q_get(y)
            return None, ((self.q_text(q), self.q_rows(q)) if q else self.greet_screen(chat))
        if a == "gr" and x in ("ok", "no", "now", "lt", "tm", "ed") and y:
            return await self.greet_action(chat, x, y, args[3] if len(args) > 3 else None)
        if a == "gr" and x == "p":
            msgs = await self.greet_today(dry=True)
            return None, (("👁 <b>Сьогодні буде:</b>\n\n" + "\n\n".join(msgs)) if msgs else "👁 Сьогодні привітань немає.", [[("« Привітання", self.cb("gr"))]])
        if a == "me":
            return None, self.me_screen(chat)
        if a == "mef" and x in UDEF and isinstance(UDEF[x], bool):
            self.set_up(chat, **{x: not self.up(chat)[x]})
            return "Збережено", self.me_screen(chat)
        if a == "men" and x in NEW_MODES:
            self.set_up(chat, notify_new=x)
            return "📥 " + NEW_MODES[x], self.me_screen(chat)
        if a == "met":
            self.ask(chat, "remind", None)
            return None, ("⏰ О котрій нагадувати про ваші редакційні завдання? Напишіть час, напр. <code>09:30</code>, "
                          "або <code>0</code>, щоб вимкнути.", [[("✖️ Скасувати", self.cb("me"))]])
        if a == "i":
            return None, self.item_screen(chat, x)
        if a == "who":
            return None, self.who_screen(chat, x)
        if a == "set":
            name = "" if y == "-" else (self.people()[int(y)] if y and y.isdigit() and int(y) < len(self.people()) else "")
            msg = self.set_who(x, name)
            if name and not msg.startswith("⚠️"):
                await self.notify_assigned(x, name, by=chat)
            return msg, self.item_screen(chat, x)
        if a == "whoask":
            self.ask(chat, "who", int(x))
            return None, ("✏️ Напишіть ім'я відповідального.", [[("« Назад", self.cb("i", x))]])
        if a == "st":
            self.set_status(x, y)
            if y == "review":  # 👀 на перевірку — повідомляємо адмінів редакції
                with closing(self.db()) as con:
                    r = con.execute("SELECT * FROM items WHERE id=?", (int(x),)).fetchone()
                if r:
                    await self.host.notify_admins(f"👀 <b>На перевірці</b>: {esc(self.task_line(dict(r)))}" + (f" · 👤 {esc(r['who'])}" if r["who"] else ""),
                                                  [[("Відкрити", self.cb("i", x))]])
            return STATUS.get(y, ""), self.item_screen(chat, x)
        if a == "nt":
            with closing(self.db()) as con, con:
                r = con.execute("SELECT * FROM items WHERE id=?", (int(x),)).fetchone()
                if r:
                    nets = self.nets_of(dict(r))
                    nets[y] = NET_STEP.get(nets.get(y, "new"), "work")
                    con.execute("UPDATE items SET nets=? WHERE id=?", (json.dumps(nets), int(x)))
                    if all(v == "done" for v in nets.values()):
                        con.execute("UPDATE items SET status='done', done=1 WHERE id=?", (int(x),))
                    elif r["done"]:
                        con.execute("UPDATE items SET done=0, status='work' WHERE id=?", (int(x),))
            return None, self.item_screen(chat, x)
        if a == "dl":
            self.ask(chat, "dl", int(x))
            return None, ("📅 <b>Дедлайн</b>: напишіть дату — <code>30.11</code>, <code>завтра</code>, <code>+3</code> (днів). «-» — без дедлайну.",
                          [[("« Назад", self.cb("i", x))]])
        if a == "wn":
            news = self.news_plugin()
            with closing(self.db()) as con:
                r = con.execute("SELECT * FROM items WHERE id=?", (int(x),)).fetchone()
            if not news or not r:
                return "Новинарня недоступна", self.item_screen(chat, x)
            topic = r["text"] + (f"\n\nКонтекст: {r['reason']}" if r["reason"] and r["reason"] != r["text"] else "")
            iid, state, _orig = news.store.add_item("editorial", topic, source_name="завдання редакції", requested_by=chat)
            news._enqueue(iid)
            with closing(self.db()) as con, con:
                con.execute("UPDATE items SET news=?, status=CASE WHEN status IN ('', 'new') THEN 'work' ELSE status END WHERE id=?", (iid, int(x)))
            return "📰 Пишу новину", self.item_screen(chat, x, "📰 Новинарня пише новину на цю тему — чернетка прийде окремим повідомленням.")
        if a == "done":
            with closing(self.db()) as con, con:
                con.execute("UPDATE items SET done=1-done, status=CASE WHEN done=0 THEN 'done' ELSE 'work' END WHERE id=?", (int(x),))
            return None, self.item_screen(chat, x)
        if a == "hide":
            with closing(self.db()) as con, con:
                r = con.execute("SELECT kind FROM items WHERE id=?", (int(x),)).fetchone()
                con.execute("UPDATE items SET hidden=1 WHERE id=?", (int(x),))
            return "Прибрано", self.list_screen(chat, r["kind"] if r else "task")
        if a == "ed":
            self.ask(chat, "ed", int(x))
            return None, ("✏️ Надішліть новий текст пункту.", [[("« Назад", self.cb("i", x))]])
        if a == "kd":
            order = list(KINDS)
            with closing(self.db()) as con, con:
                r = con.execute("SELECT kind FROM items WHERE id=?", (int(x),)).fetchone()
                if r:
                    con.execute("UPDATE items SET kind=? WHERE id=?", (order[(order.index(r["kind"]) + 1) % len(order)], int(x)))
            return None, self.item_screen(chat, x)
        if a == "ch":
            return None, self.chats_screen(chat)
        if a == "chadd":
            return None, self.bot_chats_screen(chat)
        if a == "chdel":
            return None, self.chats_del_screen(chat)
        if a == "chdelq" and x:  # видалення зі списку — з підтвердженням
            with closing(self.db()) as con:
                r = con.execute("SELECT title FROM chats WHERE id=?", (int(x),)).fetchone()
            if not r:
                return "Такого чату вже немає в списку", self.chats_del_screen(chat)
            return None, (f"🗑 <b>Видалити «{esc(r['title'] or str(x))}»?</b>\n\n"
                          "Бот вийде з цієї групи й перестане її збирати. Уже зібране лишиться в базі.",
                          [[("🗑 Так, видалити", self.cb("chdelo", x))], [("« Назад", self.cb("chdel"))]])
        if a == "chdelo" and x:
            with closing(self.db()) as con, con:
                con.execute("DELETE FROM chats WHERE id=?", (int(x),))
            try:  # бот виходить із групи — тоді вона більше не з'явиться в «Із чатів, де є бот»
                asyncio.get_running_loop().create_task(self.host.bot().leave_chat(int(x)))
            except Exception:  # noqa: BLE001
                pass
            return "🗑 Групу видалено: бот вийшов і більше її не збирає", self.chats_screen(chat)
        if a == "chaddo":
            c = next((c for c in self.host.extra.get("bot_chats", lambda: [])() if str(c.get("id")) == str(x)), None)
            if not c:
                return "Чат не знайдено — можливо, бот із нього вийшов", self.bot_chats_screen(chat)
            with closing(self.db()) as con, con:
                con.execute("INSERT OR IGNORE INTO chats(id,title,username,on_,seen) VALUES(?,?,?,1,?)", (int(c["id"]), c.get("title") or "", "", time.time()))
                con.execute("UPDATE chats SET on_=1, title=? WHERE id=?", (c.get("title") or "", int(c["id"])))
            return "✅ Додано: збираю з цього чату", self.chats_screen(chat)
        if a == "chc":  # ⚙️ налаштування одного чату
            return None, self.chat_card(chat, x)
        if a == "chct":
            with closing(self.db()) as con, con:
                con.execute("UPDATE chats SET on_=1-on_ WHERE id=?", (int(x),))
            return "Збережено", self.chat_card(chat, x)
        if a == "ponewc":  # 📤 нове повідомлення одразу для цього чату
            if not self.host.is_admin(chat):
                return "Планувати повідомлення в редакційні чати можуть адміністратори", None
            self._pd = getattr(self, "_pd", {})
            self._pd[chat] = {"chats": [int(x)], "back": int(x)}
            self.ask(chat, "potext")
            return None, ("📤 Напишіть текст повідомлення для цього чату. Далі оберете, коли надіслати.", [[("✖️ Скасувати", self.cb("chc", x))]])
        if a in ("chon", "choff"):
            with closing(self.db()) as con, con:
                con.execute("INSERT OR IGNORE INTO chats(id,title,username,on_,seen) VALUES(?,?,?,0,?)", (int(x), "", "", time.time()))
                con.execute("UPDATE chats SET on_=? WHERE id=?", (1 if a == "chon" else 0, int(x)))
            return ("✅ Збираю з цього чату (у нього нічого не пишу)" if a == "chon" else "Більше не збираю"), self.chats_screen(chat)
        if a == "pp":
            return None, self.people_screen(chat)
        if a == "ppadd":
            self.ask(chat, "pp")
            return None, ("➕ Напишіть людину — усі її імена через кому: <code>Катя, Катерина</code>.\n"
                          "Кілька людей — кожна з нового рядка:\n<code>Лара, Лариса\nЛюда, Людмила</code>", [[("« Люди", self.cb("pp"))]])
        if a in ("ppdel", "pdel", "parch", "pdelq"):
            ppl = self.people()
            if not (x and x.isdigit() and int(x) < len(ppl)):
                return None, self.people_screen(chat)
            name = ppl[int(x)]
            if a == "pdelq":  # видалення — з підтвердженням
                n_open = self.open_tasks_of(name)
                return None, (f"🗑 <b>Видалити «{esc(name)}»?</b>\n\nДля імен, доданих помилково. Прив'язки до Telegram приберуться, "
                              "ім'я зникне із завдань і з контент-плану в боті (сама таблиця не змінюється)."
                              + (f"\n\n⚠️ На цю людину записано відкритих завдань: {n_open}. Якщо людина справжня, але вже не працює, — краще «🗄 Архівувати»." if n_open else ""),
                              [[("🗑 Так, видалити", self.cb("pdel", x))], [("🗄 Архівувати замість цього", self.cb("parch", x))], [("« Назад", self.cb("pc", x))]])
            self.set_person(name, "archived" if a == "parch" else "removed")
            return ("🗄 В архіві" if a == "parch" else "🗑 Видалено"), self.people_screen(chat)
        if a in ("parc", "prem"):
            return None, self.people_off_screen(chat, "archived" if a == "parc" else "removed")
        if a == "pmg" and x:
            return None, self.merge_screen(chat, x)
        if a == "pmgo" and x and y:
            self.merge_people(x, y)
            return f"🔗 {x} + {y} — одна людина", self.people_screen(chat)
        if a == "psplit" and x:
            import names as N
            N.split(x)
            return f"✂️ {x} — знову окремо", self.people_screen(chat)
        if a == "poffdel" and x:
            self.set_person(x, "removed")
            return "🗑 Видалено з архіву", self.people_off_screen(chat, "archived")
        if a == "pback":
            src = "archived" if x == "a" else "removed"
            names = self.people_off(src)
            if y and y.isdigit() and int(y) < len(names):
                with closing(self.db()) as con, con:
                    con.execute("UPDATE people SET src='manual' WHERE name=?", (names[int(y)],))
            return "↩️ Повернуто", (self.people_off_screen(chat, src) if len(names) > 1 else self.people_screen(chat))
        if a == "pc":
            return None, self.person_screen(chat, x)
        if a == "pgrant":
            grant = self.host.extra.get("grant_access")
            with closing(self.db()) as con:
                r = con.execute("SELECT * FROM accounts WHERE id=?", (int(y or 0),)).fetchone()
            if not grant or not r or not self.host.is_admin(chat):
                return "Недоступно", self.person_screen(chat, x)
            res = await grant(str(r["uid"]) if r["uid"] else "@" + r["username"])
            return "🔓 " + res[:150], self.person_screen(chat, x)
        if a == "pdo":
            return None, self.does_screen(chat, x)
        if a == "pnames":
            ppl = self.people()
            if not (x and x.isdigit() and int(x) < len(ppl)):
                return None, self.people_screen(chat)
            from names import label
            self.ask(chat, "pnames", int(x))
            return None, (f"✏️ Усі імена цієї людини через кому, напр.: <code>Саша, Олександр, Василіск, SMM</code>\n\nЗараз: {esc(label(ppl[int(x)]))}\n"
                          "Перше ім'я лишається головним. Ім'я, яке було в іншої людини, перейде сюди.", [[("« Назад", self.cb("pc", x))]])
        if a in ("pme", "pnick", "punl"):
            ppl = self.people()
            if not (x and x.isdigit() and int(x) < len(ppl)):
                return None, self.people_screen(chat)
            n = ppl[int(x)]
            if a == "pme":
                return ("🔗 Прив'язано до вас" if self.add_account(n, uid=int(chat)) else "Уже прив'язано"), self.person_screen(chat, x)
            if a == "punl":
                with closing(self.db()) as con, con:
                    con.execute("DELETE FROM accounts WHERE id=? AND name=?", (int(y or 0), n))
                return "Відв'язано", self.person_screen(chat, x)
            self.ask(chat, "nick", int(x))
            return None, (f"✏️ Акаунт Telegram для «{esc(n)}»: надішліть <b>@нікнейм</b>, посилання t.me/… або <b>числовий ID</b> "
                          "(якщо нікнейма немає; ID показують боти на кшталт @userinfobot).", [[("« Назад", self.cb("pc", x))]])
        if a == "po":
            self._pd = getattr(self, "_pd", {})
            self._pd.pop(chat, None)
            return None, self.posts_screen(chat)
        if a == "ponew":
            if not self.host.is_admin(chat):
                return "Планувати повідомлення в редакційні чати можуть адміністратори", None
            self.ask(chat, "potext")
            return None, ("📤 Напишіть текст повідомлення для редакційних чатів.", [[("✖️ Скасувати", self.cb("po"))]])
        if a == "pochat":
            d = getattr(self, "_pd", {}).setdefault(chat, {"chats": []})
            cid = int(x)
            d["chats"] = [c for c in d["chats"] if c != cid] if cid in d["chats"] else d["chats"] + [cid]
            return None, self.draft_screen(chat)
        if a == "powhen":
            d = getattr(self, "_pd", {}).get(chat)
            if not d or not d.get("chats"):
                return "Спершу оберіть хоча б один чат", self.draft_screen(chat) if d else self.posts_screen(chat)
            d["mode"] = x
            if x == "now":
                return None, self.confirm_screen(chat)
            self.ask(chat, "powhen", x)
            return None, (("🕐 Коли надіслати? Напр. «21.11 18:00»." if x == "once" else "🔁 О котрій щодня? Напр. «09:00»."),
                          [[("✖️ Скасувати", self.cb("po"))]])
        if a == "pook":
            d = getattr(self, "_pd", {}).pop(chat, None)
            if not d:
                return None, self.posts_screen(chat)
            with closing(self.db()) as con, con:
                pid = con.execute("INSERT INTO posts(chats,text,mode,at,hm,on_,by,created) VALUES(?,?,?,?,?,1,?,?)",
                                  (json.dumps(d["chats"]), d["text"], d["mode"], d.get("at"), d.get("hm"), chat, time.time())).lastrowid
            back = (lambda: self.chat_card(chat, d["back"])) if d.get("back") else (lambda: self.posts_screen(chat))
            if d["mode"] == "now":
                with closing(self.db()) as con:
                    p = dict(con.execute("SELECT * FROM posts WHERE id=?", (pid,)).fetchone())
                await self.send_post(p)
                with closing(self.db()) as con, con:
                    con.execute("UPDATE posts SET last=?, on_=0 WHERE id=?", (time.time(), pid))
                return "📤 Надіслано", back()
            return "✅ Заплановано", back()
        if a in ("poon", "podel"):
            with closing(self.db()) as con, con:
                if a == "poon":
                    con.execute("UPDATE posts SET on_=1-on_ WHERE id=?", (int(x),))
                else:
                    con.execute("DELETE FROM posts WHERE id=?", (int(x),))
            return None, (self.chat_card(chat, y) if y else self.posts_screen(chat))
        if a == "rep" and x in ("e", "er", "ef", "ok", "auto"):
            if chat not in list(self.host.admins()):
                return "🔒 Правити звіт можуть лише власник і співвласники", self.report_screen(chat)
            from plugins.editorial import smmreport as S
            if x == "e":
                return None, self.rep_edit_screen(chat)
            if x == "er" and y:
                return None, self.rep_edit_screen(chat, y)
            if x == "ef" and y:
                self.ask(chat, "repv", y)
                i, j, f = y.split(".")
                return None, (f"✏️ Нове значення «{S.FIELDS.get(f, f)}» — лише число, напр. <code>261289</code>.", [[("« Назад", self.cb("rep", "er", f"{i}.{j}"))]])
            if x == "auto":
                on = self.rep_auto(not self.rep_auto())
                msg = None
                if on:
                    msg = await self.rep_autofill()
                return (msg or ("🤖 Самозаповнення увімкнено: підписники телеграм-каналу — автоматично" if on else "🤖 Самозаповнення вимкнено")), self.report_screen(chat)
            if x == "ok":
                pend = getattr(self, "_repp", {}).pop(chat, None)
                if not pend:
                    return "Немає змін для запису", self.report_screen(chat)
                try:
                    await self.rep_write(pend)
                except Exception as exc:  # noqa: BLE001
                    from plugins.newsroom import gsheets as G
                    return None, (f"⚠️ Не вдалося записати у файл: {esc(str(exc)[:200])}\n\nПоділіться файлом звіту з адресою "
                                  f"<code>{esc(G.email() or 'сервісного акаунта')}</code> як «Редактор».", [[("« Звіт", self.cb("rep"))]])
                return "✅ Записано в презентацію", self.report_screen(chat)
        if a == "rep" and x == "top":
            if chat not in list(self.host.admins()):
                return "🔒 Лише власник і співвласники", self.report_screen(chat)
            self._wait_top = getattr(self, "_wait_top", {})
            self._wait_top[chat] = y or ""
            self.ask(chat, "reptop", y or "")
            return None, (TOP_HELP, [[("« Звіт", self.cb("rep", "m", y) if y else self.cb("rep"))]])
        if a == "rep" and x == "x" and y:
            from plugins.editorial import smmreport as S
            h = self.report_hist()
            ctxf = self.host.extra.get("smm_context")
            try:
                sctx = ctxf(y) if ctxf else {}
            except Exception:  # noqa: BLE001
                sctx = {}
            rep = h.get(y) or (self.report_current()[1] or {"nets": []})
            from footnotes import html_cut
            return None, (html_cut(S.extras_text(rep, S.key_label(y), sctx), 4000), [[("« Звіт", self.cb("rep", "m", y))]])
        if a == "rep" and x == "ai":
            return None, await self.report_ai(chat, y or "")
        if a == "rep":
            return None, self.report_screen(chat, x, y)
        if a == "repr":
            ch = await self.report_fetch()
            return ("🔄 Звіт змінився" if ch else "Оновлено"), self.report_screen(chat)
        return None, self.home(chat)

    async def on_text(self, update, ctx, chat, key, data, text):
        t = text.strip()
        if key == "reptop":
            from plugins.editorial import smmreport as S
            return self.top_save(chat, S._rows_from_text(t), data)
        if key == "repv":
            from plugins.editorial import smmreport as S
            i, j, f = str(data).split(".")
            v = S.num(t)
            hit = next((r for n, r, a, b in self.rep_rows() if a == int(i) and b == int(j)), None)
            if v is None or not hit:
                self.ask(chat, "repv", data)
                return "Потрібне число", None
            ch = S.changes_for(hit, f, v)
            self._repp = getattr(self, "_repp", {})
            self._repp[chat] = ch
            show = "\n".join(f"• {esc(x)}" for x in ch.values())
            return None, (f"✏️ <b>Підтвердіть запис у презентацію</b>\n{S.FIELDS[f]}: {S.fmt(hit.get(f))} → <b>{S.fmt(v)}</b>\n\nБуде записано:\n{show}",
                          [[("✅ Записати", self.cb("rep", "ok")), ("✖️ Скасувати", self.cb("rep", "er", f"{i}.{j}"))]])
        if key in ("gred", "grtm"):
            return self.greet_text_input(chat, key, data, t)
        if key == "remind":
            m = re.search(r"(\d{1,2})[:.](\d{2})", t)
            if t in ("0", "-", "ні", "вимкнути"):
                self.set_up(chat, remind="")
                return "⏰ Нагадування вимкнено", self.me_screen(chat)
            if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
                self.ask(chat, "remind", None)
                return "Потрібен час, напр. 09:30", None
            self.set_up(chat, remind=f"{int(m.group(1)):02d}:{m.group(2)}")
            return "⏰ Збережено", self.me_screen(chat)
        if key == "who":
            msg = self.set_who(data, t[:60])
            if not msg.startswith("⚠️"):
                await self.notify_assigned(data, t[:60], by=chat)
            return msg, self.item_screen(chat, data)
        if key == "dl":
            day = parse_day(t, dt.date.today())
            if day is False:
                return "Не зрозумів дату", self.item_screen(chat, data)
            with closing(self.db()) as con, con:
                con.execute("UPDATE items SET day=? WHERE id=?", (day or "", int(data)))
            return "📅 Збережено", self.item_screen(chat, data)
        if key == "ed":
            with closing(self.db()) as con, con:
                con.execute("UPDATE items SET text=? WHERE id=?", (t[:2000], int(data)))
            return "Збережено", self.item_screen(chat, data)
        if key == "potext":
            self._pd = getattr(self, "_pd", {})
            prev = self._pd.get(chat) or {}
            self._pd[chat] = {"text": t[:4000], "chats": prev.get("chats", []) if prev.get("back") else [], "back": prev.get("back")}
            return None, self.draft_screen(chat)
        if key == "powhen":
            d = getattr(self, "_pd", {}).get(chat)
            if not d:
                return None, self.posts_screen(chat)
            if data == "daily":
                m = re.search(r"(\d{1,2})[:.](\d{2})", t)
                if not m or int(m.group(1)) > 23:
                    self.ask(chat, "powhen", data)
                    return "Потрібен час, напр. 09:00", None
                d["hm"] = f"{int(m.group(1)):02d}:{m.group(2)}"
            else:
                m = re.search(r"(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\s+(\d{1,2})[:.](\d{2})", t)
                if not m:
                    self.ask(chat, "powhen", data)
                    return "Потрібні дата й час, напр. 21.11 18:00", None
                now = dt.datetime.now(self.tz())
                y = int(m.group(3)) if m.group(3) else now.year
                y = y + 2000 if y < 100 else y
                try:
                    at = dt.datetime(y, int(m.group(2)), int(m.group(1)), int(m.group(4)), int(m.group(5)), tzinfo=self.tz())
                except ValueError:
                    self.ask(chat, "powhen", data)
                    return "Такої дати немає", None
                d["at"] = at.timestamp()
            return None, self.confirm_screen(chat)
        if key == "nick":
            ppl = self.people()
            if data is None or int(data) >= len(ppl):
                return None, self.people_screen(chat)
            tt = t.strip()
            mid = re.fullmatch(r"\d{5,15}", tt)
            m = re.search(r"(?:t\.me/|@)?([A-Za-z][\w]{3,31})$", tt)
            if mid:
                ok = self.add_account(ppl[int(data)], uid=int(tt))
            elif m:
                ok = self.add_account(ppl[int(data)], username=m.group(1))
            else:
                return "Потрібен @нікнейм або числовий ID", self.person_screen(chat, data)
            return ("🔗 Прив'язано" if ok else "Уже прив'язано"), self.person_screen(chat, data)
        if key == "pp":
            import names as N
            added = []
            for line in [x for x in re.split(r"[\n;]+", t) if x.strip()][:20]:
                parts = [p.strip()[:60] for p in re.split(r"[,/]| або | чи ", line) if p.strip()]
                if not parts or N.excluded(parts[0]):
                    continue
                main = N.canon(parts[0])
                with closing(self.db()) as con, con:
                    con.execute("INSERT INTO people(name,src,added) VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET src='manual'", (main, "manual", time.time()))
                if len(parts) > 1:
                    N.set_names(main, list(N.all_names(main)) + parts)
                added.append(N.label(main))
            return ("Додано: " + "; ".join(added))[:190] if added else "Нічого не додано", self.people_screen(chat)
        if key == "pnames":
            import names as N
            ppl = self.people()
            if data is None or int(data) >= len(ppl):
                return None, self.people_screen(chat)
            parts = [p.strip()[:60] for p in re.split(r"[,;\n/]", t) if p.strip()]
            if not parts:
                return "Потрібні імена через кому", self.person_screen(chat, data)
            c = N.set_names(ppl[int(data)], parts, keep=[a.get("username") or "" for a in self.accounts(ppl[int(data)])])
            return "✏️ Імена: " + N.label(c)[:150], self.people_screen(chat)
        return None, self.home(chat)
