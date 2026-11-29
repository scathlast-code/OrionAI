"""✍️ Редактор написів і 📐 шаблонів: людина пише тексти, обирає шаблони під соцмережі й налаштовує кожен елемент.

Джерело — скачаний допис (кнопки під файлами), власне фото чи відео (бот сам питає «🎬 Що зробити?») або
Медіа → «✍️ Написи й лого на своє фото чи відео». Тексти — для конкретного файлу; шаблони зберігаються.
Шаблон: розмір кадру (обрізання під нього, без полів), тривалість на відео й ЕЛЕМЕНТИ (текст, плашка, лого, стрілки, емодзі) —
кожен із місцем, розміром, кольором, формою й порядком шарів (передній / задній план).
"""
from __future__ import annotations

import asyncio
import copy
import logging
import tempfile
from pathlib import Path

from . import captions as C
from . import textremove as T

log = logging.getLogger(__name__)

VIDEO_EXT = (".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi")
GRID = {"tl": (0.08, 0.12, "l"), "tc": (0.5, 0.12, "c"), "tr": (0.92, 0.12, "r"),
        "ml": (0.08, 0.5, "l"), "mc": (0.5, 0.5, "c"), "mr": (0.92, 0.5, "r"),
        "bl": (0.08, 0.85, "l"), "bc": (0.5, 0.85, "c"), "br": (0.92, 0.85, "r")}
ARROWS = {"tl": "↖", "tc": "⬆", "tr": "↗", "ml": "⬅", "mc": "⏺", "mr": "➡", "bl": "↙", "bc": "⬇", "br": "↘"}


