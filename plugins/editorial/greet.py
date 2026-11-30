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
AUTHOR = "ОЛЕКСАНДР"  # розробник бота: не вітаємо, лише нагадуємо іншим (без тегів)
SEED_GENDER = {"НАДЯ": "ж", "ЛІЛЯ": "ж", "АТАНАЙЯ": "ж", "ЛАРИСА": "ж", "АЛЬОНА": "ж", "КАТЕРИНА": "ж", "ЛЮДА": "ж",
               "ОЛЕКСАНДР": "ч", "ВАЛЕНТИН": "ч", "РАДИМ": "ч", "АНТІН": "ч"}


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
        """Коротке тепле привітання (2–4 речення) — ШІ, з урахуванням стилю людини; без ШІ — шаблон."""
        samples = self.style_samples(who) if kind == "bday" else []
        prompt = (f"Напиши коротке (2–4 речення) тепле привітання українською для редакційного чату екологічного медіа GreenPost. "
                  f"{'З днем народження: ' + who.title() if kind == 'bday' else 'Свято: ' + who}. {extra} "
                  "Підпис: від редакції GreenPost і від Олександра, який створив цього бота. 1–3 доречні емодзі. Без пафосу й штампів. "
                  + ("Людина в чатах пише так (підлаштуй тон, але не цитуй):\n" + "\n".join("- " + x for x in samples) if samples else "")
                  + "\nВідповідь — лише текст привітання, без імені на початку (ім'я з тегом бот додасть сам).")
        ask = getattr(self.host, "ask_ai", None)
        try:
            if ask:
                text, _m = await asyncio.wait_for(ask(prompt, system="Ти — теплий і дотепний редактор GreenPost.", label="🎉 Привітання"), 60)
                if text and text.strip():
                    return text.strip()[:900]
        except Exception:  # noqa: BLE001
            pass
        if kind == "bday":
            return random.choice([
                "з днем народження! 🎂 Нехай натхнення не закінчується, а кожна тема пишеться легко. Обіймаємо — редакція GreenPost і Олександр 💚",
                "вітаємо з днем народження! 🌿 Багато сил, тепла й приємних новин — і менше дедлайнів. Ваші GreenPost і Олександр 🎉",
            ])
        return f"вітаємо з {who}! 💚 Тепла, спокою й світла — редакція GreenPost і Олександр."

    def day_slots(self, day):
        c = self.gcfg()
        k = day.strftime("%m-%d")
        gone = self.gone_people()
        from names import canon
        bd = [n for n, md in c["bdays"].items() if md == k and canon(n) not in gone and canon(n) != AUTHOR]
        return slots_on(day, bd, c["bdays"].get(AUTHOR) == k and AUTHOR not in gone, c["hm"])

    async def greet_today(self, day=None, dry=False, slot=None):
        """-> [повідомлення]. slot — година ("09:00", "17:00", "00:00"); None — усі години дня (для перегляду).
        dry=True — лише показати (власнику), не надсилати в чат."""
        from names import canon
        c = self.gcfg()
        chat = c.get("main_chat")
        day = day or dt.datetime.now(self.tz()).date()
        if slot is None:
            out = []
            for t in self.day_slots(day):
                ms = await self.greet_today(day, dry, t)
                out += [f"🕘 <b>{t}</b>\n{m}" for m in ms] if dry else ms
            return out
        k = day.strftime("%m-%d")
        main = slot == c["hm"]
        author_here = slot == (AUTHOR_SLOT if k == "01-01" else c["hm"])
        gone = self.gone_people()
        msgs = []
        people = sorted(set(self.people()) | set(c["bdays"]))
        # 🎂 дні народження — кожному окремо
        for name, md in c["bdays"].items():
            cn = canon(name)
            if md != k or cn in gone or not main:
                continue
            if cn == AUTHOR:
                continue
            pres = await self.present(chat, cn) if chat else []
            if not pres and not dry:
                continue
            body = await self.ai_greet("bday", cn)
            tagname = self.tag(pres[0][0], cn.title()) if pres else f"<b>{esc(cn.title())}</b>"
            msgs.append(f"🎂 {tagname}, {esc(body)}")
        # 🎄 свята — разом в одному повідомленні
        hol = holidays_on(day, slot, c["hm"])
        if hol:
            women = all(h[0] in WOMEN_ONLY for h in hol)
            tags = []
            for name in people:
                cn = canon(name)
                if cn in gone or (women and c["gender"].get(cn) != "ж"):
                    continue
                pres = await self.present(chat, cn) if chat else []
                if pres:
                    tags.append(self.tag(pres[0][0], cn.title()))
            names_ = " і ".join(h[1] for h in hol)
            hints = " ".join(h[3] for h in hol if h[3])
            body = await self.ai_greet("hol", names_, "Звертайся до всіх у чаті. " + hints + (" Лише до жінок." if women else ""))
            extra = ""
            if author_here and canon(AUTHOR) not in gone and c["bdays"].get(AUTHOR) == k:
                extra = "\n\n🎈 До речі, сьогодні день народження Олександра — автора цього бота. Не забудьте привітати! 😉"
            msgs.append(f"🎉 <b>{esc(names_)}</b>\n" + (" ".join(dict.fromkeys(tags)) + "\n" if tags else "") + esc(body) + extra)
        elif author_here and c["bdays"].get(AUTHOR) == k and AUTHOR not in gone:
            msgs.append("🎈 Сьогодні день народження Олександра — автора цього бота. Не забудьте привітати! 😉")
        if dry or not chat or not msgs:
            return msgs
        c = self.gcfg()
        sent = set(c["sent"].get(day.isoformat(), []))
        bot = self.host.bot()
        for m in msgs:
            key = str(hash(m[:60]))
            if key in sent:
                continue
            try:
                await bot.send_message(int(chat), m[:4096], parse_mode="HTML")
                sent.add(key)
            except Exception:  # noqa: BLE001
                await self.host.notify_admins("⚠️ 🎉 Не вдалося надіслати привітання в головний чат.")
        c["sent"][day.isoformat()] = sorted(sent)
        self.gsave(c)
        await self.host.notify_admins("🎉 Надіслано привітання в головний чат:\n\n" + "\n\n".join(msgs)[:3500])
        return msgs

    async def greet_loop(self):
        """Кожну хвилину: чи настала година привітання (09:00; Святвечір і Щедрий вечір — 17:00; Новий рік — 00:00)."""
        await asyncio.sleep(60)
        while True:
            try:
                c = self.gcfg()
                now = dt.datetime.now(self.tz())
                if c["on"] and c["main_chat"]:
                    for t in self.day_slots(now.date()):
                        key = f"{now.date().isoformat()}:{t}:done"
                        if now.strftime("%H:%M") >= t and not c["sent"].get(key):
                            await self.greet_today(now.date(), slot=t)
                            c = self.gcfg()
                            c["sent"][key] = [1]
                            self.gsave(c)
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
             "Лише тих, хто є в головному чаті, не в архіві й не видалений. Кілька свят в один день — одне привітання.", "",
             f"Головний чат: <b>{esc(main) if main else 'не обрано'}</b> · " + ("🟢 увімкнено" if c["on"] else "⚪️ вимкнено"), "",
             "<b>🎂 Дні народження</b>"]
        for name, md in sorted(c["bdays"].items(), key=lambda x: x[1]):
            st = "🗄 в архіві — не вітаємо" if canon(name) in gone else ("лише нагадування іншим (автор бота)" if canon(name) == AUTHOR else "")
            L.append(f"• {md[3:]}.{md[:2]} — {esc(name.title())}" + (f" · {st}" if st else ""))
        L += ["", "<b>🎄 Свята</b>"] + [f"• {k[3:5]}.{k[:2]} {HOL_TIMES.get(k, c['hm'])} — {v}" + (" (лише жінки)" if k in WOMEN_ONLY else "") for k, v in sorted(HOLIDAYS.items(), key=lambda x: (x[0][:5], HOL_TIMES.get(x[0], c['hm'])))]
        L.append(f"• {easter(dt.date.today().year):%d.%m} {c['hm']} — Великдень (щороку інша дата)")
        L.append("\n🔐 Хто може відкривати й змінювати привітання — у «Доступ» людини: 🗞 Редакція → 🎉 Привітання (✅ / ⚠️ лише перегляд / 🚫).")
        rows = [[(("● " if i == c["main_chat"] else "") + (t or str(i))[:30], self.cb("gr", "m", i))] for i, t in chats[:8]]
        rows.append([("🟢 Увімкнено" if c["on"] else "⚪️ Вимкнено", self.cb("gr", "on")), ("👁 Що буде сьогодні", self.cb("gr", "p"))])
        return "\n".join(L)[:4000], rows + [[("« Редакція", self.cb())]]
