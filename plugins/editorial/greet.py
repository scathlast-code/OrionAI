"""🎉 Привітання в головному редакційному чаті: дні народження й свята.

Правила власника (30.11.2026):
- Вітаємо лише в ГОЛОВНОМУ чаті (його обирає власник) і лише тих, хто є в цьому чаті, не в архіві й не видалений.
- День народження — окреме коротке тепле привітання, тегаємо лише іменинника; від редакції GreenPost і від Олександра (розробника бота).
- День народження Олександра — не вітаємо його, а нагадуємо іншим, без тегів.
- Свята — усіх присутніх тегаємо; кілька свят в один день — одне спільне привітання. 8 березня — лише жінок.
- Текст — різний під кожну людину, з урахуванням її стилю спілкування в чатах (за зібраними повідомленнями).
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import random
import re
import time

from plugins import esc

HOLIDAYS = {  # MM-DD → назва (о 09:00, якщо не вказано інакше в HOL_TIMES)
    "12-06": "День Святого Миколая", "12-24": "Святвечір", "12-25": "Різдво Христове", "12-31": "Щедрий вечір",
    "01-01": "День Святого Василя Великого", "01-01@": "Новий рік", "01-07": "Водохреще", "03-08": "8 Березня",
    "06-06": "День журналіста",
}
# свої години (власник, 30.11.2026): Святвечір і Щедрий вечір — о 17:00, Новий рік — о 00:00 (+ нагадування про ДН Олександра)
HOL_TIMES = {"12-24": "17:00", "12-31": "17:00", "01-01@": "00:00"}
HOL_HINTS = {"01-01": "Згадай засівання й посівання (засіванки та посіванки) — щедрих зерен, добра й урожаю.",
             "12-24": "Вечір, кутя, перша зірка, родинне тепло.", "12-31": "Щедрівки, щедрий вечір, добрий вечір.",
             "01-01@": "Опівнічне привітання з Новим роком."}
AUTHOR_SLOT = "00:00"  # нагадування про ДН Олександра — разом із новорічним опівнічним
WOMEN_ONLY = {"03-08"}
SEED_BDAYS = {"НАДЯ": "02-10", "РАДИМ": "03-15", "ЛІЛЯ": "08-08", "АТАНАЙЯ": "05-08", "ЛАРИСА": "11-27", "АЛЬОНА": "04-12",
              "КАТЕРИНА": "06-18", "ВАЛЕНТИН": "06-06", "ОЛЕКСАНДР": "01-01"}
# 🔤 Офіційні форми імен для привітань (власник, 30.11.2026) — лише так, жодних інших форм (регістр і шрифт — не важливі)
OFFICIAL = {"АТАНАЙЯ": "АТАНАЙЯ", "ВАЛЕНТИН": "ВАЛЕНТИН", "КАТЕРИНА": "КАТЕРИНА", "ЛАРИСА": "ЛАРИСА", "ЛЮДА": "ЛЮДМИЛА"}
AUTHOR_OFFICIAL = "ОЛЕКСАНДР"
SIGN = "Редакція GreenPost і Олександр — розробник цього бота 💚"
AUTHOR_NOTE = "🎂 Сьогодні день народження святкує Олександр."  # без тегів, без привітання, без «нагадуємо»
PREPARE_AT = "10:00"  # о котрій за день готувати привітання на затвердження
NAME_STEMS = ("АТАНА", "ВАЛЕН", "ВАЛЬО", "КАТ", "ЛАР", "ЛЮД", "ОЛЕКС", "САШ", "АЛЕКС", "ВАСИЛІСК", "НАД", "ЛІЛ", "АЛЬОН", "РАДИМ", "АНТІН")
AUTHOR = "ОЛЕКСАНДР"  # розробник бота: не вітаємо, лише нагадуємо іншим (без тегів)
SEED_GENDER = {"НАДЯ": "ж", "ЛІЛЯ": "ж", "АТАНАЙЯ": "ж", "ЛАРИСА": "ж", "АЛЬОНА": "ж", "КАТЕРИНА": "ж", "ЛЮДА": "ж",
               "ОЛЕКСАНДР": "ч", "ВАЛЕНТИН": "ч", "РАДИМ": "ч", "АНТІН": "ч"}


def official(cn):
    """Ім'я для привітання — лише офіційна форма; у тексті з великої літери («Людмила»)."""
    return (OFFICIAL.get(cn) or (AUTHOR_OFFICIAL if cn == "ОЛЕКСАНДР" else cn)).title()


