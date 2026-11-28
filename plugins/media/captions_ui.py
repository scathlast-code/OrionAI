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

log = logging.getLogger(__name__)

STYLE_KEYS = ("pos", "size", "color", "logo", "dur")
VIDEO_EXT = (".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi")


class CaptionUI:
    """Міксин для плагіна «Медіа»."""

    # ---------------------------------------------------------------- стан
    def cap_style(self, chat):
        st = self.pref(chat, "cap_style", None) or {}
        return {"pos": {**C.DEFAULT_POS, **(st.get("pos") or {})}, "size": dict(st.get("size") or {}),
                "color": {**C.DEFAULT_COLOR, **(st.get("color") or {})}, "logo": st.get("logo", True), "dur": st.get("dur", "3")}

    def cap_save_style(self, chat, d):
        self.set_pref(chat, "cap_style", {k: d[k] for k in STYLE_KEYS})

    def cap_draft(self, chat):
        return self.__dict__.setdefault("_capd", {}).get(chat)

    def cap_new(self, chat, src, hints=None):
        d = {"src": src, "head": "", "loc": "", "who": "", "hints": hints or {}, **self.cap_style(chat)}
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
            st = f"{C.pos_label(d['pos'][f])} · {C.SIZES.get(d['size'].get(f) or 'm')[0]} · {C.COLORS[d['color'][f]][0]}"
            lines.append(f"{name}: {val(f)}\n   <i>{esc(st)}</i>")
        lines.append(f"🏷 Лого по центру: {'так' if d['logo'] else 'ні'}")
        lines.append(f"⏱ На відео: {C.DURATIONS.get(str(d['dur']), 'перші 3 с')}")
        rows = [[(f"✏️ {name}", self.cb("cpt", f)) for f, name in C.FIELDS.items()],
                [(f"🎨 {name.split(' ', 1)[1]}", self.cb("cps", f)) for f, name in C.FIELDS.items()]]
        h = d.get("hints") or {}
        fill = [(f"🪄 {C.FIELDS[f]}: {h[f][:18]}", self.cb("cph", f)) for f in ("loc", "who") if h.get(f) and not d.get(f)]
        if fill:
            rows.append(fill)
        rows.append([(f"🏷 Лого: {'так' if d['logo'] else 'ні'}", self.cb("cpl")),
                     (f"⏱ {C.DURATIONS.get(str(d['dur']), 'перші 3 с')}", self.cb("cpd"))])
        rows.append([("👁 Перегляд", self.cb("cpv")), ("✅ Накласти", self.cb("cpg"))])
        rows.append([("🗑 Очистити тексти", self.cb("cpx")), ("« Медіа", self.cb())])
        return "\n".join(lines), rows

    def cap_style_screen(self, chat, f):
        d = self.cap_draft(chat)
        if not d or f not in C.FIELDS:
            return self.cap_screen(chat)
        cur_p, cur_s, cur_c = d["pos"][f], d["size"].get(f) or "m", d["color"][f]
        t = (f"🎨 <b>{C.FIELDS[f]}</b> — де, якого розміру й кольору\n\n"
             f"📍 Місце на кадрі: <b>{self._esc(C.pos_label(cur_p))}</b>\n🔠 Розмір: <b>{C.SIZES[cur_s][0]}</b>\n"
             f"🎨 Колір{' плашки' if f == 'loc' else ''}: <b>{C.COLORS[cur_c][0]}</b>\n\n"
             "Стрілки — місце на кадрі: перший ряд — угорі, другий — вище центру, третій — нижче центру, четвертий — унизу; "
             "ліва колонка — ліворуч, середня — по центру, права — праворуч.\n<i>Вибір запам'ятовується для наступних написів.</i>")
        arrows = {"tl": "↖", "tc": "⬆", "tr": "↗", "ul": "◤", "uc": "▲", "ur": "◥", "ll": "◣", "lc": "▼", "lr": "◢", "bl": "↙", "bc": "⬇", "br": "↘"}
        rows = [[(("✅ " if cur_p == r + c else "") + arrows[r + c], self.cb("cpp", f, r + c)) for c in C.COLS] for r in C.ROWS]
        sizes = list(C.SIZES.items())
        for i in (0, 2):
            rows.append([(("✅ " if cur_s == k else "") + "🔠 " + v[0].replace("як у GreenPost", "звичайний"), self.cb("cpz", f, k))
                         for k, v in sizes[i:i + 2]])
        cols = list(C.COLORS)
        for i in range(0, len(cols), 3):
            rows.append([(("✅" if cur_c == k else "") + C.COLOR_BTN[k], self.cb("cpc", f, k)) for k in cols[i:i + 3]])
        rows.append([("« До написів", self.cb("cap"))])
        return t, rows

    # ---------------------------------------------------------------- маршрути
    async def cap_route(self, chat, a, x, y):
        if a == "capf":  # власний файл
            self.armed[chat] = "cap"
            return None, ("✍️ <b>Надішліть фото чи відео</b>, на яке накласти написи (краще документом, щоб Telegram не стискав).",
                          [[("✖️ Скасувати", self.cb("unarm"))]])
        if a == "capj":
            job = self.job_by(chat, x)
            if not job:
                return self.revive(chat, x)
            self.cap_from_job(chat, job)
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
        if a == "cpp" and x in C.FIELDS and y[:1] in C.ROWS and y[1:2] in C.COLS:
            d["pos"][x] = y
        elif a == "cpz" and x in C.FIELDS and y in C.SIZES:
            d["size"][x] = y
        elif a == "cpc" and x in C.FIELDS and y in C.COLORS:
            d["color"][x] = y
        if a in ("cpp", "cpz", "cpc"):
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
            if not (d.get("head") or d.get("loc") or d.get("who") or d.get("logo")):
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

    async def _cap_video(self, d, path, out):
        from .common import run
        from . import media as M
        w, h = await self._probe_wh(path)
        lay = out.with_suffix(".png")
        await asyncio.to_thread(C.layer_png, w or 1080, h or 1920, d, lay)
        await run(*M.FF, "-i", str(path), "-i", str(lay), "-filter_complex", C.video_filter(d["dur"]), "-c:v", "libx264", "-preset", "veryfast",
                  "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(out), timeout=1800)
        return out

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
                srcs = await self._cap_sources(chat, d, work, first_only=preview)
                if preview:
                    path, kind = srcs[0]
                    if kind == "video":
                        frame = work / "frame.png"
                        await run(*M.FF, "-ss", "0.5", "-i", str(path), "-frames:v", "1", str(frame), timeout=120)
                        path = frame
                    data = await asyncio.to_thread(C.on_image, path.read_bytes(), d)
                    await self.host.bot().send_photo(chat, data, caption="👁 Так виглядатимуть написи (кадр із початку).")
                    await self._status(chat, status, f"{title}: ✅ надіслано", back)
                    return
                album = []
                for n, (path, kind) in enumerate(srcs, 1):
                    await self._status(chat, status, f"{title}: накладаю {n}/{len(srcs)}…", [[("⏹ Зупинити", self.cb("stop"))]])
                    if kind == "video":
                        out = await self._cap_video(d, path, work / f"{path.stem[:40]} · GreenPost.mp4")
                    else:
                        out = work / f"{path.stem[:40]} · GreenPost.jpg"
                        out.write_bytes(await asyncio.to_thread(C.on_image, path.read_bytes(), d))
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
