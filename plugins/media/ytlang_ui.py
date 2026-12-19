"""🎙 Крок «Озвучка й субтитри» перед завантаженням відео з YouTube (мікс до плагіна 📥 Медіа).

Що можна: озвучка + субтитри · лише озвучка · лише субтитри · озвучка + субтитри двома мовами. Мову — окремо для кожного.
Субтитри — власні автора, автоматичні, автопереклад YouTube; немає — «🧠 зробити свої» (одна або кілька мов).
Озвучки потрібною мовою немає — «🧠 озвучити нейромережею» (розпізнавання → переклад → edge-tts). Мову можна ввести назвою.
«⚡ Пропустити» — одразу до звичайного завантаження (крім випадку, коли доріжок кілька і жодна не позначена оригіналом).
Налаштування «Питати про озвучку й субтитри»: завжди · лише коли кілька озвучок · ніколи.
"""
from __future__ import annotations

import io
import logging
import tempfile
from dataclasses import replace
from html import escape as esc
from pathlib import Path

from . import media as M
from . import ytlang as YL

log = logging.getLogger("orion.media.ytlang")

MODES = {"av": "🎙+💬 Озвучка й субтитри", "a": "🎙 Лише озвучка", "s": "💬 Лише субтитри", "av2": "🌐 Озвучка + субтитри двома мовами"}
ASK = (("auto", "коли є що обрати (кілька озвучок або не українською)"), ("always", "завжди"),
       ("multi", "лише коли кілька озвучок"), ("off", "ніколи"))


def warn_text(items, block):
    """Екран «⚠️ Складнощі» — показується ДО спроби і лише тоді, коли складнощі справді є."""
    head = "⛔️ <b>Нейромережею цього не зроблю</b>" if block else "⚠️ <b>Перед початком: є складнощі</b>"
    lines = [head, ""]
    for what, why, tip in items:
        lines += [f"<b>{esc(what)}</b>", f"<i>Чому:</i> {esc(why)}", f"<i>Що зробити:</i> {esc(tip)}", ""]
    if not block:
        lines.append("Можна все одно спробувати — або змінити вибір.")
    return "\n".join(lines).strip()


