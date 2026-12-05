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
import re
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


def parse_windows(text):
    """«0:03–0:10, 20-31, 1:05.5-1:10» → [(3.0, 10.0), (20.0, 31.0), (65.5, 70.0)]."""
    def sec(x):
        x = x.strip().replace(",", ".")
        if ":" in x:
            m, _c, s_ = x.rpartition(":")
            return int(m or 0) * 60 + float(s_)
        return float(x)
    out = []
    for part in re.split(r"[;,]\s*(?=\d)|\s+і\s+|\s+та\s+", text):
        m = re.fullmatch(r"\s*(\d+(?::\d+(?:[.,]\d+)?)?|\d+(?:[.,]\d+)?)\s*[-–—]\s*(\d+(?::\d+(?:[.,]\d+)?)?|\d+(?:[.,]\d+)?)\s*(?:с|сек)?\s*", part)
        if m:
            a, b = sec(m.group(1)), sec(m.group(2))
            if b > a:
                out.append((a, b))
    return out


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
        if d and d.get("rep") and d.get("rep_on", True) and (self.removal_groups(chat) or any(
                "found" not in e for e in d["rep"].get("els") or [])):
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
        st = self.found_state(chat)
        if d.get("found") is None:
            lines.append("\n🔎 <b>У кадрі:</b> шукаю написи, рамки, стрілки й знаки…")
        elif not st:
            lines.append("\n🔎 <b>У кадрі:</b> накладених написів і знаків не знайшов")
        else:
            mark = {"keep": "лишається", "edit": "✏️ змінено", "del": "🗑 прибрано"}
            lines.append("\n🔎 <b>У кадрі</b> (натисніть, щоб переписати, перемістити чи прибрати):")
            for i, g, stt in st:
                when = f" · {self.mmss(g.get('a', 0))}–{self.mmss(min(g.get('b', 0), 5999))}" if g.get("b", 0) < 99999 and g.get("b") else ""
                lines.append(f"{i + 1}. {T.KIND_ICON.get(g['kind'], '🔷')} «{esc((g['text'] or T.KINDS.get(g['kind'], ''))[:50])}»{when} — {mark[stt]}")
        lines.append("📐 Шаблони: " + (esc(", ".join(names)) if names else "ще не обрано"))
        rows = [[(f"✏️ {name}", self.cb("cpt", f)) for f, name in C.FIELDS.items()]]
        h = d.get("hints") or {}
        fill = [(f"🪄 {C.FIELDS[f]}: {h[f][:18]}", self.cb("cph", f)) for f in ("loc", "who") if h.get(f) and not d.get(f)]
        if fill:
            rows.append(fill)
        items = [(f"{i + 1}. {T.KIND_ICON.get(g['kind'], '🔷')} {(g['text'] or T.KINDS.get(g['kind'], ''))[:22]}"
                  + {"keep": "", "edit": " ✏️", "del": " 🗑"}[stt], self.cb("cpi", i)) for i, g, stt in st]
        rows += [items[j:j + 2] for j in range(0, len(items), 2)]
        if st:
            rows.append([("🧽 Прибрати все знайдене", self.cb("cpa")), ("💾 Зберегти очищене", self.cb("cps"))])
        rows.append([(f"📐 Шаблони · обрано {len(sel)}", self.cb("tpl")), ("🔎 Шукати знову", self.cb("cpf"))])
        rows.append([("👁 Перегляд", self.cb("tpv")), (f"✅ Зробити · {len(sel)}", self.cb("tpg"))])
        rows.append([("🗑 Очистити тексти", self.cb("cpx")), ("« Медіа", self.cb())])
        rows.append([(("🔔" if self.pref(chat, "cap_offer", True) else "🔕") + " Пропонувати для надісланих файлів", self.cb("capo"))])
        return "\n".join(lines), rows

    def clean_size_screen(self, chat):
        rows = [[(v[0], self.cb("cpz", k))] for k, v in C.FORMATS.items()]
        rows.append([("✏️ Свій розмір", self.cb("cpz", "own"))])
        rows.append([("« До написів", self.cb("cap"))])
        txt = ("💾 <b>У якому розмірі зберегти очищене?</b>\n" + "\n".join(f"{v[0]} — {v[1]}" for v in C.FORMATS.values())
               + "\n\nЗмінюється розмір самого полотна: кадр заповнює його повністю, без полів і заливки тлом. Накладень і лого не буде — лише прибране.")
        return txt, rows

    async def clean_size_text(self, chat, text):
        import re as _re
        m = _re.search(r"(\d{2,5})\s*[x×хX*]\s*(\d{2,5})", text or "")
        if not m:
            return "Не зрозумів розмір — напишіть, напр., 1080×1350", self.clean_size_screen(chat)
        W, H = int(m.group(1)), int(m.group(2))
        if not (64 <= W <= 4096 and 64 <= H <= 4096):
            return "Розмір — від 64 до 4096 пікселів", self.clean_size_screen(chat)
        if self.busy(chat):
            return "⏳ Ще виконую попереднє", None
        self._bg(chat, self.tpl_go(chat, clean_only=True, fmt="custom", size=[W - W % 2, H - H % 2]))
        return f"💾 Очищую в {W}×{H}…", None

    def found_gone_screen(self, chat, i):
        d = self.cap_draft(chat) or {}
        g = (d.get("found") or [None] * (i + 1))[i] if i < len(d.get("found") or []) else None
        if not g:
            return self.cap_screen(chat)
        return (f"🗑 <b>{T.KIND_ICON.get(g['kind'], '🔷')} «{self._esc(g['text'][:60])}»</b> буде прибрано з кадру.",
                [[("♻️ Повернути як було", self.cb("cpr", i))], [("« До написів", self.cb("cap"))]])

    def restore_found(self, chat, i):
        d = self.cap_draft(chat) or {}
        groups = d.get("found") or []
        if not 0 <= i < len(groups):
            return
        fresh = C.found_template(groups, d.get("orig"), d.get("orig_bg"),
                                 {k: e.get("img") for k, e in enumerate([])})
        rep = d.setdefault("rep", C.found_template([], {}, {}))
        old = next((e for e in rep.get("els") or [] if e.get("found") == i), None)
        new = next((e for e in fresh["els"] if e.get("found") == i), None)
        if new and new["t"] == "patch":
            new["img"] = str(self.dir / "capcache" / str(chat) / f"p{i}.png")
        els = [e for e in rep.get("els") or [] if e.get("found") != i]
        pos = sum(1 for e in els if e.get("found", -1) < i and "found" in e)
        els.insert(pos, new if new else old)
        rep["els"] = [e for e in els if e]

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
               f"✂️ Інші пропорції: полотно потрібного розміру, кадр заповнює його повністю — без полів і тла\n⏱ На відео: <b>{C.DURATIONS.get(str(t.get('dur', '3')))}</b>\n"
               "🧩 Елементи (від заднього плану до переднього): " + ", ".join(C.el_label(e) for e in t.get("els") or []))
        cb = lambda k, v: self.cb("tpx", tid, k, v)  # noqa: E731
        fmts = list(C.FORMATS.items())
        rows = [[(("✅ " if t.get("fmt") == k else "") + v[0], cb("fmt", k)) for k, v in fmts[i:i + 2]] for i in range(0, len(fmts), 2)]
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
        place = ("📍 Місце: де був старий" + (f", зсув {int(round(e.get('dx', 0) * 100)):+d} % / {int(round(e.get('dy', 0) * 100)):+d} %"
                                             if e.get("dx") or e.get("dy") else "")) if e.get("fit") else (
            f"📍 Місце: {int(round(e.get('x', 0.5) * 100))} % × {int(round(e.get('y', 0.5) * 100))} % "
            f"(прив'язка {'ліворуч' if e.get('ax') == 'l' else 'праворуч' if e.get('ax') == 'r' else 'по центру'})")
        desc = [f"🧩 <b>{C.el_label(e)}</b> — шар {i + 1} з {len(els)}", place, f"🔠 Розмір: {int(round(e.get('scale', 1) * 100))} %"]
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
        if "found" in e:  # знайдене в кадрі — головні дії першими
            rows.append(([("✏️ Переписати", cb("txt"))] if e["t"] == "text" else []) + [("🗑 Прибрати з кадру", cb("del"))])
            g = ((self.cap_draft(chat) or {}).get("found") or [{}] * (e["found"] + 1))[e["found"]] if e["found"] >= 0 else {}
            wins = g.get("wins")
            desc.append("⏱ Прибирати: " + (", ".join(f"{self.mmss(a)}–{self.mmss(b)}" for a, b in wins) if wins else "увесь час, поки видно")
                        + (f" · новий показувати {self.mmss(e['en'][0])}–{self.mmss(min(e['en'][1], 5999))}" if e.get("en") else ""))
            rows.append([("⏱ Коли прибирати", cb("rmw")), ("⏩ Коли показати новий", cb("enw"))])
            rows.append([("♻️ Як було", self.cb("cpr", e["found"])), ("👁 Перегляд", self.cb("tpv", tid))])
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
        if "found" in e:  # знайдений у кадрі
            desc.insert(1, "🔎 Знайдено в кадрі — " + ("✏️ змінено: старий прибирається, новий малюється" if e.get("dirty")
                                                      else "поки лишається як був (зміните — старий прибереться)"))
            rows.append([("« До написів", self.cb("cap"))])
            return "\n".join(desc), [r for r in rows if r]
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
        if a == "cpi":  # знайдений елемент: відкрити його налаштування (переписати, перемістити, прибрати)
            try:
                i = int(x)
            except ValueError:
                return None, self.cap_screen(chat)
            rep = d.get("rep") or {}
            j = next((k for k, e in enumerate(rep.get("els") or []) if e.get("found") == i), None)
            if j is None:  # прибраний — повертаємо
                return None, self.found_gone_screen(chat, i)
            return None, self.ee_screen(chat, "rep", j)
        if a == "cpr":  # ♻️ повернути знайдений елемент як було
            self.restore_found(chat, int(x) if x.isdigit() else -1)
            return "♻️ Як було", self.cap_screen(chat)
        if a == "cpa":  # 🧽 прибрати все знайдене
            rep = d.get("rep") or {}
            rep["els"] = [e for e in rep.get("els") or [] if "found" not in e]
            d["rep_on"] = True
            return "🧽 Усе знайдене буде прибрано", self.cap_screen(chat)
        if a == "cps":  # 💾 зберегти очищене — без накладань
            if not self.removal_groups(chat):
                return "Спершу оберіть, що прибрати (🗑 біля елемента або «🧽 Прибрати все знайдене»)", None
            if self.busy(chat):
                return "⏳ Ще виконую попереднє", None
            return None, self.clean_size_screen(chat)
        if a == "cpz":  # 💾 розмір очищеного: зі списку або свій
            if x == "own":
                self.ask(chat, "cpz", "")
                return None, ("✏️ Надішліть розмір у пікселях: ширина×висота, напр. <code>1080×1350</code> чи <code>1920x1080</code>.",
                              [[("✖️ Скасувати", self.cb("cps"))]])
            if x not in C.FORMATS:
                return None, self.clean_size_screen(chat)
            if self.busy(chat):
                return "⏳ Ще виконую попереднє", None
            self._bg(chat, self.tpl_go(chat, clean_only=True, fmt=x))
            return "💾 Очищую…", None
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
        """Відкрили редактор — одразу шукаємо все накладене в кадрі, щоб показати й дати змінити."""
        if not self.busy(chat):
            self._bg(chat, self.cap_find(chat))
        if mode == "t":
            return "🔎 Шукаю написи в кадрі…", self.tpl_screen(chat)
        return "🔎 Шукаю написи в кадрі…", self.cap_screen(chat)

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
            if op in ("rmw", "enw") and "found" in e:  # ⏱ коли саме прибирати старий / ⏩ коли показувати новий
                self.ask(chat, "cpw" if op == "rmw" else "cpe", f"{x}:{i}")
                ex = ("Напр. <code>0:03–0:10</code> або кілька: <code>0:00–0:05, 0:20–0:31</code>. «весь» — увесь час, поки видно; "
                      "«ніколи» — не прибирати.") if op == "rmw" else (
                      "Напр. <code>0:05–0:12</code> — показувати в ці секунди, або зсув: <code>+2</code> / <code>-1.5</code> секунди.")
                return None, (("⏱ <b>Коли прибирати старий напис?</b>\n" if op == "rmw" else "⏩ <b>Коли показувати новий?</b>\n") + ex,
                              [[("✖️ Скасувати", self.cb("ee", x, i, "open"))]])
            if "found" in e and op not in ("step", "txt"):
                e["dirty"] = True  # знайдений елемент змінено — старий приберемо, новий намалюємо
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
        if "found" in e:
            e["dirty"] = True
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
        if msg.video or (msg.document and str(getattr(file, "mime_type", "") or "").startswith("video/")):
            return  # 🎬 для відео — окрема панель усіх дій (vidpanel), написи там теж є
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
        """🔎 ШІ знаходить усе накладене в кадрі (написи, рамки, стрілки, знаки, емодзі) — кожен стає елементом «✏️ Зміни в кадрі»."""
        from PIL import Image
        from .common import run
        from . import media as M
        d = self.cap_draft(chat)
        status = await self._status(chat, None, "🔎 Шукаю все, що накладено в кадрі: написи, рамки, стрілки, знаки (ШІ дивиться кілька кадрів)…",
                                    [[("⏹ Зупинити", self.cb("stop"))]])
        try:
            keep = self.dir / "capcache" / str(chat)
            keep.mkdir(parents=True, exist_ok=True)
            for old in keep.glob("*.png"):
                old.unlink(missing_ok=True)
            with tempfile.TemporaryDirectory(prefix="orion-capf-") as work:
                work = Path(work)
                path, kind = (await self._cap_sources(chat, d, work, first_only=True))[0]
                groups, _dur = await self.find_texts(path, kind)
                orig, obg, patches = {}, {}, {}
                for i, g in enumerate(groups):
                    try:
                        img = path
                        if kind == "video":
                            img = work / f"g{i}.png"
                            await run(*M.FF, "-ss", str(g["a"] + 0.3), "-i", str(path), "-frames:v", "1", str(img), timeout=60)
                        im = Image.open(img).convert("RGB")
                        if g["kind"] == "shape":
                            W, H = im.size
                            x, y, w, h = g["box"]
                            pth = keep / f"p{i}.png"
                            im.crop((int(x * W), int(y * H), int((x + w) * W), int((y + h) * H))).save(pth)
                            patches[i] = str(pth)
                        else:
                            orig[str(i)] = list(T.sample_ink(im, g["box"]))
                            pill = T.pill_color(im, g["box"])
                            if pill:
                                obg[str(i)] = list(pill)
                    except Exception:  # noqa: BLE001
                        log.info("captions: елемент %s не розібрано", i, exc_info=True)
            d.update(found=groups, orig=orig, orig_bg=obg, rep=C.found_template(groups, orig, obg, patches), rep_on=True)
            for f, txt in T.found_hints(groups).items():
                d.setdefault("hints", {})[f] = txt
            t, rows = self.cap_screen(chat)
            await self._status(chat, status, t, rows)
        except Exception as exc:  # noqa: BLE001
            log.info("captions: пошук у кадрі", exc_info=True)
            await self._status(chat, status, f"🔎 Не вдалося знайти написи ({self._esc(type(exc).__name__)})", [[("✍️ До написів", self.cb("cap"))]])

    def found_state(self, chat):
        """Стан кожного знайденого елемента: keep / edit / del — і що прибирати з кадру."""
        d = self.cap_draft(chat) or {}
        rep = d.get("rep") or {}
        by = {e["found"]: e for e in rep.get("els") or [] if "found" in e}
        out = []
        for i, g in enumerate(d.get("found") or []):
            e = by.get(i)
            out.append((i, g, "del" if e is None else "edit" if e.get("dirty") else "keep"))
        return out

    def removal_groups(self, chat):
        """Що прибирати з кадру: кожен змінений/видалений напис — у його секунди або лише у вказані людиною (⏱)."""
        out = []
        for _i, g, st in self.found_state(chat):
            if st == "keep":
                continue
            wins = g.get("wins")
            if wins == []:  # «ніколи» — не прибирати (напр. лише пересунути новий у часі поверх)
                continue
            out += [{**g, "a": a, "b": b} for a, b in wins] if wins else [g]
        return out

    def time_windows_text(self, chat, kind, ref, text):
        """⏱/⏩ відповідь людини: проміжки «0:03–0:10, 0:20–0:31», «весь», «ніколи» або зсув «+2» → у знайдений елемент."""
        d = self.cap_draft(chat) or {}
        tid, _c, i = str(ref).partition(":")
        t = self.tpl_get(chat, tid)
        els = (t or {}).get("els") or []
        if not i.isdigit() or int(i) >= len(els) or "found" not in els[int(i)]:
            return "Елемент уже змінився — відкрийте його ще раз", self.cap_screen(chat)
        e = els[int(i)]
        g = (d.get("found") or [])[e["found"]]
        raw = text.strip().lower()
        if kind == "cpe" and re.fullmatch(r"[+-]\s*\d+(?:[.,]\d+)?", raw):
            sh = float(raw.replace(" ", "").replace(",", "."))
            a, b = e.get("en") or [g.get("a", 0.0), g.get("b", 99999.0)]
            e["en"], e["dirty"] = [max(0.0, a + sh), max(0.5, b + sh)], True
            return f"⏩ Зсунуто на {sh:+g} с", self.ee_screen(chat, tid, int(i))
        if raw in ("весь", "все", "увесь", "всі"):
            wins = None
        elif kind == "cpw" and raw in ("ніколи", "ні", "не прибирати", "нічого"):
            wins = []
        else:
            wins = parse_windows(raw)
            if not wins:
                return "Не зрозумів час — приклад: 0:03–0:10, 0:20–0:31", None
        if kind == "cpw":
            g["wins"] = wins
            e["dirty"] = True
        else:
            e["en"] = list(wins[0]) if wins else None
            e["dirty"] = True
            if not e["en"]:
                e.pop("en", None)
        return "⏱ Збережено", self.ee_screen(chat, tid, int(i))

    async def _cap_prepare(self, chat, d, work, status, title, first_only=False, tps=()):
        """Файли для накладання -> [(шлях, вид, cfg)].
        🧽 чужі тексти прибрано (якщо ввімкнено). Якщо в джерелі вже є наше лого GreenPost — його не чіпаємо (не прибираємо,
        не переносимо, не змінюємо) і другого не ставимо: шаблон накладає решту елементів. ШІ лише знаходить лого."""
        srcs = await self._cap_sources(chat, d, work, first_only=first_only)
        adds_logo = any(e.get("t") == "logo" for t in tps for e in (t.get("els") or []))
        out_list = []
        for n, (path, kind) in enumerate(srcs, 1):
            groups, cfg = [], d
            if n == 1:  # 🔎 знайдене в кадрі: прибираємо змінене й видалене (незмінене лишається як було)
                groups = self.removal_groups(chat)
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
        k = 1.0 if C._canvas(tpl) is None else max(W / max(1, w), H / max(1, h))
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

    async def tpl_go(self, chat, preview=False, only=None, clean_only=False, fmt="orig", size=None):
        """📐 Той самий файл з тими самими текстами — в усіх обраних шаблонах; кілька — одним архівом. 👁 — кадр на шаблон.
        clean_only — 💾 лише очищений файл (без накладань) у вибраному розмірі."""
        import zipfile
        from .common import run
        from . import media as M
        d = self.cap_draft(chat)
        if clean_only:
            tps = [{"id": "clean", "name": "Очищене", "fmt": fmt, "fit": "crop", "els": [], "size": size}]
        else:
            ids = [only] if only else self.cap_sel(chat)
            tps = [t for t in (self.tpl_get(chat, i) for i in ids) if t]
        title = "👁 Перегляд" if preview else ("💾 Очищене" if clean_only else "✅ Шаблони")
        status = await self._status(chat, None, f"{title}: отримую файл…", [[("⏹ Зупинити", self.cb("stop"))]])
        from .common import PROGRESS, bar as _bar

        async def _prog(frac, left):  # 📊 будь-яка інша обробка (підготовка файлу тощо)
            await self._status(chat, status, f"{title}: обробляю…\n{_bar(frac)} {int(frac * 100)} %"
                               + (f" · лишилось ≈{self.mmss(left)}" if left is not None else " · рахую час…"), [[("⏹ Зупинити", self.cb("stop"))]])
        PROGRESS.set(_prog)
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
                        if t["id"] == "rep" and n > 1:  # зміни в кадрі — лише для першого файлу допису
                            tt = {**t, "els": []}
                        if cfg.get("has_logo"):
                            path, cfg = await self._logo_variant(path, kind, cfg, tt, work, n)
                        cfg2 = C.tpl_cfg(cfg, tt)
                        safe = "".join(ch if ch.isalnum() or ch in " -·+" else "_" for ch in t["name"])[:40].strip(" _") or "шаблон"
                        suffix = f" · {n}" if len(srcs) > 1 else ""
                        if kind == "video" and not preview:
                            w, h = await self._probe_wh(path)
                            wins = C.windows(cfg2)  # кожен проміжок часу — свій шар (знайдені в кадрі — у свої секунди)
                            vf, (W, H), last = C.tpl_video_filter_multi(tt, w or 1080, h or 1920, wins)
                            lays = []
                            for wi, win in enumerate(wins, 1):
                                lay = work / f"l{ti}_{n}_{wi}.png"
                                await asyncio.to_thread(lambda _l=lay, _w=win: C.layer(W, H, cfg2, window=_w).save(_l))
                                lays += ["-i", str(lay)]
                            out = work / f"{safe}{suffix}.mp4"
                            from .common import bar, ff_progress
                            total = float(await self._duration(path) or 0)

                            async def pct(frac, left, _t=t, _ti=ti):
                                left_s = f" · лишилось ≈{self.mmss(left)}" if left is not None else " · рахую час…"
                                await self._status(chat, status, f"{title}: «{self._esc(_t['name'])}» {_ti}/{len(tps)}\n"
                                                   f"{bar(frac)} {int(frac * 100)} %{left_s}", [[("⏹ Зупинити", self.cb("stop"))]])
                            await ff_progress([*M.FF, "-i", str(path), *lays, "-filter_complex", vf, "-map", f"[{last}]", "-map", "0:a?",
                                               "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "copy",
                                               "-movflags", "+faststart", str(out)], total, pct)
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