def has_name_forms(text):
    """Чи є в тексті імена чи їхні форми (Катю, Люда, Сашко…) — у тексті привітання їх бути не повинно."""
    for w in re.findall(r"[А-ЯІЇЄҐA-Z][а-яіїєґʼ'a-z]+", text or ""):
        if w.upper().startswith(NAME_STEMS) and w.upper() not in ("КАТЕГОРІЯ", "ЛАРЕЦЬ"):
            return True
    return False


def easter(year):
    """Великдень за юліанським обчисленням (як у ПЦУ/УГКЦ), переведений у григоріанський календар."""
    a, b, c = year % 4, year % 7, year % 19
    d = (19 * c + 15) % 30
    e = (2 * a + 4 * b - d + 34) % 7
    month = (d + e + 114) // 31
    day = ((d + e + 114) % 31) + 1
    return dt.date(year, month, day) + dt.timedelta(days=13)


def holidays_on(day, slot=None, default="09:00"):
    """-> [(ключ, назва, година, підказка)]; slot — лише свята цієї години."""
    out = []
    k = day.strftime("%m-%d")
    for key in (k, k + "@"):
        if key in HOLIDAYS:
            out.append((key, HOLIDAYS[key], HOL_TIMES.get(key, default), HOL_HINTS.get(key, "")))
    if day == easter(day.year):
        out.append(("easter", "Великдень", default, ""))
    return [h for h in out if slot is None or h[2] == slot]


def slots_on(day, bday_keys=(), author_bday=False, default="09:00"):
    """Години, о яких цього дня є що надіслати."""
    t = {h[2] for h in holidays_on(day, default=default)}
    if bday_keys:
        t.add(default)
    if author_bday:
        t.add(AUTHOR_SLOT if day.strftime("%m-%d") == "01-01" else default)
    return sorted(t)