class CaptionUI(T.TextRemover):
    """Міксин для плагіна «Медіа»."""

    # ================================================================ стан
    def cap_draft(self, chat):
        return self.__dict__.setdefault("_capd", {}).get(chat)

    def cap_new(self, chat, src, hints=None):
        d = {"src": src, "head": "", "loc": "", "who": "", "hints": hints or {}, "clean": False, "found": None, "rep": None}
        self.__dict__.setdefault("_capd", {})[chat] = d
        return d

    def cap_from_job(self, chat, job):
        from . import media as M
        info = job.items[0].info if job.items else {}
        hints = {"loc": M.geotag(info) or "", "who": (M.author(info)[0] or "").lstrip("@")}
        return self.cap_new(chat, ("job", job.token), hints)

    def cap_tpls(self, chat):
        tp = self.pref(chat, "tpl3", None)
        return tp if tp is not None else C.presets()

    def cap_tpls_save(self, chat, tp):
        self.set_pref(chat, "tpl3", tp)

    def cap_sel(self, chat):
        ids = {t["id"] for t in self.cap_tpls(chat)}
        d = self.cap_draft(chat)
        sel = [i for i in (self.pref(chat, "tpl3_sel", None) or []) if i in ids]
        if d and d.get("rep") and d.get("rep_on", True):
            sel = ["rep"] + sel
        return sel

    def tpl_get(self, chat, tid):
        if tid == "rep":
            d = self.cap_draft(chat)
            return d.get("rep") if d else None
        return next((t for t in self.cap_tpls(chat) if t["id"] == tid), None)

    def tpl_put(self, chat, tpl):
        if tpl["id"] == "rep":
            d = self.cap_draft(chat)
            if d:
                d["rep"] = tpl
            return
        tp = self.cap_tpls(chat)
        self.cap_tpls_save(chat, [tpl if t["id"] == tpl["id"] else t for t in tp])

    def all_tpls(self, chat):
        d = self.cap_draft(chat)
        return ([d["rep"]] if d and d.get("rep") else []) + self.cap_tpls(chat)

    # ================================================================ екрани
    def cap_screen(self, chat):
        d = self.cap_draft(chat)
        if not d:
            return "✍️ Редактор закрито — відкрийте його кнопкою «✍️ Написи й лого» під файлом.", [[("« Медіа", self.cb())]]
        esc = self._esc

        def val(f):
            v = d.get(f) or ""
            return f"«{esc(v.replace(chr(10), ' / '))}»" if v else "—"
        sel = self.cap_sel(chat)
        names = [t["name"] for t in self.all_tpls(chat) if t["id"] in sel]
        lines = ["✍️ <b>Написи й шаблони</b>",
                 "<blockquote>1) Напишіть тексти. 2) Оберіть шаблони під соцмережі (вигляд і місце кожного елемента налаштовуються "
                 "там). 3) «✅ Зробити» — той самий файл з тими самими текстами в усіх обраних шаблонах; кілька — одним архівом.</blockquote>"]
        for f, name in C.FIELDS.items():
            lines.append(f"{name}: {val(f)}")
        if d.get("found") is not None:
            fl = [f"{T.KINDS.get(g['kind'], 'напис')} «{esc(g['text'][:40])}»" for g in d["found"]]
            lines.append("🔎 У кадрі: " + ("; ".join(fl) if fl else "чужих написів не знайшов"))
        lines.append(f"🧽 Чужі тексти: {'прибрати (ШІ шукає, ffmpeg прибирає)' if d.get('clean') else 'залишити'}")
        lines.append("📐 Шаблони: " + (esc(", ".join(names)) if names else "ще не обрано"))
        rows = [[(f"✏️ {name}", self.cb("cpt", f)) for f, name in C.FIELDS.items()]]
        h = d.get("hints") or {}
        fill = [(f"🪄 {C.FIELDS[f]}: {h[f][:18]}", self.cb("cph", f)) for f in ("loc", "who") if h.get(f) and not d.get(f)]
        if fill:
            rows.append(fill)
        rows.append([(f"📐 Шаблони · обрано {len(sel)}", self.cb("tpl"))])
        rows.append([(f"🧽 Чужі тексти: {'прибрати' if d.get('clean') else 'лишити'}", self.cb("cpk")), ("🔎 Знайти в кадрі", self.cb("cpf"))])
        rows.append([("👁 Перегляд", self.cb("tpv")), (f"✅ Зробити · {len(sel)}", self.cb("tpg"))])
        rows.append([("🗑 Очистити тексти", self.cb("cpx")), ("« Медіа", self.cb())])
        rows.append([(("🔔" if self.pref(chat, "cap_offer", True) else "🔕") + " Пропонувати для надісланих файлів", self.cb("capo"))])
        return "\n".join(lines), rows

    def tpl_screen(self, chat):
        tps, sel = self.all_tpls(chat), self.cap_sel(chat)
        lines = ["📐 <b>Шаблони під соцмережі</b>",
                 "<blockquote>Шаблон — розмір кадру (фото й відео обрізаються точно під нього, без полів) і набір елементів: тексти, "
                 "плашки, лого, стрілки, емодзі. Позначте потрібні — бот зробить усі одразу.</blockquote>"]
        for t in tps:
            fm = C.FORMATS.get(t.get("fmt"), C.FORMATS["orig"])
            lines.append(f"{'✅' if t['id'] in sel else '☐'} <b>{self._esc(t['name'])}</b> — {fm[0]}, елементів: {len(t.get('els') or [])}")
        rows = [[(("✅ " if t["id"] in sel else "☐ ") + t["name"][:32], self.cb("tps", t["id"]))] for t in tps]
        rows.append([("➕ Новий шаблон", self.cb("tpn")), ("✏️ Налаштувати", self.cb("tpm"))])
        rows.append([("👁 Перегляд", self.cb("tpv")), (f"✅ Зробити · {len(sel)}", self.cb("tpg"))])
        rows.append([("♻️ Стандартні шаблони", self.cb("tpr")), ("« До написів", self.cb("cap"))])
        return "\n".join(lines), rows

    def tpl_manage_screen(self, chat):
        rows = [[(f"✏️ {t['name'][:32]}", self.cb("tpe", t["id"]))] for t in self.all_tpls(chat)]
        rows.append([("« Шаблони", self.cb("tpl"))])
        return "✏️ <b>Який шаблон налаштувати?</b>", rows

    def tpl_edit_screen(self, chat, tid):
        t = self.tpl_get(chat, tid)
        if not t:
            return self.tpl_screen(chat)
        fm = C.FORMATS.get(t.get("fmt"), C.FORMATS["orig"])
        txt = (f"✏️ <b>Шаблон «{self._esc(t['name'])}»</b>\n\n📐 Розмір: <b>{fm[0]}</b> — {fm[1]}\n"
               f"✂️ Інші пропорції: <b>{C.FITS.get(t.get('fit', 'crop'))}</b>\n⏱ На відео: <b>{C.DURATIONS.get(str(t.get('dur', '3')))}</b>\n"
               "🧩 Елементи (від заднього плану до переднього): " + ", ".join(C.el_label(e) for e in t.get("els") or []))
        cb = lambda k, v: self.cb("tpx", tid, k, v)  # noqa: E731
        fmts = list(C.FORMATS.items())
        rows = [[(("✅ " if t.get("fmt") == k else "") + v[0], cb("fmt", k)) for k, v in fmts[i:i + 2]] for i in range(0, len(fmts), 2)]
        rows.append([(("✅ " if t.get("fit", "crop") == k else "") + {"crop": "✂️ обрізати", "blur": "🌫 розмите тло", "pad": "⬛ поля"}[k],
                      cb("fit", k)) for k in C.FITS])
        rows.append([(f"⏱ {C.DURATIONS.get(str(t.get('dur', '3')))}", cb("dur", "1")), (f"🧩 Елементи · {len(t.get('els') or [])}", self.cb("tel", tid))])
        rows.append([("👁 Перегляд", self.cb("tpv", tid)), ("✏️ Назва", cb("name", "1"))])
        rows.append([("📄 Копія", cb("copy", "1")), ("🗑 Видалити", cb("del", "1"))])
        rows.append([("« Шаблони", self.cb("tpl"))])
        return txt, rows

    def tel_screen(self, chat, tid):
        t = self.tpl_get(chat, tid)
        if not t:
            return self.tpl_screen(chat)
        els = t.get("els") or []
        txt = (f"🧩 <b>Елементи шаблону «{self._esc(t['name'])}»</b>\n\nПерший — на задньому плані, останній — на передньому. "
               "Натисніть елемент, щоб змінити місце, розмір, колір, форму чи порядок.")
        rows = [[(f"{i + 1}. {C.el_label(e)}", self.cb("ee", tid, i, "open"))] for i, e in enumerate(els)]
        rows.append([("➕ Додати елемент", self.cb("tea", tid)), ("👁 Перегляд", self.cb("tpv", tid))])
        rows.append([("« Шаблон", self.cb("tpe", tid))])
        return txt, rows

    def tea_screen(self, tid):
        rows = [[("📰 Заголовок", self.cb("teo", tid, "head")), ("📍 Місце", self.cb("teo", tid, "loc")), ("🎥 Автор", self.cb("teo", tid, "who"))],
                [("✏️ Свій текст", self.cb("teo", tid, "own")), ("▭ Плашка", self.cb("teo", tid, "box"))],
                [("🏷 Лого", self.cb("teo", tid, "logo")), ("⋙ Стрілки", self.cb("teo", tid, "arrows")), ("😀 Емодзі", self.cb("teo", tid, "emoji"))],
                [("« Елементи", self.cb("tel", tid))]]
        return "➕ <b>Що додати?</b>\nНовий елемент стане на передній план; порядок можна змінити.", rows

    def ee_screen(self, chat, tid, i):
        t = self.tpl_get(chat, tid)
        els = (t or {}).get("els") or []
        if not t or not 0 <= i < len(els):
            return self.tel_screen(chat, tid)
        e = els[i]
        kind = e["t"]
        step = self.pref(chat, "cap_step", 0.02)
        desc = [f"🧩 <b>{C.el_label(e)}</b> — шар {i + 1} з {len(els)}",
                f"📍 Місце: {int(round(e.get('x', 0.5) * 100))} % × {int(round(e.get('y', 0.5) * 100))} % "
                f"(прив'язка {'ліворуч' if e.get('ax') == 'l' else 'праворуч' if e.get('ax') == 'r' else 'по центру'})",
                f"🔠 Розмір: {int(round(e.get('scale', 1) * 100))} %"]
        if kind in ("text", "box"):
            desc.append(f"↔ Ширина: {int(round(e.get('w', 0.8) * 100))} % кадру"
                        + (f" · ↕ висота {int(round(e.get('h', 0.1) * 100))} %" if kind == "box" else ""))
        if kind in ("text", "box", "arrows"):
            desc.append(f"🎨 Колір{' тексту' if kind == 'text' else ''}: {C.color_name(e.get('color'))}")
        if kind == "text":
            desc.append(f"▭ Підкладка: {C.color_name(e['bg']) if e.get('bg') else 'без підкладки'} · форма: {C.SHAPES.get(e.get('shape', 'pill'))}")
            desc.append(f"Аа: {'ВЕЛИКІ' if e.get('upper', True) else 'як написано'} · 𝘐 курсив: {'так' if e.get('italic') else 'ні'} · "
                        f"значок: {C.ICONS.get(e.get('icon', ''))} · шрифт Lora жирний")
            if e.get("fit"):
                desc.append("📌 Стоїть на місці старого напису (розмір підганяється під нього)")
        if kind == "logo":
            desc.append(f"🏷 Вигляд: {C.LOGOS.get(e.get('logo', 'brand'))[0]}")
        desc.append(f"\n<i>Стрілки ⬅➡⬆⬇ посувають на {int(step * 1000) / 10:g} % кадру.</i>")
        cb = lambda op, v="1": self.cb("ee", tid, i, op, v)  # noqa: E731
        rows = []
        if not e.get("fit"):
            rows += [[(ARROWS[r + c], cb("at", r + c)) for c in ("l", "c", "r")] for r in ("t", "m", "b")]
        rows.append([("⬅", cb("mv", "l")), ("➡", cb("mv", "r")), ("⬆", cb("mv", "u")), ("⬇", cb("mv", "d"))])
        rows.append([("🔠 менше", cb("sz", "-")), (f"{int(round(e.get('scale', 1) * 100))} %", cb("sz", "1")), ("🔠 більше", cb("sz", "+"))])
        rows.append([("⏫ на передній", cb("z", "top")), ("⏬ на задній", cb("z", "bot"))])
        rows.append([("🔼 шар вище", cb("z", "up")), ("🔽 шар нижче", cb("z", "down")), (f"крок {int(step * 1000) / 10:g} %", cb("step"))])
        if kind in ("text", "box") and not e.get("fit"):
            rows.append([("↔ вужче", cb("w", "-")), ("↔ ширше", cb("w", "+"))]
                        + ([("↕ нижча", cb("h", "-")), ("↕ вища", cb("h", "+"))] if kind == "box" else []))
        if kind in ("text", "box", "arrows"):
            cols = [(("✅" if e.get("color") == k else "") + C.COLOR_BTN[k], cb("col", k)) for k in C.COLORS]
            if kind == "text" and ((self.cap_draft(chat) or {}).get("orig") or {}).get(e.get("src")):
                cols.append((("✅" if e.get("color") == "orig" else "") + "🎨 як був", cb("col", "orig")))
            rows += [cols[j:j + 2] for j in range(0, len(cols), 2)]
        if kind == "text":
            bgs = [(("✅ " if not e.get("bg") else "") + "▭ без підкладки", cb("bg", "-"))]
            bgs += [(("✅" if e.get("bg") == k else "") + "▭ " + C.COLOR_BTN[k], cb("bg", k)) for k in C.COLORS]
            rows += [bgs[j:j + 2] for j in range(0, len(bgs), 2)]
        if kind in ("text", "box"):
            cur = e.get("shape", "pill" if kind == "text" else "soft")
            rows.append([(("✅ " if cur == k else "") + v, cb("shape", k)) for k, v in C.SHAPES.items()])
        if kind == "text":
            rows.append([(("✅ " if e.get("upper", True) else "") + "АА великі", cb("up")), (("✅ " if e.get("italic") else "") + "𝘐 курсив", cb("it")),
                         (f"значок {C.ICONS.get(e.get('icon', '')) if e.get('icon') else '—'}", cb("icon"))])
            src = e.get("src") or ""
            rows.append([(f"Текст: {C.FIELDS.get(src)}", cb("src"))] if src else
                        [("Текст: ✏️ свій", cb("src")), ("✏️ Змінити свій текст", cb("txt"))])
        if kind == "logo":
            rows.append([(("✅ " if e.get("logo", "brand") == k else "") + v[0].split(" (")[0], cb("lg", k)) for k, v in C.LOGOS.items()])
        if kind == "emoji":
            rows.append([("😀 Інше емодзі", cb("txt"))])
        rows.append([("📄 Дублювати", cb("dup")), ("🗑 Видалити", cb("del"))])
        rows.append([("👁 Перегляд", self.cb("tpv", tid)), ("« Елементи", self.cb("tel", tid))])
        return "\n".join(desc), rows

    # ================================================================ маршрути
    async def cap_route(self, chat, a, x, y, rest=""):
        if a == "capf":  # власний файл
            self.armed[chat] = "cap"
            return None, ("✍️ <b>Надішліть фото чи відео</b>, на яке накласти написи (краще документом, щоб Telegram не стискав).",
                          [[("✖️ Скасувати", self.cb("unarm"))]])
        if a == "capo":
            on = not self.pref(chat, "cap_offer", True)
            self.set_pref(chat, "cap_offer", on)
            return ("🔔 Пропонуватиму редагування" if on else "🔕 Більше не пропоную (увімкнути — у редакторі написів)"), None
        if a == "capu":
            src = (self.__dict__.get("_capu") or {}).get(x)
            if not src:
                return "Файл застарів — надішліть його ще раз", None
            return self._cap_start(chat, self.cap_new(chat, ("file",) + tuple(src)), rest)
        if a in ("capj", "capt"):
            job = self.job_by(chat, x)
            if not job:
                return self.revive(chat, x)
            return self._cap_start(chat, self.cap_from_job(chat, job), "c" if a == "capt" else "")
        if a in ("tpl", "tpm", "tps", "tpr", "tpn", "tpe", "tpx", "tel", "tea", "teo", "ee"):
            return await self.tpl_route(chat, a, x, rest)
        d = self.cap_draft(chat)
        if not d:
            return "Редактор закрито", self.cap_screen(chat)
        if a == "cap":
            return None, self.cap_screen(chat)
        if a == "cpt" and x in C.FIELDS:
            self.ask(chat, "cpt", x)
            ex = {"head": "Напр.: <code>Канадець знайшов гавкаючого котика</code>. Новий рядок — з нового рядка.",
                  "loc": "Напр.: <code>Ванкувер</code>", "who": "Напр.: <code>karpaty_posydok | Threads</code>"}[x]
            return None, (f"✏️ <b>{C.FIELDS[x]}</b> — надішліть текст. Емодзі теж можна.\n{ex}\n«-» — прибрати.", [[("✖️ Скасувати", self.cb("cap"))]])
        if a == "cph" and x in ("loc", "who"):
            d[x] = (d.get("hints") or {}).get(x, "")
            return "🪄 Підставлено", self.cap_screen(chat)
        if a == "cpk":
            d["clean"] = not d.get("clean")
            return None, self.cap_screen(chat)
        if a == "cpf":
            if self.busy(chat):
                return "⏳ Ще виконую попереднє", None
            self._bg(chat, self.cap_find(chat))
            return "🔎 Шукаю написи в кадрі…", None
        if a == "cpx":
            d.update(head="", loc="", who="")
            return "🗑 Очищено", self.cap_screen(chat)
        if a in ("tpg", "tpv"):
            only = x if a == "tpv" and x else None
            if not only and not self.cap_sel(chat):
                return "Позначте хоч один шаблон (📐 Шаблони)", None
            if self.busy(chat):
                return "⏳ Ще виконую попереднє", None
            self._bg(chat, self.tpl_go(chat, preview=(a == "tpv"), only=only))
            return ("👁 Готую перегляд" if a == "tpv" else "✅ Роблю в шаблонах"), None
        return None, self.cap_screen(chat)

    def _cap_start(self, chat, d, mode):
        if mode == "c":  # 🧽 прибрати чи замінити тексти — одразу шукаємо написи
            d["clean"] = True
            if not self.busy(chat):
                self._bg(chat, self.cap_find(chat))
            return "🔎 Шукаю написи в кадрі…", self.cap_screen(chat)
        if mode == "t":
            return None, self.tpl_screen(chat)
        return None, self.cap_screen(chat)

    async def tpl_route(self, chat, a, x, rest):
        if a == "tpl":
            return None, self.tpl_screen(chat)
        if a == "tpm":
            return None, self.tpl_manage_screen(chat)
        if a == "tps":
            if x == "rep":
                d = self.cap_draft(chat)
                if d:
                    d["rep_on"] = not d.get("rep_on", True)
                return None, self.tpl_screen(chat)
            sel = [i for i in self.cap_sel(chat) if i != "rep"]
            sel = [i for i in sel if i != x] if x in sel else sel + [x]
            self.set_pref(chat, "tpl3_sel", sel)
            return None, self.tpl_screen(chat)
        if a == "tpr":
            self.set_pref(chat, "tpl3", None)
            self.set_pref(chat, "tpl3_sel", [])
            return "♻️ Повернуто стандартні", self.tpl_screen(chat)
        if a == "tpn":
            tp = self.cap_tpls(chat)
            n = 1 + max([int(t["id"][1:]) for t in tp if t["id"][1:].isdigit()] or [0])
            tp.append({"id": f"u{n}", "name": f"Мій шаблон {n}", "fmt": "post", "fit": "crop", "dur": "3",
                       "els": [C.T("head", y=0.8), C.LG()]})
            self.cap_tpls_save(chat, tp)
            return "➕ Створено", self.tpl_edit_screen(chat, f"u{n}")
        if a == "tpe":
            return None, self.tpl_edit_screen(chat, x)
        if a == "tel":
            return None, self.tel_screen(chat, x)
        if a == "tea":
            return None, self.tea_screen(x)
        t = self.tpl_get(chat, x)
        if not t:
            return "Шаблону вже немає", self.tpl_screen(chat)
        if a == "teo":
            new = {"head": C.T("head", y=0.8), "loc": C.T("loc", x=0.1, y=0.3, ax="l", scale=0.62, bg="light", icon="pin", w=0.4, shape="soft"),
                   "who": C.T("who", x=0.9, y=0.12, ax="r", scale=0.5, icon="cam", w=0.3), "own": C.T("", txt="Ваш текст", y=0.5, scale=0.7),
                   "box": C.BX(), "logo": C.LG(), "arrows": C.AR(), "emoji": C.EM("😠", 0.5, 0.5)}.get(rest)
            if not new:
                return None, self.tea_screen(x)
            t.setdefault("els", []).append(new)
            self.tpl_put(chat, t)
            i = len(t["els"]) - 1
            if rest in ("own", "emoji"):
                self.ask(chat, "eet", f"{x}:{i}")
                return None, ("✏️ Надішліть " + ("текст для елемента." if rest == "own" else "емодзі, напр. 😠 чи 🔥."),
                              [[("✖️ Пізніше", self.cb("ee", x, i, "open"))]])
            return "➕ Додано", self.ee_screen(chat, x, i)
        if a == "tpx":
            k, v = (rest.split(":", 1) + [""])[:2]
            if k == "fmt" and v in C.FORMATS:
                t["fmt"] = v
            elif k == "fit" and v in C.FITS:
                t["fit"] = v
            elif k == "dur":
                keys = list(C.DURATIONS)
                cur = str(t.get("dur", "3"))
                t["dur"] = keys[(keys.index(cur) + 1) % len(keys)] if cur in keys else "3"
            elif k == "name":
                self.ask(chat, "tpn", x)
                return None, ("✏️ Надішліть назву шаблону, напр. <code>Reels GreenPost</code>.", [[("✖️ Скасувати", self.cb("tpe", x))]])
            elif k == "copy":
                tp = self.cap_tpls(chat)
                n = 1 + max([int(u["id"][1:]) for u in tp if u["id"][1:].isdigit()] or [0])
                cp = {**copy.deepcopy(t), "id": f"u{n}", "name": (t["name"] + " · копія")[:40]}
                tp.append(cp)
                self.cap_tpls_save(chat, tp)
                return "📄 Копію створено", self.tpl_edit_screen(chat, cp["id"])
            elif k == "del":
                if x == "rep":
                    d = self.cap_draft(chat)
                    if d:
                        d["rep"] = None
                else:
                    self.cap_tpls_save(chat, [u for u in self.cap_tpls(chat) if u["id"] != x])
                return "🗑 Видалено", self.tpl_screen(chat)
            self.tpl_put(chat, t)
            return "✅", self.tpl_edit_screen(chat, x)
        if a == "ee":
            parts = rest.split(":") + ["", "", ""]
            try:
                i = int(parts[0])
            except ValueError:
                return None, self.tel_screen(chat, x)
            op, v = parts[1], parts[2]
            els = t.get("els") or []
            if not 0 <= i < len(els):
                return None, self.tel_screen(chat, x)
            e = els[i]
            step = self.pref(chat, "cap_step", 0.02)
            if op == "open":
                return None, self.ee_screen(chat, x, i)
            if op == "at" and v in GRID:
                e["x"], e["y"], e["ax"] = GRID[v]
            elif op == "mv":
                dx, dy = {"l": (-step, 0), "r": (step, 0), "u": (0, -step), "d": (0, step)}.get(v, (0, 0))
                if e.get("fit"):
                    e["dx"], e["dy"] = round(e.get("dx", 0) + dx, 4), round(e.get("dy", 0) + dy, 4)
                else:
                    e["x"] = round(max(-0.2, min(1.2, e.get("x", 0.5) + dx)), 4)
                    e["y"] = round(max(-0.2, min(1.2, e.get("y", 0.5) + dy)), 4)
            elif op == "step":
                self.set_pref(chat, "cap_step", 0.005 if step >= 0.02 else 0.02)
                return None, self.ee_screen(chat, x, i)
            elif op == "sz":
                sc = 1.0 if v == "1" else e.get("scale", 1.0) * (1.1 if v == "+" else 1 / 1.1)
                e["scale"] = round(max(C.SCALE_MIN, min(C.SCALE_MAX, sc)), 3)
            elif op == "w":
                e["w"] = round(max(0.05, min(1.0, e.get("w", 0.8) + (0.04 if v == "+" else -0.04))), 3)
            elif op == "h":
                e["h"] = round(max(0.02, min(1.0, e.get("h", 0.1) + (0.01 if v == "+" else -0.01))), 3)
            elif op == "col" and (v in C.COLORS or v == "orig"):
                e["color"] = v
            elif op == "bg":
                e["bg"] = "" if v == "-" else (v if v in C.COLORS else e.get("bg", ""))
            elif op == "shape" and v in C.SHAPES:
                e["shape"] = v
            elif op == "up":
                e["upper"] = not e.get("upper", True)
            elif op == "it":
                e["italic"] = not e.get("italic")
            elif op == "icon":
                keys = list(C.ICONS)
                e["icon"] = keys[(keys.index(e.get("icon", "")) + 1) % len(keys)] if e.get("icon", "") in keys else ""
            elif op == "src":
                keys = ["head", "loc", "who", ""]
                e["src"] = keys[(keys.index(e.get("src", "")) + 1) % len(keys)] if e.get("src", "") in keys else "head"
                e.pop("fit", None)
            elif op == "txt":
                self.ask(chat, "eet", f"{x}:{i}")
                return None, ("✏️ Надішліть " + ("емодзі." if e["t"] == "emoji" else "свій текст для елемента (новий рядок — з нового рядка)."),
                              [[("✖️ Скасувати", self.cb("ee", x, i, "open"))]])
            elif op == "lg" and v in C.LOGOS:
                e["logo"] = v
            elif op == "z":
                j = {"top": len(els) - 1, "bot": 0, "up": min(len(els) - 1, i + 1), "down": max(0, i - 1)}.get(v, i)
                els.insert(j, els.pop(i))
                t["els"] = els
                self.tpl_put(chat, t)
                return f"🧩 Тепер шар {j + 1} з {len(els)}", self.ee_screen(chat, x, j)
            elif op == "dup":
                els.insert(i + 1, copy.deepcopy(e))
                self.tpl_put(chat, t)
                return "📄 Дубль — шаром вище", self.ee_screen(chat, x, i + 1)
            elif op == "del":
                els.pop(i)
                self.tpl_put(chat, t)
                return "🗑 Видалено", self.tel_screen(chat, x)
            self.tpl_put(chat, t)
            return "✅", self.ee_screen(chat, x, i)
        return None, self.tpl_screen(chat)

    async def cap_text(self, chat, field, text):
        d = self.cap_draft(chat)
        if not d:
            return "Редактор закрито", self.cap_screen(chat)
        text = (text or "").strip()
        d[field] = "" if text in ("-", "—") else text[:300]
        return "✍️ Записано", self.cap_screen(chat)

    async def tpl_name(self, chat, tid, text):
        t = self.tpl_get(chat, tid)
        if t and (text or "").strip():
            t["name"] = text.strip()[:40]
            self.tpl_put(chat, t)
        return "✏️ Назву змінено", self.tpl_edit_screen(chat, tid)

    async def el_text(self, chat, data, text):
        tid, _, i = str(data).partition(":")
        t = self.tpl_get(chat, tid)
        try:
            e = t["els"][int(i)]
        except (TypeError, ValueError, IndexError, KeyError):
            return "Елемента вже немає", self.tpl_screen(chat)
        e["txt"] = (text or "").strip()[:200]
        if e["t"] == "text":
            e["src"] = ""
        self.tpl_put(chat, t)
        return "✍️ Записано", self.ee_screen(chat, tid, int(i))

    async def cap_offer(self, msg, file, name):
        """Людина надіслала своє фото чи відео — пропонуємо написи й шаблони (вимикається в редакторі)."""
        import secrets
        from .common import safe_name
        chat = msg.chat_id
        if not self.pref(chat, "cap_offer", True) or self.armed.get(chat):
            return
        kind = "video" if (msg.video or msg.animation or str(getattr(file, "mime_type", "") or "").startswith("video/")) else "photo"
        tok = secrets.token_hex(4)
        self.__dict__.setdefault("_capu", {})[tok] = (file.file_id, safe_name(name), getattr(file, "file_size", 0) or 0, msg.message_id, kind)
        rows = [[("✍️ Написи й шаблони", self.cb("capu", tok)), ("📐 Обрати шаблони", self.cb("capu", tok, "t"))],
                [("🧽 Прибрати чи замінити тексти", self.cb("capu", tok, "c"))], [("🔕 Не пропонувати", self.cb("capo"))]]
        await self.host.bot().send_message(chat, ("🎬 Що зробити з цим відео?" if kind == "video" else "🖼 Що зробити з цим фото?"),
                                           reply_markup=self._markup(rows), reply_to_message_id=msg.message_id, disable_notification=True)

    async def cap_on_file(self, chat, msg, file, name):
        """Власне фото чи відео для редактора написів."""
        from .common import safe_name
        kind = "video" if (getattr(file, "duration", None) is not None or Path(name).suffix.lower() in VIDEO_EXT
                           or str(getattr(file, "mime_type", "") or "").startswith("video/")) else "photo"
        self.cap_new(chat, ("file", file.file_id, safe_name(name), getattr(file, "file_size", 0) or 0, msg.message_id, kind))
        t, rows = self.cap_screen(chat)
        await self.host.notify(chat, t, rows)

    # ================================================================ робота
    async def _cap_sources(self, chat, d, work, first_only=False):
        """-> [(шлях, 'video'|'photo')] — файли, на які накладати."""
        from dataclasses import replace
        from . import media as M
        src = d["src"]
        if src[0] == "file":
            _f, file_id, name, size, mid, kind = src
            dest = work / name
            if size > 20 * 1024 * 1024:
                if not self.big.ready():
                    raise RuntimeError("Файл більший за 20 МБ — потрібні TELEGRAM_API_ID і TELEGRAM_API_HASH у Railway")
                await self.big.download(chat, mid, dest)
            else:
                await (await self.host.bot().get_file(file_id)).download_to_drive(str(dest))
            return [(dest, kind)]
        job = self.job_by(chat, src[1])
        if not job:
            raise RuntimeError("Посилання застаріло — надішліть його ще раз")
        vis, _aud, imgs = self.parts(job)
        out = []
        for k in vis[:1] if first_only else vis[:10]:
            is_img = k in imgs
            opts = replace(job.options, cuts=()) if is_img else replace(job.options, mode="video", cuts=(),
                                                                         height=min(job.options.height or 1080, 1080))
            sub = work / f"s{k}"
            sub.mkdir(exist_ok=True)
            path, _t, _i = await M.fetch(job.items[k - 1], job.url, opts, sub)
            out.append((Path(path), "photo" if is_img else "video"))
        return out

    async def _cap_analyse(self, path, kind, work):
        """🔎 ШІ знаходить написи -> (написи, рамки полів, кольори старих написів)."""
        from PIL import Image
        from .common import run
        from . import media as M
        groups, _dur = await self.find_texts(path, kind)
        fb = T.field_boxes(groups)
        orig = {}
        for f, g in fb.items():
            try:
                img = path
                if kind == "video":
                    img = work / f"ink_{f}.png"
                    await run(*M.FF, "-ss", str(g["a"] + 0.3), "-i", str(path), "-frames:v", "1", str(img), timeout=60)
                im = Image.open(img)
                orig[f] = list(T.sample_ink(im, g["box"]))
                pill = T.pill_color(im, g["box"])
                if pill:
                    orig[f + "_bg"] = list(pill)
            except Exception:  # noqa: BLE001
                log.info("captions: колір старого напису не взято", exc_info=True)
        return groups, {f: g["box"] for f, g in fb.items()}, orig

    async def cap_find(self, chat):
        d = self.cap_draft(chat)
        status = await self._status(chat, None, "🔎 Шукаю написи в кадрі (ШІ дивиться кілька кадрів)…", [[("⏹ Зупинити", self.cb("stop"))]])
        try:
            with tempfile.TemporaryDirectory(prefix="orion-capf-") as work:
                work = Path(work)
                path, kind = (await self._cap_sources(chat, d, work, first_only=True))[0]
                groups, boxes, orig = await self._cap_analyse(path, kind, work)
            obg = {f: orig.pop(f + "_bg") for f in list(C.FIELDS) if f + "_bg" in orig}
            d.update(found=groups, boxes=boxes, orig=orig, orig_bg=obg, clean=bool(groups) or d.get("clean"))
            for f, txt in T.found_hints(groups).items():
                d.setdefault("hints", {})[f] = txt
                if not d.get(f):
                    d[f] = txt  # старий текст — за основу, можна переписати
            if boxes:  # 📌 тієї ж форми й на тому ж місці — окремий шаблон цього файлу (можна вимкнути чи змінити)
                d["rep"], d["rep_on"] = C.replace_template(boxes, orig, obg), True
            t, rows = self.cap_screen(chat)
            await self._status(chat, status, t, rows)
        except Exception as exc:  # noqa: BLE001
            log.info("captions: пошук написів", exc_info=True)
            await self._status(chat, status, f"🔎 Не вдалося знайти написи ({self._esc(type(exc).__name__)})", [[("✍️ До написів", self.cb("cap"))]])

    async def _cap_prepare(self, chat, d, work, status, title, first_only=False, tps=()):
        """Файли для накладання -> [(шлях, вид, cfg)].
        🧽 чужі тексти прибрано (якщо ввімкнено). Якщо в джерелі вже є наше лого GreenPost — його не чіпаємо (не прибираємо,
        не переносимо, не змінюємо) і другого не ставимо: шаблон накладає решту елементів. ШІ лише знаходить лого."""
        srcs = await self._cap_sources(chat, d, work, first_only=first_only)
        adds_logo = any(e.get("t") == "logo" for t in tps for e in (t.get("els") or []))
        out_list = []
        for n, (path, kind) in enumerate(srcs, 1):
            groups, cfg = [], d
            if d.get("clean"):
                await self._status(chat, status, f"{title}: прибираю чужі тексти {n}/{len(srcs)}…", [[("⏹ Зупинити", self.cb("stop"))]])
                if n == 1 and d.get("found") is not None:
                    groups = list(d["found"])
                else:
                    groups, boxes, orig = await self._cap_analyse(path, kind, work)
                    obg = {f: orig.pop(f + "_bg") for f in list(C.FIELDS) if f + "_bg" in orig}
                    cfg = {**d, "orig": {**(d.get("orig") or {}), **orig}, "orig_bg": {**(d.get("orig_bg") or {}), **obg}, "boxes_n": boxes}
            if adds_logo:
                key = f"ourlogo{n}"
                box = d.get(key, "?")
                if box == "?":
                    box = await self.find_ourlogo(path, kind)
                    d[key] = box
                if box:
                    cfg = {**cfg, "has_logo": True, "logo_box": list(box)}
            if groups:
                from .common import bar
                out = work / (f"clean{n}" + (".mp4" if kind == "video" else ".jpg"))

                async def pct(frac, left, _n=n):
                    await self._status(chat, status, f"{title}: прибираю чужі тексти {_n}/{len(srcs)}\n{bar(frac)} {int(frac * 100)} %"
                                       + (f" · лишилось ≈{self.mmss(left)}" if left is not None else " · рахую час…"),
                                       [[("⏹ Зупинити", self.cb("stop"))]])
                path = await self.remove_texts(path, kind, groups, out, on_pct=pct)
            out_list.append((path, kind, cfg))
        if any(c.get("has_logo") for _p, _k, c in out_list):
            await self._status(chat, status, f"{title}: 🏷 у файлі вже є лого GreenPost — лишаю як є, друге не ставлю…", [[("⏹ Зупинити", self.cb("stop"))]])
        return out_list

    async def _logo_variant(self, path, kind, cfg, tpl, work, n):
        """Наше лого вже є у файлі. Шаблон не змінює масштаб кадру — лишаємо лого як є, друге не ставимо.
        Масштаб змінюється (лого збільшилось би) — старе домальовуємо фоном і ставимо лого розміру з шаблонів редакції."""
        from PIL import Image
        orig = cfg.get("src_path") or path
        if kind == "video":
            w, h = await self._probe_wh(orig)
        else:
            with Image.open(orig) as im:
                w, h = im.size
        W, H = C.tpl_size(tpl, w or 1080, h or 1920)
        k = 1.0 if C.FORMATS.get(tpl.get("fmt"), C.FORMATS["orig"])[2] is None else max(W / max(1, w), H / max(1, h))
        if abs(k - 1) <= 0.06:
            return orig, {**cfg, "has_logo": True, "src_path": orig}
        cache = self.__dict__.setdefault("_nologo", {})
        clean = cache.get(str(orig))
        if not clean or not Path(clean).exists():
            out = work / (f"nologo{n}" + (".mp4" if kind == "video" else ".jpg"))
            grp = [{"box": tuple(cfg["logo_box"]), "text": "GreenPost", "kind": "watermark", "a": 0.0, "b": 99999.0}]
            clean = str(await self.remove_texts(orig, kind, grp, out))
            cache[str(orig)] = clean
        return Path(clean), {**cfg, "has_logo": False, "src_path": orig}

    async def tpl_go(self, chat, preview=False, only=None):
        """📐 Той самий файл з тими самими текстами — в усіх обраних шаблонах; кілька — одним архівом. 👁 — кадр на шаблон."""
        import zipfile
        from .common import run
        from . import media as M
        d = self.cap_draft(chat)
        ids = [only] if only else self.cap_sel(chat)
        tps = [t for t in (self.tpl_get(chat, i) for i in ids) if t]
        title = "👁 Перегляд" if preview else "✅ Шаблони"
        status = await self._status(chat, None, f"{title}: отримую файл…", [[("⏹ Зупинити", self.cb("stop"))]])
        back = [[("📐 До шаблонів", self.cb("tpl")), ("✍️ До написів", self.cb("cap"))]]
        if only:
            back.insert(0, [("🧩 До елементів", self.cb("tel", only))])
        try:
            with tempfile.TemporaryDirectory(prefix="orion-tpl-") as work:
                work = Path(work)
                srcs = await self._cap_prepare(chat, d, work, status, title, first_only=preview, tps=tps)
                files = []
                for ti, t in enumerate(tps, 1):
                    for n, (path, kind, cfg) in enumerate(srcs, 1):
                        await self._status(chat, status, f"{title}: «{self._esc(t['name'])}» {ti}/{len(tps)}…", [[("⏹ Зупинити", self.cb("stop"))]])
                        tt = t
                        if t["id"] == "rep" and cfg.get("boxes_n"):  # інший файл допису — свої рамки старих написів
                            tt = C.replace_template(cfg["boxes_n"], cfg.get("orig") or {}, cfg.get("orig_bg") or {})
                        if cfg.get("has_logo"):
                            path, cfg = await self._logo_variant(path, kind, cfg, tt, work, n)
                        cfg2 = C.tpl_cfg(cfg, tt)
                        safe = "".join(ch if ch.isalnum() or ch in " -·+" else "_" for ch in t["name"])[:40].strip() or "шаблон"
                        suffix = f" · {n}" if len(srcs) > 1 else ""
                        if kind == "video" and not preview:
                            w, h = await self._probe_wh(path)
                            vf, (W, H) = C.tpl_video_filter(tt, w or 1080, h or 1920, cfg2.get("dur", "3"))
                            lay = work / f"l{ti}_{n}.png"
                            await asyncio.to_thread(C.layer_png, W, H, cfg2, lay)
                            out = work / f"{safe}{suffix}.mp4"
                            from .common import bar, ff_progress
                            total = float(await self._duration(path) or 0)

                            async def pct(frac, left, _t=t, _ti=ti):
                                left_s = f" · лишилось ≈{self.mmss(left)}" if left is not None else " · рахую час…"
                                await self._status(chat, status, f"{title}: «{self._esc(_t['name'])}» {_ti}/{len(tps)}\n"
                                                   f"{bar(frac)} {int(frac * 100)} %{left_s}", [[("⏹ Зупинити", self.cb("stop"))]])
                            await ff_progress([*M.FF, "-i", str(path), "-i", str(lay), "-filter_complex", vf, "-c:v", "libx264", "-preset", "veryfast",
                                               "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(out)], total, pct)
                        else:
                            src = path
                            if kind == "video":
                                src = work / f"f{n}.png"
                                if not src.exists():
                                    await run(*M.FF, "-ss", "0.5", "-i", str(path), "-frames:v", "1", str(src), timeout=120)
                            out = work / f"{safe}{suffix}.jpg"
                            out.write_bytes(await asyncio.to_thread(C.tpl_image, src.read_bytes(), cfg2, tt))
                        files.append((out, t["name"]))
                if preview:
                    if len(files) == 1:
                        await self.host.bot().send_photo(chat, files[0][0].read_bytes(), caption=f"👁 {files[0][1]}")
                    else:
                        await self.send_album(chat, [{"out": p, "cap": self._esc("👁 " + " · ".join(nm for _p, nm in files))[:900] if i == 0 else ""}
                                                     for i, (p, _nm) in enumerate(files)])
                elif len(files) == 1:
                    await self.send_media(chat, files[0][0], self._esc(f"📐 {files[0][1]}"))
                else:
                    pack = work / "GreenPost · шаблони.zip"
                    with zipfile.ZipFile(pack, "w", zipfile.ZIP_STORED) as z:
                        for p, _nm in files:
                            z.write(p, p.name)
                    await self.send_media(chat, pack, self._esc(f"📦 {len(files)} файл(и) в шаблонах: " + ", ".join(t["name"] for t in tps)))
            await self._status(chat, status, f"{title}: ✅ готово", back)
        except Exception as exc:  # noqa: BLE001
            log.info("templates failed", exc_info=True)
            msg = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
            await self._status(chat, status, f"{title}: ⚠️ не вдалося ({self._esc(msg[:200])})", back)
