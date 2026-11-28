"""✍️ Редактор написів: меню, де людина сама пише, що й куди накласти, а бот накладає у стилі GreenPost.

Джерело — скачаний допис (кнопка «✍️ Написи» під файлами) або власне фото чи відео (Медіа → «✍️ Написи на своє фото чи відео»).
Тексти — для конкретного файлу; розташування, розмір, колір, лого й тривалість — запам'ятовуються як ваш стиль.
"""
from __future__ import annotations

import asyncio
import logging
import tempfile
from pathlib import Path

from . import captions as C
from . import textremove as T

log = logging.getLogger(__name__)

VIDEO_EXT = (".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi")


class CaptionUI(T.TextRemover):
    """Міксин для плагіна «Медіа»."""

    # ---------------------------------------------------------------- стан
    def cap_style(self, chat):
        saved = self.pref(chat, "cap_style2", None) or {}
        st = {f: {**C.DEFAULT[f], **((saved.get("st") or {}).get(f) or {})} for f in C.FIELDS}
        return {"st": st, "logo": saved.get("logo", True), "dur": saved.get("dur", "3")}

    def cap_save_style(self, chat, d):
        st = {}
        for f, v in d["st"].items():  # «на місці старого» і «як був» — лише для цього файлу
            v = dict(v)
            if v.get("pos") == "old":
                v["pos"], v["off"] = C.DEFAULT[f]["pos"], [0, 0]
            if v.get("color") == "orig":
                v["color"] = C.DEFAULT[f]["color"]
            if v.get("bg") == "orig_bg":
                v["bg"] = C.DEFAULT[f]["bg"]
            st[f] = v
        self.set_pref(chat, "cap_style2", {"st": st, "logo": d["logo"], "dur": d["dur"]})

    def cap_draft(self, chat):
        return self.__dict__.setdefault("_capd", {}).get(chat)

    def cap_new(self, chat, src, hints=None):
        d = {"src": src, "head": "", "loc": "", "who": "", "hints": hints or {}, "clean": False, "found": None, **self.cap_style(chat)}
        self.__dict__.setdefault("_capd", {})[chat] = d
        return d

    def cap_from_job(self, chat, job):
        from . import media as M
        info = job.items[0].info if job.items else {}
        hints = {"loc": M.geotag(info) or "", "who": (M.author(info)[0] or "").lstrip("@")}
        return self.cap_new(chat, ("job", job.token), hints)

    # ---------------------------------------------------------------- екрани
    def cap_screen(self, chat):
        d = self.cap_draft(chat)
        if not d:
            return "✍️ Редактор написів закрито — відкрийте його кнопкою «✍️ Написи» під файлом.", [[("« Медіа", self.cb())]]
        esc = self._esc

        def val(f):
            v = d.get(f) or ""
            return f"«{esc(v.replace(chr(10), ' / '))}»" if v else "—"
        lines = ["✍️ <b>Написи на фото й відео</b>",
                 "<blockquote>Напишіть тексти — я накладу їх у стилі GreenPost разом із лого по центру. Порожнє поле не додається. "
                 "Новий рядок у заголовку — так, як ви його напишете. На відео написи тримаються стільки, скільки виберете нижче.</blockquote>"]
        for f, name in C.FIELDS.items():
            v = d["st"][f]
            st = (f"{C.pos_label(v['pos'])} · {int(round(v['scale'] * 100))} % · {C.color_name(v['color'])}"
                  + (f" · підкладка {C.color_name(v['bg'])}" if v.get("bg") else " · без підкладки") + (" · курсив" if v.get("italic") else ""))
            lines.append(f"{name}: {val(f)}\n   <i>{esc(st)}</i>")
        if d.get("found") is not None:
            fl = [f"{T.KINDS.get(g['kind'], 'напис')} «{esc(g['text'][:40])}»" for g in d["found"]]
            lines.append("🔎 У кадрі: " + ("; ".join(fl) if fl else "чужих написів не знайшов"))
        lines.append(f"🧽 Чужі тексти: {'прибрати (ШІ шукає, ffmpeg прибирає)' if d.get('clean') else 'залишити'}")
        lines.append(f"🏷 Лого по центру: {'так' if d['logo'] else 'ні'}")
        lines.append(f"⏱ На відео: {C.DURATIONS.get(str(d['dur']), 'перші 3 с')}")
        rows = [[(f"✏️ {name}", self.cb("cpt", f)) for f, name in C.FIELDS.items()],
                [(f"🎨 {name.split(' ', 1)[1]}", self.cb("cps", f)) for f, name in C.FIELDS.items()]]
        h = d.get("hints") or {}
        fill = [(f"🪄 {C.FIELDS[f]}: {h[f][:18]}", self.cb("cph", f)) for f in ("loc", "who") if h.get(f) and not d.get(f)]
        if fill:
            rows.append(fill)
        rows.append([(f"🧽 Чужі тексти: {'прибрати' if d.get('clean') else 'лишити'}", self.cb("cpk")),
                     ("🔎 Знайти в кадрі", self.cb("cpf"))])
        rows.append([(f"🏷 Лого: {'так' if d['logo'] else 'ні'}", self.cb("cpl")),
                     (f"⏱ {C.DURATIONS.get(str(d['dur']), 'перші 3 с')}", self.cb("cpd"))])
        rows.append([("👁 Перегляд", self.cb("cpv")), ("✅ Накласти", self.cb("cpg"))])
        nsel = len(self.cap_sel(chat))
        rows.append([(f"📐 Шаблони соцмереж · обрано {nsel}", self.cb("tpl"))])
        rows.append([("🗑 Очистити тексти", self.cb("cpx")), ("« Медіа", self.cb())])
        rows.append([(("🔔" if self.pref(chat, "cap_offer", True) else "🔕") + " Пропонувати для надісланих файлів", self.cb("capo"))])
        return "\n".join(lines), rows

    def cap_style_screen(self, chat, f):
        d = self.cap_draft(chat)
        if not d or f not in C.FIELDS:
            return self.cap_screen(chat)
        v = d["st"][f]
        has_box = bool((d.get("boxes") or {}).get(f))
        off = v.get("off") or [0, 0]
        t = (f"🎨 <b>{C.FIELDS[f]}</b> — налаштуйте, як вам треба\n\n"
             f"📍 Місце: <b>{self._esc(C.pos_label(v['pos']))}</b>"
             + (f" · зсув {int(round(off[0] * 100)):+d} % / {int(round(off[1] * 100)):+d} %" if any(off) else "") +
             f"\n🔠 Розмір: <b>{int(round(v['scale'] * 100))} %</b> (100 % — як на зразках GreenPost)"
             f"\n🎨 Колір тексту: <b>{C.color_name(v['color'])}</b>"
             f"\n▭ Підкладка: <b>{C.color_name(v['bg']) if v.get('bg') else 'без підкладки'}</b>"
             f"\n𝘐 Курсив: <b>{'так' if v.get('italic') else 'ні'}</b> · шрифт завжди Lora жирний\n\n"
             "Стрілки місця: ряди — угорі / вище центру / нижче центру / унизу; колонки — ліворуч / по центру / праворуч. "
             "«Зсув» посуває напис на 2 % кадру. Кольори — фірмові GreenPost.\n<i>Вибір запам'ятовується для наступних написів.</i>")
        cb = lambda k, val: self.cb("cpe", f, k, val)  # noqa: E731
        arrows = {"tl": "↖", "tc": "⬆", "tr": "↗", "ul": "◤", "uc": "▲", "ur": "◥", "ll": "◣", "lc": "▼", "lr": "◢", "bl": "↙", "bc": "⬇", "br": "↘"}
        rows = []
        if has_box:
            rows.append([(("✅ " if v["pos"] == "old" else "") + "📌 На місці старого", cb("pos", "old"))])
        rows += [[(("✅ " if v["pos"] == r + c else "") + arrows[r + c], cb("pos", r + c)) for c in C.COLS] for r in C.ROWS]
        rows.append([("⬅ зсув", cb("mv", "l")), ("➡ зсув", cb("mv", "r")), ("⬆ зсув", cb("mv", "u")), ("⬇ зсув", cb("mv", "d"))])
        if any(off):
            rows.append([("⟲ Без зсуву", cb("mv", "0"))])
        rows.append([("🔠 менше", cb("sz", "-")), (f"{int(round(v['scale'] * 100))} %", cb("sz", "1")), ("🔠 більше", cb("sz", "+"))])
        tcol = [(("✅" if v["color"] == k else "") + C.COLOR_BTN[k], cb("col", k)) for k in C.COLORS]
        if (d.get("orig") or {}).get(f):
            tcol.append((("✅" if v["color"] == "orig" else "") + "🎨 як був", cb("col", "orig")))
        rows += [tcol[i:i + 2] for i in range(0, len(tcol), 2)]
        bgs = [(("✅ " if not v.get("bg") else "") + "▭ без підкладки", cb("bg", "-"))]
        bgs += [(("✅" if v.get("bg") == k else "") + "▭ " + C.COLOR_BTN[k], cb("bg", k)) for k in C.COLORS]
        if (d.get("orig_bg") or {}).get(f):
            bgs.append((("✅" if v.get("bg") == "orig_bg" else "") + "▭ як була", cb("bg", "orig_bg")))
        rows += [bgs[i:i + 2] for i in range(0, len(bgs), 2)]
        rows.append([(("✅ " if v.get("italic") else "") + "𝘐 Курсив", cb("it", "1")), ("👁 Перегляд", self.cb("cpv"))])
        rows.append([("« До написів", self.cb("cap"))])
        return t, rows

    # ---------------------------------------------------------------- 📐 шаблони
    def cap_tpls(self, chat):
        tp = self.pref(chat, "cap_tpls", None)
        if tp is None:
            tp = [{**t, "st": {f: dict(C.DEFAULT[f]) for f in C.FIELDS}, "logo": True, "dur": "3"} for t in C.DEFAULT_TEMPLATES]
        return tp

    def cap_tpls_save(self, chat, tp):
        self.set_pref(chat, "cap_tpls", tp)

    def cap_sel(self, chat):
        ids = {t["id"] for t in self.cap_tpls(chat)}
        return [i for i in (self.pref(chat, "cap_sel", None) or []) if i in ids]

    @staticmethod
    def _clean_st(st):
        out = {}
        for f, v in (st or {}).items():
            v = dict(v)
            if v.get("pos") == "old":
                v["pos"], v["off"] = C.DEFAULT[f]["pos"], [0, 0]
            if v.get("color") == "orig":
                v["color"] = C.DEFAULT[f]["color"]
            if v.get("bg") == "orig_bg":
                v["bg"] = C.DEFAULT[f]["bg"]
            out[f] = v
        return out

    def tpl_screen(self, chat):
        tp, sel = self.cap_tpls(chat), self.cap_sel(chat)
        lines = ["📐 <b>Шаблони під соцмережі</b>",
                 "<blockquote>Шаблон — це розмір кадру й вигляд написів і лого під певну соцмережу. Позначте потрібні — бот зробить "
                 "той самий файл з тими самими текстами одразу в усіх обраних шаблонах і надішле одним архівом.</blockquote>"]
        for t in tp:
            fm = C.FORMATS.get(t.get("fmt"), C.FORMATS["orig"])
            lines.append(f"{'✅' if t['id'] in sel else '☐'} <b>{self._esc(t['name'])}</b> — {fm[0]}, {C.FITS.get(t.get('fit', 'blur'), '')}")
        rows = [[(("✅ " if t["id"] in sel else "☐ ") + t["name"][:30], self.cb("tps", t["id"]))] for t in tp]
        rows.append([("➕ Новий шаблон", self.cb("tpn")), ("✏️ Налаштувати", self.cb("tpm"))])
        if sel:
            rows.append([("👁 Перегляд у шаблонах", self.cb("tpv")), (f"📦 Зробити · {len(sel)}", self.cb("tpg"))])
        rows.append([("♻️ Стандартні шаблони", self.cb("tpr")), ("« До написів", self.cb("cap"))])
        return "\n".join(lines), rows

    def tpl_manage_screen(self, chat):
        tp = self.cap_tpls(chat)
        rows = [[(f"✏️ {t['name'][:30]}", self.cb("tpe", t["id"]))] for t in tp]
        rows.append([("« Шаблони", self.cb("tpl"))])
        return "✏️ <b>Який шаблон налаштувати?</b>", rows

    def tpl_edit_screen(self, chat, tid):
        t = next((t for t in self.cap_tpls(chat) if t["id"] == tid), None)
        if not t:
            return self.tpl_screen(chat)
        fm = C.FORMATS.get(t.get("fmt"), C.FORMATS["orig"])
        st = t.get("st") or {}
        sty = "; ".join(f"{C.FIELDS[f].split(' ', 1)[1]} — {C.pos_label(v.get('pos'))}, {int(round(v.get('scale', 1) * 100))} %, "
                        f"{C.color_name(v.get('color'))}" + (f", підкладка {C.color_name(v.get('bg'))}" if v.get("bg") else "")
                        for f, v in st.items())
        txt = (f"✏️ <b>Шаблон «{self._esc(t['name'])}»</b>\n\n📐 Розмір: <b>{fm[0]}</b> — {fm[1]}\n"
               f"🖼 Якщо пропорції інші: <b>{C.FITS.get(t.get('fit', 'blur'))}</b>\n"
               f"🏷 Лого: <b>{'так' if t.get('logo', True) else 'ні'}</b> · ⏱ {C.DURATIONS.get(str(t.get('dur', '3')))}\n"
               f"🎨 Написи: {self._esc(sty)}\n\n"
               "<i>Щоб змінити вигляд написів: налаштуйте їх у редакторі (🎨) і натисніть «🎨 Взяти стиль із редактора».</i>")
        cb = lambda k, v: self.cb("tpx", tid, k, v)  # noqa: E731
        rows = [[(("✅ " if t.get("fmt") == k else "") + v[0], cb("fmt", k)) for k, v in list(C.FORMATS.items())[i:i + 2]] for i in (0, 2)]
        rows.append([(("✅ " if t.get("fit", "blur") == k else "") + {"blur": "🌫 розмите тло", "crop": "✂️ обрізати", "pad": "⬛ поля"}[k],
                      cb("fit", k)) for k in C.FITS])
        rows.append([(f"🏷 Лого: {'так' if t.get('logo', True) else 'ні'}", cb("logo", "1")),
                     (f"⏱ {C.DURATIONS.get(str(t.get('dur', '3')))}", cb("dur", "1"))])
        rows.append([("🎨 Взяти стиль із редактора", cb("st", "1")), ("✏️ Назва", cb("name", "1"))])
        rows.append([("🗑 Видалити шаблон", cb("del", "1")), ("« Шаблони", self.cb("tpl"))])
        return txt, rows

    async def tpl_route(self, chat, a, x, rest):
        d = self.cap_draft(chat)
        tp = self.cap_tpls(chat)
        if a == "tpl":
            return None, self.tpl_screen(chat)
        if a == "tpm":
            return None, self.tpl_manage_screen(chat)
        if a == "tps":
            sel = self.cap_sel(chat)
            sel = [i for i in sel if i != x] if x in sel else sel + [x]
            self.set_pref(chat, "cap_sel", sel)
            return None, self.tpl_screen(chat)
        if a == "tpr":
            self.set_pref(chat, "cap_tpls", None)
            self.set_pref(chat, "cap_sel", [])
            return "♻️ Повернуто стандартні", self.tpl_screen(chat)
        if a == "tpn":
            n = 1 + max([int(t["id"][1:]) for t in tp if t["id"][1:].isdigit()] or [0])
            st = self._clean_st(d["st"]) if d else {f: dict(C.DEFAULT[f]) for f in C.FIELDS}
            tp.append({"id": f"t{n}", "name": f"Мій шаблон {n}", "fmt": "story", "fit": "blur", "st": st,
                       "logo": d["logo"] if d else True, "dur": d["dur"] if d else "3"})
            self.cap_tpls_save(chat, tp)
            return "➕ Створено з поточного стилю", self.tpl_edit_screen(chat, f"t{n}")
        if a == "tpe":
            return None, self.tpl_edit_screen(chat, x)
        if a == "tpx":
            t = next((t for t in tp if t["id"] == x), None)
            if not t:
                return "Шаблону вже немає", self.tpl_screen(chat)
            k, v = (rest.split(":", 1) + [""])[:2]
            if k == "fmt" and v in C.FORMATS:
                t["fmt"] = v
            elif k == "fit" and v in C.FITS:
                t["fit"] = v
            elif k == "logo":
                t["logo"] = not t.get("logo", True)
            elif k == "dur":
                keys = list(C.DURATIONS)
                cur = str(t.get("dur", "3"))
                t["dur"] = keys[(keys.index(cur) + 1) % len(keys)] if cur in keys else "3"
            elif k == "st":
                if not d:
                    return "Спершу відкрийте редактор написів", None
                t["st"], t["logo"], t["dur"] = self._clean_st(d["st"]), d["logo"], d["dur"]
            elif k == "name":
                self.ask(chat, "tpn", x)
                return None, ("✏️ Надішліть назву шаблону, напр. <code>Reels GreenPost</code>.", [[("✖️ Скасувати", self.cb("tpe", x))]])
            elif k == "del":
                tp = [u for u in tp if u["id"] != x]
                self.cap_tpls_save(chat, tp)
                return "🗑 Видалено", self.tpl_screen(chat)
            self.cap_tpls_save(chat, tp)
            return "✅", self.tpl_edit_screen(chat, x)
        if a in ("tpg", "tpv"):
            if not d:
                return "Спершу відкрийте редактор написів", None
            if not self.cap_sel(chat):
                return "Позначте хоч один шаблон", None
            if self.busy(chat):
                return "⏳ Ще виконую попереднє", None
            self._bg(chat, self.tpl_go(chat, preview=(a == "tpv")))
            return ("👁 Готую перегляд" if a == "tpv" else "📦 Роблю в шаблонах"), None
        return None, self.tpl_screen(chat)

    async def tpl_name(self, chat, tid, text):
        tp = self.cap_tpls(chat)
        for t in tp:
            if t["id"] == tid and (text or "").strip():
                t["name"] = text.strip()[:40]
        self.cap_tpls_save(chat, tp)
        return "✏️ Назву змінено", self.tpl_edit_screen(chat, tid)

    # ---------------------------------------------------------------- маршрути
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
            d = self.cap_new(chat, ("file",) + tuple(src))
            if rest == "c":
                d["clean"], d["logo"] = True, False
                if not self.busy(chat):
                    self._bg(chat, self.cap_find(chat))
                return "🔎 Шукаю написи в кадрі…", self.cap_screen(chat)
            if rest == "t":
                return None, self.tpl_screen(chat)
            return None, self.cap_screen(chat)
        if a in ("tpl", "tpm", "tps", "tpr", "tpn", "tpe", "tpx", "tpg", "tpv"):
            return await self.tpl_route(chat, a, x, rest)
        if a in ("capj", "capt"):
            job = self.job_by(chat, x)
            if not job:
                return self.revive(chat, x)
            d = self.cap_from_job(chat, job)
            if a == "capt":  # 🧽 прибрати чи замінити тексти — одразу шукаємо написи
                d["clean"], d["logo"] = True, False
                if not self.busy(chat):
                    self._bg(chat, self.cap_find(chat))
                return "🔎 Шукаю написи в кадрі…", self.cap_screen(chat)
            return None, self.cap_screen(chat)
        d = self.cap_draft(chat)
        if not d:
            return "Редактор закрито", self.cap_screen(chat)
        if a == "cap":
            return None, self.cap_screen(chat)
        if a == "cpt" and x in C.FIELDS:
            self.ask(chat, "cpt", x)
            ex = {"head": "Напр.: <code>Канадець знайшов гавкаючого котика</code>. Новий рядок — з нового рядка.",
                  "loc": "Напр.: <code>Ванкувер</code>", "who": "Напр.: <code>Sean Butler</code>"}[x]
            return None, (f"✏️ <b>{C.FIELDS[x]}</b> — надішліть текст.\n{ex}\n«-» — прибрати.", [[("✖️ Скасувати", self.cb("cap"))]])
        if a == "cps":
            return None, self.cap_style_screen(chat, x)
        if a == "cph" and x in ("loc", "who"):
            d[x] = (d.get("hints") or {}).get(x, "")
            return "🪄 Підставлено", self.cap_screen(chat)
        if a == "cpe" and x in C.FIELDS:  # 🎨 налаштування напису
            v = d["st"][x]
            k, val = (y or ":").split(":", 1) if ":" in (y or "") else (y, "")
            if k == "pos" and (val == "old" and (d.get("boxes") or {}).get(x) or val[:1] in C.ROWS and val[1:2] in C.COLS):
                v["pos"], v["off"] = val, [0, 0]
            elif k == "mv":
                o = list(v.get("off") or [0, 0])
                if val == "0":
                    o = [0, 0]
                else:
                    dx, dy = {"l": (-0.02, 0), "r": (0.02, 0), "u": (0, -0.02), "d": (0, 0.02)}.get(val, (0, 0))
                    o = [round(max(-0.5, min(0.5, o[0] + dx)), 3), round(max(-0.5, min(0.5, o[1] + dy)), 3)]
                v["off"] = o
            elif k == "sz":
                sc = 1.0 if val == "1" else v["scale"] + (0.1 if val == "+" else -0.1)
                v["scale"] = round(max(C.SCALE_MIN, min(C.SCALE_MAX, sc)), 2)
            elif k == "col" and (val in C.COLORS or val == "orig" and (d.get("orig") or {}).get(x)):
                v["color"] = val
            elif k == "bg" and (val in C.COLORS or val == "-" or val == "orig_bg" and (d.get("orig_bg") or {}).get(x)):
                v["bg"] = "" if val == "-" else val
            elif k == "it":
                v["italic"] = not v.get("italic")
            self.cap_save_style(chat, d)
            return "✅", self.cap_style_screen(chat, x)
        if a == "cpl":
            d["logo"] = not d["logo"]
            self.cap_save_style(chat, d)
            return None, self.cap_screen(chat)
        if a == "cpd":
            keys = list(C.DURATIONS)
            d["dur"] = keys[(keys.index(str(d["dur"])) + 1) % len(keys)] if str(d["dur"]) in keys else "3"
            self.cap_save_style(chat, d)
            return f"⏱ {C.DURATIONS[d['dur']]}", self.cap_screen(chat)
        if a == "cpx":
            d.update(head="", loc="", who="")
            return "🗑 Очищено", self.cap_screen(chat)
        if a in ("cpv", "cpg"):
            if not (d.get("head") or d.get("loc") or d.get("who") or d.get("logo") or d.get("clean")):
                return "Спершу напишіть хоч один текст", None
            if self.busy(chat):
                return "⏳ Ще виконую попереднє", None
            self._bg(chat, self.cap_go(chat, preview=(a == "cpv")))
            return ("👁 Готую перегляд" if a == "cpv" else "✍️ Накладаю"), None
        return None, self.cap_screen(chat)

    async def cap_text(self, chat, field, text):
        d = self.cap_draft(chat)
        if not d:
            return "Редактор закрито", self.cap_screen(chat)
        text = (text or "").strip()
        d[field] = "" if text in ("-", "—") else text[:300]
        return "✍️ Записано", self.cap_screen(chat)

    async def cap_offer(self, msg, file, name):
        """Людина надіслала своє фото чи відео — пропонуємо написи й шаблони (вимикається в налаштуваннях редактора)."""
        import secrets
        from .common import safe_name
        chat = msg.chat_id
        if not self.pref(chat, "cap_offer", True) or self.armed.get(chat):
            return
        kind = "video" if (msg.video or msg.animation or str(getattr(file, "mime_type", "") or "").startswith("video/")) else "photo"
        tok = secrets.token_hex(4)
        self.__dict__.setdefault("_capu", {})[tok] = (file.file_id, safe_name(name), getattr(file, "file_size", 0) or 0, msg.message_id, kind)
        rows = [[("✍️ Написи й лого", self.cb("capu", tok)), ("📐 У шаблонах", self.cb("capu", tok, "t"))],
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

    # ---------------------------------------------------------------- робота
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
            obg = d.get("orig_bg") or {}
            for f in boxes:  # за замовчуванням — тією ж і в тому ж місці; змінити — 🎨
                v = d["st"][f]
                v["pos"], v["off"] = "old", [0, 0]
                if orig.get(f):
                    v["color"] = "orig"
                v["bg"] = "orig_bg" if obg.get(f) else ""
            t, rows = self.cap_screen(chat)
            await self._status(chat, status, t, rows)
        except Exception as exc:  # noqa: BLE001
            log.info("captions: пошук написів", exc_info=True)
            await self._status(chat, status, f"🔎 Не вдалося знайти написи ({self._esc(type(exc).__name__)})", [[("✍️ До написів", self.cb("cap"))]])

    async def _cap_video(self, d, path, out):
        from .common import run
        from . import media as M
        w, h = await self._probe_wh(path)
        lay = out.with_suffix(".png")
        await asyncio.to_thread(C.layer_png, w or 1080, h or 1920, d, lay)
        await run(*M.FF, "-i", str(path), "-i", str(lay), "-filter_complex", C.video_filter(d["dur"]), "-c:v", "libx264", "-preset", "veryfast",
                  "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(out), timeout=1800)
        return out

    async def _cap_prepare(self, chat, d, work, status, title, first_only=False):
        """Файли для накладання (+ 🧽 чужі тексти прибрано, якщо треба) -> [(шлях, вид, cfg)]."""
        srcs = await self._cap_sources(chat, d, work, first_only=first_only)
        if not d.get("clean"):  # 🧽 ШІ лише знаходить написи, прибирає звичайний ffmpeg
            return [(p, k, d) for p, k in srcs]
        cleaned = []
        for n, (path, kind) in enumerate(srcs, 1):
            await self._status(chat, status, f"{title}: прибираю чужі тексти {n}/{len(srcs)}…", [[("⏹ Зупинити", self.cb("stop"))]])
            if n == 1 and d.get("found") is not None:
                groups, cfg = d["found"], d
            else:
                groups, boxes, orig = await self._cap_analyse(path, kind, work)
                obg = {f: orig.pop(f + "_bg") for f in list(C.FIELDS) if f + "_bg" in orig}
                cfg = {**d, "boxes": boxes or d.get("boxes") or {}, "orig": {**(d.get("orig") or {}), **orig},
                       "orig_bg": {**(d.get("orig_bg") or {}), **obg}}
            out = work / (f"clean{n}" + (".mp4" if kind == "video" else ".jpg"))
            cleaned.append((await self.remove_texts(path, kind, groups, out), kind, cfg))
        return cleaned

    async def tpl_go(self, chat, preview=False):
        """📐 Той самий файл з тими самими текстами — в усіх обраних шаблонах; результат — один архів."""
        import zipfile
        from .common import run
        from . import media as M
        d = self.cap_draft(chat)
        tps = [t for t in self.cap_tpls(chat) if t["id"] in self.cap_sel(chat)]
        title = "👁 Шаблони" if preview else "📦 Шаблони"
        status = await self._status(chat, None, f"{title}: отримую файл…", [[("⏹ Зупинити", self.cb("stop"))]])
        back = [[("📐 До шаблонів", self.cb("tpl")), ("✍️ До написів", self.cb("cap"))]]
        try:
            with tempfile.TemporaryDirectory(prefix="orion-tpl-") as work:
                work = Path(work)
                srcs = await self._cap_prepare(chat, d, work, status, title, first_only=preview)
                files = []
                for ti, t in enumerate(tps, 1):
                    for n, (path, kind, cfg) in enumerate(srcs, 1):
                        await self._status(chat, status, f"{title}: «{self._esc(t['name'])}» {ti}/{len(tps)}…", [[("⏹ Зупинити", self.cb("stop"))]])
                        cfg2 = C.tpl_cfg(cfg, t)
                        safe = "".join(ch if ch.isalnum() or ch in " -·" else "_" for ch in t["name"])[:40].strip()
                        suffix = f" · {n}" if len(srcs) > 1 else ""
                        if kind == "video" and not preview:
                            w, h = await self._probe_wh(path)
                            vf, (W, H) = C.tpl_video_filter(t, w or 1080, h or 1920, cfg2.get("dur", "3"))
                            lay = work / f"l{ti}_{n}.png"
                            await asyncio.to_thread(C.layer_png, W, H, cfg2, lay)
                            out = work / f"{safe}{suffix}.mp4"
                            await run(*M.FF, "-i", str(path), "-i", str(lay), "-filter_complex", vf, "-c:v", "libx264", "-preset", "veryfast",
                                      "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(out), timeout=1800)
                        else:
                            src = path
                            if kind == "video":
                                src = work / f"f{n}.png"
                                if not src.exists():
                                    await run(*M.FF, "-ss", "0.5", "-i", str(path), "-frames:v", "1", str(src), timeout=120)
                            out = work / f"{safe}{suffix}.jpg"
                            out.write_bytes(await asyncio.to_thread(C.tpl_image, src.read_bytes(), cfg2, t))
                        files.append((out, t["name"]))
                if preview:
                    album = [{"out": p, "cap": self._esc("👁 " + " · ".join(nm for _p, nm in files))[:900] if i == 0 else ""}
                             for i, (p, _nm) in enumerate(files)]
                    await self.send_album(chat, album)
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

    async def cap_go(self, chat, preview=False):
        from .common import run
        from . import media as M
        d = self.cap_draft(chat)
        title = "👁 Перегляд" if preview else "✍️ Написи"
        status = await self._status(chat, None, f"{title}: отримую файл…", [[("⏹ Зупинити", self.cb("stop"))]])
        back = [[("✍️ До написів", self.cb("cap")), ("« Медіа", self.cb())]]
        try:
            with tempfile.TemporaryDirectory(prefix="orion-cap-") as work:
                work = Path(work)
                srcs3 = await self._cap_prepare(chat, d, work, status, title, first_only=preview)
                if preview:
                    path, kind, d = srcs3[0]
                    if kind == "video":
                        frame = work / "frame.png"
                        await run(*M.FF, "-ss", "0.5", "-i", str(path), "-frames:v", "1", str(frame), timeout=120)
                        path = frame
                    data = await asyncio.to_thread(C.on_image, path.read_bytes(), d)
                    await self.host.bot().send_photo(chat, data, caption="👁 Так виглядатимуть написи (кадр із початку).")
                    await self._status(chat, status, f"{title}: ✅ надіслано", back)
                    return
                album = []
                for n, (path, kind, cfg) in enumerate(srcs3, 1):
                    await self._status(chat, status, f"{title}: накладаю {n}/{len(srcs3)}…", [[("⏹ Зупинити", self.cb("stop"))]])
                    if kind == "video":
                        out = await self._cap_video(cfg, path, work / f"{n} · GreenPost.mp4")
                    else:
                        out = work / f"{n} · GreenPost.jpg"
                        out.write_bytes(await asyncio.to_thread(C.on_image, path.read_bytes(), cfg))
                    album.append({"out": out, "cap": self._esc("✍️ З написами GreenPost") if n == 1 else ""})
                if len(album) == 1:
                    await self.send_media(chat, album[0]["out"], album[0]["cap"])
                else:
                    await self.send_album(chat, album)
            await self._status(chat, status, f"{title}: ✅ готово", back)
        except Exception as exc:  # noqa: BLE001
            log.info("captions failed", exc_info=True)
            msg = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
            await self._status(chat, status, f"{title}: ⚠️ не вдалося ({self._esc(msg[:200])})", back)