class GreetUI:
    """Мікс до плагіна «Редакція»."""

    def gcfg(self):
        f = self.dir / "greet.json"
        try:
            c = json.loads(f.read_text("utf-8"))
        except (OSError, ValueError):
            c = {}
        c.setdefault("on", True)
        c.setdefault("hm", "09:00")
        c.setdefault("main_chat", 0)
        c.setdefault("bdays", dict(SEED_BDAYS))
        c.setdefault("gender", dict(SEED_GENDER))
        c.setdefault("sent", {})
        return c

    def gsave(self, c):
        c["sent"] = dict(list(c.get("sent", {}).items())[-60:])
        (self.dir / "greet.json").write_text(json.dumps(c, ensure_ascii=False), "utf-8")

    def gone_people(self):
        import names as N
        return {N.canon(n) for n in self.people_off("archived") + self.people_off("removed")} | set(N.EXCLUDE)

    async def present(self, chat_id, name):
        """Акаунти людини, які є в головному чаті: [(uid, username)]."""
        bot = self.host.bot()
        out = []
        for a in self.accounts(name):
            if not a.get("uid"):
                continue
            try:
                m = await bot.get_chat_member(int(chat_id), int(a["uid"]))
                if m.status in ("member", "administrator", "creator", "restricted"):
                    out.append((int(a["uid"]), a.get("username") or ""))
            except Exception:  # noqa: BLE001
                pass
        return out

    @staticmethod
    def tag(uid, name):
        return f'<a href="tg://user?id={int(uid)}">{esc(name)}</a>'

    def style_samples(self, name, n=15):
        """Як людина пише в редакційних чатах (останні повідомлення) — для привітання в її стилі."""
        from names import all_names
        keys = {x.upper() for x in all_names(name)}
        rows = []
        with self.db() as con:
            from names import excluded
            for r in con.execute("SELECT author, text FROM items WHERE author!='' ORDER BY id DESC LIMIT 3000"):
                if excluded(r[0]) or "СИСАДМ" in (r[0] or "").upper():  # тезка — інша людина
                    continue
                first = (r[0] or "").split()[0].upper() if r[0] else ""
                if first in keys or (r[0] or "").upper() in keys:
                    rows.append(r[1][:200])
                if len(rows) >= n:
                    break
        return rows

    async def ai_greet(self, kind, who, extra=""):
        """Коротке тепле привітання (2–4 речення) — ШІ, з урахуванням стилю людини; без ШІ — шаблон.
        Жодних імен у тексті: ім'я (лише офіційна форма) і підпис бот додає сам."""
        samples = self.style_samples(who) if kind == "bday" else []
        prompt = (f"Напиши коротке (2–4 речення) тепле привітання українською для редакційного чату екологічного медіа GreenPost. "
                  f"{'З днем народження колеги.' if kind == 'bday' else 'Свято: ' + who + '.'} {extra} "
                  "1–3 доречні емодзі. Без пафосу й штампів. НЕ пиши жодних імен, звертань на ім'я, прізвищ, зменшувальних форм і підпису — "
                  "ім'я й підпис бот додасть сам. "
                  + ("Людина в чатах пише так (підлаштуй тон, але не цитуй):\n" + "\n".join("- " + x for x in samples) if samples else "")
                  + "\nВідповідь — лише текст привітання.")
        ask = getattr(self.host, "ask_ai", None)
        try:
            if ask:
                text, _m = await asyncio.wait_for(ask(prompt, system="Ти — теплий і дотепний редактор GreenPost.", label="🎉 Привітання"), 60)
                if text and text.strip() and not has_name_forms(text):
                    return text.strip()[:900]
        except Exception:  # noqa: BLE001
            pass
        if kind == "bday":
            return random.choice([
                "з днем народження! 🎂 Нехай натхнення не закінчується, а кожна тема пишеться легко.",
                "вітаємо з днем народження! 🌿 Багато сил, тепла й приємних новин — і менше дедлайнів.",
            ])
        return f"вітаємо зі святом! 💚 Тепла, спокою й світла."

    def day_slots(self, day):
        c = self.gcfg()
        k = day.strftime("%m-%d")
        gone = self.gone_people()
        from names import canon
        bd = [n for n, md in c["bdays"].items() if md == k and canon(n) not in gone and canon(n) in OFFICIAL]
        return slots_on(day, bd, c["bdays"].get(AUTHOR) == k and AUTHOR not in gone, c["hm"])

    async def build(self, day, slot, need_presence=True):
        """Привітання на день і годину -> [{"kind", "head" (теги/HTML), "body" (текст), "who"}]. Імена — лише офіційні форми."""
        from names import canon
        c = self.gcfg()
        chat = c.get("main_chat")
        k = day.strftime("%m-%d")
        main = slot == c["hm"]
        author_here = slot == (AUTHOR_SLOT if k == "01-01" else c["hm"])
        gone = self.gone_people()
        out = []
        for name, md in c["bdays"].items():  # 🎂 кожному окремо, тег — лише іменинника
            cn = canon(name)
            if md != k or cn in gone or not main or cn not in OFFICIAL:
                continue
            pres = await self.present(chat, cn) if chat else []
            if not pres and need_presence:
                continue
            nm = official(cn)
            head = "🎂 " + (self.tag(pres[0][0], nm) if pres else f"<b>{esc(nm)}</b>") + ","
            out.append({"kind": "bday", "who": cn, "head": head, "body": await self.ai_greet("bday", cn)})
        hol = holidays_on(day, slot, c["hm"])
        if hol:  # 🎄 одне спільне, теги — усіх, кого вітаємо (з офіційного списку, присутніх у чаті)
            women = all(h[0] in WOMEN_ONLY for h in hol)
            tags = []
            for cn in OFFICIAL:
                if cn in gone or (women and c["gender"].get(cn) != "ж"):
                    continue
                pres = await self.present(chat, cn) if chat else []
                if pres:
                    tags.append(self.tag(pres[0][0], official(cn)))
            names_ = " і ".join(h[1] for h in hol)
            hints = " ".join(h[3] for h in hol if h[3])
            body = await self.ai_greet("hol", names_, "Звертайся до всіх у чаті. " + hints + (" Лише до жінок." if women else ""))
            if author_here and AUTHOR not in gone and c["bdays"].get(AUTHOR) == k:
                body += "\n\n" + AUTHOR_NOTE
            out.append({"kind": "hol", "who": names_, "head": f"🎉 <b>{esc(names_)}</b>\n" + " ".join(dict.fromkeys(tags)), "body": body})
        elif author_here and c["bdays"].get(AUTHOR) == k and AUTHOR not in gone:
            out.append({"kind": "note", "who": AUTHOR, "head": "", "body": AUTHOR_NOTE, "nosign": True})
        return out

    @staticmethod
    def compose(g):
        sign = "" if g.get("nosign") else "\n\n" + SIGN
        head = g.get("head") or ""
        sep = " " if g["kind"] == "bday" else ("\n" if head else "")
        return (head.rstrip() + sep + esc(g["body"]) + esc(sign))[:4096]

    async def greet_today(self, day=None, dry=True, slot=None):
        """👁 Перегляд: що буде в цей день (усі години)."""
        day = day or dt.datetime.now(self.tz()).date()
        out = []
        for t in ([slot] if slot else self.day_slots(day)):
            out += [f"🕘 <b>{t}</b>\n" + self.compose(g) for g in await self.build(day, t, need_presence=False)]
        return out

    # ----- черга на затвердження (власник / співвласник)
    def gq(self, c=None):
        c = c or self.gcfg()
        c.setdefault("queue", [])
        return c

    async def greet_prepare(self, day):
        """За день: сформувати привітання й надіслати власнику та співвласникам на затвердження."""
        c = self.gq()
        tz = self.tz()
        for t in self.day_slots(day):
            if any(q["day"] == day.isoformat() and q["slot"] == t for q in c["queue"]):
                continue
            for g in await self.build(day, t):
                hh, mm = map(int, t.split(":"))
                at = dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz).timestamp()
                qid = f"{day:%m%d}{t[:2]}{len(c['queue']) % 100:02d}"
                c["queue"].append(dict(g, id=qid, day=day.isoformat(), slot=t, at=at, st="wait"))
                self.gsave(c)
                await self.host.notify_admins(self.q_text(c["queue"][-1]), self.q_rows(c["queue"][-1]))
        c["queue"] = [q for q in c["queue"] if q["at"] > time.time() - 7 * 86400][-60:]
        self.gsave(c)

    ST = {"wait": "⏳ чекає затвердження", "ok": "✅ затверджено", "no": "❌ відхилено", "sent": "📨 надіслано"}

    def q_text(self, q):
        when = dt.datetime.fromtimestamp(q["at"], self.tz()).strftime("%d.%m о %H:%M")
        return (f"🎉 <b>Привітання на затвердження</b> · {self.ST.get(q['st'], q['st'])}\nКоли: <b>{when}</b> · у головному чаті\n\n"
                + self.compose(q))[:4000]

    def q_rows(self, q):
        i = q["id"]
        if q["st"] in ("sent", "no"):
            return [[("🎉 Привітання", self.cb("gr"))]]
        return [[("✅ Затвердити", self.cb("gr", "ok", i)), ("🚀 Надіслати зараз", self.cb("gr", "now", i))],
                [("✏️ Редагувати", self.cb("gr", "ed", i)), ("⏰ Відкласти", self.cb("gr", "lt", i)), ("❌ Відхилити", self.cb("gr", "no", i))]]

    def q_get(self, qid):
        c = self.gq()
        return c, next((q for q in c["queue"] if q["id"] == qid), None)

    async def q_send(self, q):
        c = self.gcfg()
        try:
            await self.host.bot().send_message(int(c["main_chat"]), self.compose(q), parse_mode="HTML")
            return True
        except Exception:  # noqa: BLE001
            await self.host.notify_admins("⚠️ 🎉 Не вдалося надіслати привітання в головний чат — перевірте, чи бот там є.")
            return False

    async def greet_action(self, chat, act, qid, arg=None):
        if chat not in list(self.host.admins()):
            return "🔒 Затверджують лише власник і співвласники", None
        c, q = self.q_get(qid)
        if not q:
            return "Цього привітання вже немає", self.greet_screen(chat)
        if act == "ok":
            q["st"] = "ok"
        elif act == "no":
            q["st"] = "no"
        elif act == "now":
            if await self.q_send(q):
                q["st"] = "sent"
        elif act == "lt":
            if arg:
                q["at"] = q["at"] + int(arg) * 3600 if arg.isdigit() else q["at"]
            else:
                return None, (self.q_text(q) + "\n\n⏰ <b>На скільки відкласти?</b>", [
                    [("+1 год", self.cb("gr", "lt", qid, 1)), ("+3 год", self.cb("gr", "lt", qid, 3)), ("+1 день", self.cb("gr", "lt", qid, 24))],
                    [("🕐 Свій час", self.cb("gr", "tm", qid)), ("« Назад", self.cb("gr", "q", qid))]])
        elif act == "tm":
            self.ask(chat, "grtm", qid)
            return None, ("🕐 Коли надіслати? Напишіть час <code>09:30</code> або дату й час <code>31.12 18:00</code>.", [[("« Назад", self.cb("gr", "q", qid))]])
        elif act == "ed":
            self.ask(chat, "gred", qid)
            return None, ("✏️ Надішліть новий текст привітання (без тегу — тег і підпис бот додасть сам).\n\nЗараз:\n<blockquote>"
                          + esc(q["body"]) + "</blockquote>", [[("« Назад", self.cb("gr", "q", qid))]])
        self.gsave(c)
        toast = {"ok": "✅ Затверджено — надішлеться вчасно", "no": "❌ Відхилено", "now": "🚀 Надіслано", "lt": "⏰ Відкладено"}.get(act)
        return toast, (self.q_text(q), self.q_rows(q))

    def greet_text_input(self, chat, key, qid, t):
        c, q = self.q_get(qid)
        if not q:
            return "Цього привітання вже немає", self.greet_screen(chat)
        if key == "gred":
            if has_name_forms(t):
                self.ask(chat, "gred", qid)
                return "⚠️ Без імен у тексті: ім'я (офіційна форма) й тег бот додасть сам. Надішліть ще раз.", None
            q["body"] = t.strip()[:1500]
        else:
            now = dt.datetime.now(self.tz())
            m = re.search(r"(?:(\d{1,2})\.(\d{1,2})\s+)?(\d{1,2})[:.](\d{2})", t)
            if not m:
                self.ask(chat, "grtm", qid)
                return "Потрібен час, напр. 09:30 або 31.12 18:00", None
            d_, mo, hh, mm = m.groups()
            day = dt.date(now.year, int(mo), int(d_)) if d_ else dt.date.fromisoformat(q["day"])
            q["at"] = dt.datetime(day.year, day.month, day.day, int(hh), int(mm), tzinfo=self.tz()).timestamp()
        self.gsave(c)
        return "Збережено", (self.q_text(q), self.q_rows(q))

    async def greet_loop(self):
        """Щохвилини: за день — підготувати й надіслати на затвердження; у свій час — надіслати затверджене."""
        await asyncio.sleep(60)
        while True:
            await __import__('sleepgate').wait()  # 😴 у режимі сну — лише після пробудження
            try:
                c = self.gq()
                now = dt.datetime.now(self.tz())
                if c["on"] and c["main_chat"]:
                    if now.strftime("%H:%M") >= PREPARE_AT:
                        await self.greet_prepare(now.date() + dt.timedelta(days=1))
                    await self.greet_prepare(now.date())  # якщо щось не встигли підготувати заздалегідь
                    c = self.gq()
                    for q in c["queue"]:
                        if q["at"] <= time.time() and q["st"] == "ok":
                            if await self.q_send(q):
                                q["st"] = "sent"
                                self.gsave(c)
                                await self.host.notify_admins("📨 Привітання надіслано в головний чат.", [[("🎉 Привітання", self.cb("gr"))]])
                        elif q["at"] <= time.time() and q["st"] == "wait" and not q.get("late"):
                            q["late"] = 1
                            self.gsave(c)
                            await self.host.notify_admins("⏳ Час привітання настав, але його ще не затвердили — без затвердження не надсилаю.\n\n"
                                                          + self.q_text(q), self.q_rows(q))
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                pass
            await asyncio.sleep(60)

    # ---------------------------------------------------------------- екран
    def greet_screen(self, chat):
        from names import canon
        c = self.gcfg()
        gone = self.gone_people()
        with self.db() as con:
            chats = [(r[0], r[1]) for r in con.execute("SELECT id, title FROM chats WHERE on_=1")]
        main = next((t for i, t in chats if i == c["main_chat"]), None)
        L = ["🎉 <b>Привітання</b>", "Дні народження й свята — у головному редакційному чаті, о " + c["hm"] + ". "
             "Лише тих, хто є в головному чаті, не в архіві й не видалений. Кілька свят в один день — одне привітання. "
             "Імена — лише офіційні форми. Кожне привітання готується за день і чекає затвердження власника чи співвласника.", "",
             f"Головний чат: <b>{esc(main) if main else 'не обрано'}</b> · " + ("🟢 увімкнено" if c["on"] else "⚪️ вимкнено"), "",
             "<b>🎂 Дні народження</b>"]
        for name, md in sorted(c["bdays"].items(), key=lambda x: x[1]):
            cn = canon(name)
            st = ("🗄 в архіві — не вітаємо" if cn in gone else "" if cn == AUTHOR
                  else "" if cn in OFFICIAL else "не в списку офіційних імен — не вітаємо")
            L.append(f"• {md[3:]}.{md[:2]} — {esc(official(cn))}" + (f" · {st}" if st else ""))
        L += ["", "<b>🎄 Свята</b>"] + [f"• {k[3:5]}.{k[:2]} {HOL_TIMES.get(k, c['hm'])} — {v}" + (" (лише жінки)" if k in WOMEN_ONLY else "") for k, v in sorted(HOLIDAYS.items(), key=lambda x: (x[0][:5], HOL_TIMES.get(x[0], c['hm'])))]
        L.append(f"• {easter(dt.date.today().year):%d.%m} {c['hm']} — Великдень (щороку інша дата)")
        L.append("\n🔐 Хто може відкривати й змінювати привітання — у «Доступ» людини: 🗞 Редакція → 🎉 Привітання (✅ / ⚠️ лише перегляд / 🚫).")
        rows = [[(("● " if i == c["main_chat"] else "") + (t or str(i))[:30], self.cb("gr", "m", i))] for i, t in chats[:8]]
        q = [x for x in c.get("queue", []) if x["st"] in ("wait", "ok")]
        if q:
            L.append("\n<b>📝 Черга</b> (за день до свята — на затвердження власнику й співвласникам):")
            L += [f"• {dt.datetime.fromtimestamp(x['at'], self.tz()):%d.%m %H:%M} — {esc(x['who'].title() if x['kind'] == 'bday' else x['who'])} · {self.ST[x['st']]}" for x in q[:10]]
            rows += [[(f"📝 {dt.datetime.fromtimestamp(x['at'], self.tz()):%d.%m %H:%M} {(official(x['who']) if x['kind'] == 'bday' else x['who'])[:22]}", self.cb("gr", "q", x["id"]))] for x in q[:6]]
        rows.append([("🟢 Увімкнено" if c["on"] else "⚪️ Вимкнено", self.cb("gr", "on")), ("👁 Що буде сьогодні", self.cb("gr", "p"))])
        return "\n".join(L)[:4000], rows + [[("« Редакція", self.cb())]]