class YtLangUI:
    YL_ASK = ASK

    # ---------------------------------------------------------------- стан
    def yl(self, job):
        return job.__dict__.setdefault("yl", {"mode": "", "a": "", "s": [], "neural_a": False, "neural_s": [], "subs_only": False})

    def yl_ask_pref(self, chat):
        return self.pref(chat, "yl", "auto")

    def yl_wanted(self, chat, job):
        info = job.items[0].info
        if YL.need_audio_choice(info):
            return True  # без вибору доріжки відео може не скачатися зі звуком
        p = self.yl_ask_pref(chat)
        if p == "off":
            return False
        if p == "multi":
            return len(YL.audio_tracks(info)) > 1
        if p == "auto":  # звичне завантаження українського відео — без зайвого кроку
            return len(YL.audio_tracks(info)) > 1 or YL.base(YL.original_audio(info) or info.get("language") or "uk") != "uk"
        return True

    # ---------------------------------------------------------------- екрани
    def yl_main(self, chat, job):
        info, tok = job.items[0].info, job.token
        st = self.yl(job)
        must = YL.need_audio_choice(info)
        lines = [f"🎙 <b>Озвучка й субтитри</b> · «{esc((job.items[0].title or '')[:90])}»", ""] + [esc(x) for x in YL.summary(info)]
        lines += ["", "Що обрати перед завантаженням?"]
        if must:
            lines.append("⚠️ <i>Озвучок кілька, і YouTube не позначив оригінал — оберіть одну, інакше відео може прийти без звуку.</i>")
        rows = [[(MODES["av"], self.cb("yl", tok, "m", "av"))], [(MODES["a"], self.cb("yl", tok, "m", "a")), (MODES["s"], self.cb("yl", tok, "m", "s"))],
                [(MODES["av2"], self.cb("yl", tok, "m", "av2"))]]
        if not must:
            rows.append([("⚡ Пропустити — завантажити як є", self.cb("yl", tok, "skip"))])
        rows.append([(f"⚙️ Питати: {dict(ASK)[self.yl_ask_pref(chat)]}", self.cb("yl", tok, "pref")), ("« Медіа", self.cb())])
        st.update(mode="", a="", s=[], neural_a=False, neural_s=[], subs_only=False)
        return "\n".join(lines)[:3900], rows

    def yl_audio(self, chat, job, neural=False):
        info, tok = job.items[0].info, job.token
        st = self.yl(job)
        tracks = YL.audio_tracks(info)
        orig = YL.original_audio(info)
        lines = [f"🎙 <b>Мова озвучки</b> · {esc(MODES[st['mode']])}", ""]
        rows, line = [], []
        if not neural:
            have = [t["code"] for t in tracks] or ([orig] if orig else [])
            if have:
                lines.append("На YouTube є: " + ", ".join(YL.label(c, False) + (" ★ оригінал" if c == orig else "") for c in have))
            for c in have:
                line.append((YL.label(c) + (" ★" if c == orig else ""), self.cb("yl", tok, "a", c)))
                if len(line) == 3:
                    rows.append(line)
                    line = []
            if line:
                rows.append(line)
            if not have:
                lines.append("YouTube не вказав мову доріжки — бот візьме ту, що є.")
                rows.append([("🎙 Як є (одна доріжка)", self.cb("yl", tok, "a", "auto"))])
            lines += ["", "Немає потрібної мови? 🧠 Нейромережа розпізнає мовлення, перекладе й озвучить кожну фразу в її час "
                      "(оригінал лишиться тихим фоном)."]
            rows.append([("🧠 Озвучити іншою мовою ▸", self.cb("yl", tok, "an"))])
        else:
            lines.append("🧠 <b>Нейроозвучка</b> — оберіть мову (безкоштовні голоси edge-tts):")
            have = {t["code"] for t in tracks}
            for c in [c for c in YL.VOICES if c not in have]:
                line.append((YL.label(c), self.cb("yl", tok, "na", c)))
                if len(line) == 3:
                    rows.append(line)
                    line = []
            if line:
                rows.append(line)
            lines.append(f"<i>Займає кілька хвилин; відео до {YL.NEURAL_MAX_MIN} хв.</i>")
        rows.append([("⌨️ Ввести мову назвою", self.cb("yl", tok, "at")), ("« Назад", self.cb("yl", tok, "back"))])
        return "\n".join(lines)[:3900], rows

    def yl_need_subs(self, job):
        return 2 if self.yl(job)["mode"] == "av2" else 1

    def yl_subs(self, chat, job):
        info, tok = job.items[0].info, job.token
        st = self.yl(job)
        need = self.yl_need_subs(job)
        s = YL.subtitles(info)
        chosen = st["s"] + st["neural_s"]
        anything = s["own"] or s["auto_orig"] or s["tr"]
        lines = [f"💬 <b>Мова субтитрів</b> · {esc(MODES[st['mode']])}",
                 f"Оберіть {'дві мови' if need == 2 else 'мову'}" + (" (можна кілька, якщо робить нейромережа)" if not anything else "") + ":",
                 "📄 — автора · 🅰 — автоматичні · 🔁 — автопереклад YouTube · 🧠 — зробить нейромережа", ""]
        if not anything:
            lines.insert(1, "⚠️ <i>Субтитрів немає навіть автоматичних. Можу зробити свої: розпізнаю мовлення й перекладу на обрані мови.</i>")
        order = list(dict.fromkeys(list(s["own"]) + list(s["auto_orig"]) + [c for c in YL.POPULAR if c in s["tr"] or not anything]))
        if anything:  # мови, яких на YouTube немає, — нейромережею (у кінці)
            order += [c for c in YL.POPULAR if c not in order]
        rows, line = [], []
        for c in order[:21]:
            kind = YL.sub_kind(info, c)
            mark = "✅" if c in chosen else YL.KIND_MARK[kind]
            line.append((f"{mark} {YL.flag(c)} {c.upper()}", self.cb("yl", tok, "s", c)))
            if len(line) == 3:
                rows.append(line)
                line = []
        if line:
            rows.append(line)
        if chosen:
            lines.append("Обрано: " + ", ".join(YL.label(c, False) + f" ({YL.KIND_TEXT[YL.sub_kind(info, c)]})" for c in chosen))
        rows.append([("⌨️ Ввести мову назвою", self.cb("yl", tok, "st"))])
        if chosen and (len(chosen) >= need or not anything):
            rows.append([(f"▶️ Далі ({len(chosen)})", self.cb("yl", tok, "ok"))])
        rows.append([("🚫 Без субтитрів", self.cb("yl", tok, "s0")), ("« Назад", self.cb("yl", tok, "back"))])
        return "\n".join(lines)[:3900], rows

    def yl_confirm(self, chat, job):
        info, tok = job.items[0].info, job.token
        st = self.yl(job)
        lines = ["✅ <b>Перед завантаженням</b>", ""]
        if st["neural_a"]:
            lines.append(f"🎙 Озвучка: 🧠 {YL.label(st['a'], False)} — зробить нейромережа")
        elif st["mode"] in ("av", "a", "av2"):
            lines.append("🎙 Озвучка: " + (YL.label(st["a"], False) if st["a"] not in ("", "auto") else "як є"))
        subs = st["s"] + st["neural_s"]
        if subs:
            lines.append("💬 Субтитри: " + ", ".join(YL.label(c, False) + f" ({YL.KIND_TEXT[YL.sub_kind(info, c)] if c in st['s'] else YL.KIND_TEXT['']})"
                                                     for c in subs))
        if st["neural_a"] or st["neural_s"]:
            lines += ["", "🧠 <i>Нейромережа: розпізнавання мовлення (безкоштовні Groq / Gemini — що підключено), переклад ШІ, "
                          "живий голос edge-tts — цілими реченнями, з інтонацією й тоном кожної фрази.</i>"]
        rows = [[("▶️ Завантажити", self.cb("yl", tok, "go"))]]
        if subs and not st["neural_a"]:
            rows.append([("📄 Лише файли субтитрів", self.cb("yl", tok, "so"))])
        rows.append([("« Змінити", self.cb("yl", tok, "back"))])
        return "\n".join(lines), rows

    # ---------------------------------------------------------------- дії
    async def yl_show(self, chat, job, status):
        text, rows = self.yl_main(chat, job)
        self.live[chat] = (text, rows)
        await self._status(chat, status, text, rows)

    def yl_after_audio(self, chat, job):
        st = self.yl(job)
        return self.yl_subs(chat, job) if st["mode"] in ("av", "av2") else self.yl_confirm(chat, job)

    def yl_pick_sub(self, job, c):
        st = self.yl(job)
        info = job.items[0].info
        if c in st["s"] or c in st["neural_s"]:
            st["s"] = [x for x in st["s"] if x != c]
            st["neural_s"] = [x for x in st["neural_s"] if x != c]
            return ""
        if len(st["s"] + st["neural_s"]) >= max(self.yl_need_subs(job), 1 if YL.sub_kind(info, c) else 4):
            return "Уже обрано достатньо — зніміть одну мову або натисніть «Далі»"
        (st["s"] if YL.sub_kind(info, c) else st["neural_s"]).append(c)
        return ""

    async def yl_route(self, chat, job, op, arg):
        st = self.yl(job)
        info = job.items[0].info
        if op == "m" and arg in MODES:
            st["mode"] = arg
            return None, (self.yl_subs(chat, job) if arg == "s" else self.yl_audio(chat, job))
        if op == "pref":
            cur = [k for k, _ in ASK]
            nxt = cur[(cur.index(self.yl_ask_pref(chat)) + 1) % len(cur)]
            self.set_pref(chat, "yl", nxt)
            return f"Питати: {dict(ASK)[nxt]}", self.yl_main(chat, job)
        if op == "back":
            return None, self.yl_main(chat, job)
        if op == "an":
            return None, self.yl_audio(chat, job, neural=True)
        if op == "a":
            st["a"], st["neural_a"] = arg, False
            return None, self.yl_after_audio(chat, job)
        if op == "na" and YL.base(arg) in YL.VOICES:
            st["a"], st["neural_a"] = YL.base(arg), True
            return None, self.yl_after_audio(chat, job)
        if op == "at":
            self.ask(chat, "yla", job.token)
            return None, ("⌨️ <b>Мова озвучки</b> — напишіть назву, напр. <code>італійська</code>, <code>English</code> чи <code>pt</code>.",
                          [[("✖️ Скасувати", "m:cancel")]])
        if op == "st":
            self.ask(chat, "yls", job.token)
            return None, ("⌨️ <b>Мова субтитрів</b> — напишіть назву, напр. <code>японська</code> чи <code>de</code>.", [[("✖️ Скасувати", "m:cancel")]])
        if op == "s":
            warn = self.yl_pick_sub(job, arg)
            return warn or None, self.yl_subs(chat, job)
        if op == "s0":
            st["s"], st["neural_s"] = [], []
            return None, self.yl_confirm(chat, job)
        if op == "ok":
            return None, self.yl_confirm(chat, job)
        if op == "nn":  # «без нейромережі»: лише те, що є на YouTube
            st["neural_s"] = []
            if st["neural_a"]:
                st["a"], st["neural_a"] = "auto", False
            return None, self.yl_confirm(chat, job)
        if op in ("go", "so") and arg != "y":
            warn = self.yl_warn(chat, job, op)
            if warn:
                return "⚠️ Є складнощі", warn
        if op in ("go", "so", "skip"):
            if self.busy(chat):
                return "⏳ Ще завантажую попереднє", None
            if op == "skip":
                job.options.audio, job.options.sub_keys = "auto", ""
            else:
                self.yl_apply(job)
            st["subs_only"] = op == "so"
            self._bg(chat, self.yl_continue(chat, job))
            done = ("⚡ Без вибору — завантажую як є" if op == "skip" else "✅ " + self.yl_confirm(chat, job)[0].split("\n", 2)[-1].strip())
            return "⬇️ Далі", (self.live_screen(chat) if self.in_app() else (done[:3500], [[("« Медіа", self.cb())]]))
        return None, self.yl_main(chat, job)

    def yl_difficulties(self, job):
        st = self.yl(job)
        dub = st["a"] if st.get("neural_a") else ""
        return YL.difficulties(job.items[0].info, dub, list(st["neural_s"]) + (list(st["s"]) if dub else []),
                               ai=bool(getattr(getattr(self, "host", None), "ask_ai", None)))

    def yl_warn(self, chat, job, op):
        """Складнощі 🧠 частини — до спроби. Немає складнощів → None, і завантаження просто йде."""
        block, items = self.yl_difficulties(job)
        if not items:
            return None
        tok = job.token
        rows = [] if block else [[("▶️ Все одно зробити", self.cb("yl", tok, op, "y"))]]
        rows.append([("⚡ Без нейромережі — лише з YouTube", self.cb("yl", tok, "nn"))])
        rows.append([("« Змінити", self.cb("yl", tok, "back"))])
        return warn_text(items, block), rows

    def yl_text(self, chat, job, key, text):
        code = YL.parse_lang(text)
        if not code:
            self.ask(chat, key, job.token)
            return "Не знаю такої мови", (f"⚠️ <b>Не впізнав мову «{esc(text[:40])}»</b>\n<i>Чому:</i> її немає в довіднику бота.\n"
                                          "<i>Що зробити:</i> напишіть інакше (українською чи англійською) або двобуквеним кодом, напр. <code>it</code>.",
                                          [[("✖️ Скасувати", "m:cancel")]])
        st, info = self.yl(job), job.items[0].info
        if key == "yla":
            have = {t["code"] for t in YL.audio_tracks(info)} | {YL.original_audio(info)}
            if code in have:
                st["a"], st["neural_a"] = code, False
                return f"🎙 {YL.label(code, False)}", self.yl_after_audio(chat, job)
            if code not in YL.VOICES:
                return "Немає голосу", (f"⚠️ <b>Озвучки мовою «{esc(YL.name(code))}» немає</b>\n<i>Чому:</i> на YouTube такої доріжки немає, "
                                        "а безкоштовного голосу edge-tts для неї бот не знає.\n<i>Що зробити:</i> оберіть іншу мову або візьміть "
                                        "субтитри цією мовою.", self.yl_audio(chat, job, neural=True)[1])
            st["a"], st["neural_a"] = code, True
            return f"🧠 {YL.label(code, False)} — нейромережею", self.yl_after_audio(chat, job)
        warn = self.yl_pick_sub(job, code)
        return (warn or f"💬 {YL.label(code, False)}"), self.yl_subs(chat, job)

    def yl_apply(self, job):
        st, o = self.yl(job), job.options
        info = job.items[0].info
        o.audio = st["a"] if st["a"] and not st["neural_a"] and st["a"] != "auto" else "auto"
        o.sub_keys = YL.sub_keys(info, st["s"])
        o.subs = "off"

    async def yl_continue(self, chat, job):
        """Після вибору: нейроозвучка (замість звичайного), лише субтитри, або звичайний шлях (якість) + свої субтитри у фоні."""
        st = self.yl(job)
        if st.get("neural_a"):
            return await self.yl_neural(chat, job, dub=st["a"], subs=list(dict.fromkeys(st["s"] + st["neural_s"])))
        if st.get("subs_only"):
            await self.yl_subs_only(chat, job)
        else:
            await self.after_lang(chat, job, None)
        if st.get("neural_s"):
            self.mt_run(chat, self.yl_neural(chat, job, dub="", subs=list(st["neural_s"])), "🧠 Свої субтитри")

    async def yl_subs_only(self, chat, job):
        o = job.options
        if not o.sub_keys:
            return
        status = await self._status(chat, None, "📄 Беру субтитри з YouTube…", [[("⏹ Зупинити", self.cb("stop"))]])
        with tempfile.TemporaryDirectory(prefix="orion-subs-") as work:
            try:
                files = await M.fetch_subs(job.items[0], job.items[0].info.get("webpage_url") or job.url, o.sub_keys, Path(work))
            except M.JobError as exc:
                await self._status(chat, status, f"⚠️ <b>Не вдалося взяти субтитри</b>\n<i>Чому:</i> {esc(str(exc))[:300]}\n"
                                   "<i>Що зробити:</i> спробуйте ще раз пізніше або оберіть «🧠 зробити свої».")
                return
            if not files:
                await self._status(chat, status, "⚠️ <b>YouTube не віддав субтитри</b>\n<i>Чому:</i> їх могли прибрати або вони недоступні з сервера.\n"
                                   "<i>Що зробити:</i> оберіть ту саму мову ще раз — бот запропонує 🧠 зробити свої.")
                return
            for f in files:
                await self.send_doc(chat, f, f"💬 Субтитри · {esc(f.name[-40:])}")
        await self._status(chat, status, f"✅ Субтитрів: {len(files)}")

    async def yl_neural(self, chat, job, dub="", subs=()):
        """🧠 Своя озвучка й/або свої субтитри. Збій — з поясненням «чому» і «що зробити», а не голою назвою помилки."""
        try:
            await self._yl_neural(chat, job, dub, subs)
        except Exception as exc:  # noqa: BLE001
            import asyncio
            if isinstance(exc, asyncio.CancelledError):
                raise
            log.exception("yl neural")
            why = str(exc) or type(exc).__name__
            await self.host.notify(chat, f"⚠️ <b>Не вдалося зробити {'озвучку' if dub else 'субтитри'} нейромережею</b>\n<i>Чому:</i> {esc(why[:300])}\n"
                                         "<i>Що зробити:</i> спробуйте ще раз за кілька хвилин; стан розпізнавання й моделей — /limits. "
                                         "Звичайне відео можна скачати без цього кроку («⚡ Пропустити»).")

    async def _yl_neural(self, chat, job, dub="", subs=()):
        """🧠 Своя озвучка й/або свої субтитри: скачати → розпізнати → перекласти → озвучити."""
        item, bot = job.items[0], self.host.bot()
        dur = int(item.info.get("duration") or 0)
        if dur > YL.NEURAL_MAX_MIN * 60:
            await self.host.notify(chat, f"⚠️ <b>Нейромережею не зроблю</b>\n<i>Чому:</i> відео триває {dur // 60} хв, а безкоштовне розпізнавання "
                                         f"тягне до ~{YL.NEURAL_MAX_MIN} хв.\n<i>Що зробити:</i> виріжте фрагмент у «✂️ Монтаж» і зробіть там «🗣 Озвучку».")
            return
        what = " і ".join(x for x in ((f"озвучку {YL.label(dub, False)}" if dub else ""),
                                      ("субтитри " + ", ".join(YL.label(c, False) for c in subs) if subs else "")) if x)
        status = await self._status(chat, None, f"🧠 Готую {esc(what)}: завантажую…", [[("⏹ Зупинити", self.cb("stop"))]])
        source = item.info.get("webpage_url") or job.url
        with tempfile.TemporaryDirectory(prefix="orion-neural-") as work:
            work = Path(work)
            o = replace(job.options, mode="video" if dub else "audio", fmt="" if dub else "m4a", sub_keys="", subs="off", audio="auto",
                        height=min(job.options.height or 720, 720), cuts=())
            path, _t, _i = await M.fetch(item, source, o, work)
            await self._status(chat, status, "🧠 Розпізнаю мовлення…", [[("⏹ Зупинити", self.cb("stop"))]])
            segs, prov = await YL.recognize(path, work)
            ask = getattr(self.host, "ask_ai", None)
            for c in subs:
                await self._status(chat, status, f"🧠 Перекладаю субтитри: {YL.label(c, False)}…", [[("⏹ Зупинити", self.cb("stop"))]])
                tr = await YL.translate_segs(ask, segs, c)
                await bot.send_document(chat, io.BytesIO(YL.srt(tr).encode()), filename=f"subtitles_{c}.srt",
                                        caption=f"💬 Субтитри {YL.label(c, False)} · 🧠 зроблено нейромережею ({prov})")
            if dub:
                await self._status(chat, status, f"🧠 Перекладаю й озвучую: {YL.label(dub, False)}…", [[("⏹ Зупинити", self.cb("stop"))]])
                tr = await YL.translate_segs(ask, YL.phrases(segs), dub, voice=True)
                out = await YL.dub(path, tr, dub, work)
                await self.send_doc(chat, out, f"🎙 Озвучка {YL.label(dub, False)} · 🧠 нейромережею · «{esc((item.title or '')[:80])}»")
        await self._status(chat, status, f"✅ Готово: {esc(what)}")
