"""🎬 Зробити відео з фото (і музики) та 🖼 аватарки й обкладинки GreenPost для соцмереж — без ШІ, лише Pillow і ffmpeg.

Відео: фото (2–30) + за бажанням аудіо → слайдшоу 9:16 / 1:1 / 16:9 з плавними переходами.
Аватарки: звичайна чи новорічна основа → квадрати під Facebook, X, TikTok, Tumblr.
Обкладинки: свій фон + плашка з гаслом і лого GreenPost; плашку, текст і лого можна пересувати або прибирати.
Розташування за замовчуванням — там, де аватарка й кнопки соцмережі її не перекривають.
"""
from __future__ import annotations

import asyncio
import io
import logging
import os
import tempfile
import zipfile
from pathlib import Path

from plugins import esc

log = logging.getLogger("orion.plugins.media.maker")

ASSETS = Path(__file__).parent / "assets"
FONT = Path(__file__).parent.parent / "newsroom" / "brand" / "Lora-Bold.ttf"

FRAME_TITLES = {"916b": "📱 9:16 · розмите тло", "916c": "✂️ 9:16 · обрізка", "11": "⬛ 1:1", "169": "🖥 16:9"}  # ✂️ Монтаж: формат кадру
VFMT = {"916": ("📱 9:16", 1080, 1920), "11": ("⬛ 1:1", 1080, 1080), "169": ("🖥 16:9", 1920, 1080)}
AVATARS = {"fb": ("📘 Facebook", 720), "x": ("✖️ X", 400), "tt": ("🎵 TikTok", 720), "tb": ("📓 Tumblr", 512)}
# обкладинки: розмір і «небезпечні» зони (частки), де їх закривають аватарка й кнопки; позиція плашки за замовчуванням
COVERS = {
    "fb": {"name": "📘 Facebook", "size": (1640, 624), "pos": ("r", "m"),
           "busy": [(0.38, 0.62, 0.62, 1.0), (0.0, 0.6, 0.25, 1.0), (0.0, 0.0, 0.15, 0.15), (0.8, 0.0, 1.0, 0.15)],
           "why": "аватарка — по центру знизу (телефон) і зліва знизу (комп'ютер), кнопки — вгорі"},
    "x": {"name": "✖️ X", "size": (1500, 500), "pos": ("r", "b"),
          "busy": [(0.0, 0.55, 0.25, 1.0), (0.0, 0.0, 0.12, 0.3), (0.82, 0.0, 1.0, 0.3)],
          "why": "аватарка — зліва знизу, кнопки «назад» і пошук — у верхніх кутах"},
    "tb": {"name": "📓 Tumblr", "size": (3000, 1055), "pos": ("r", "m"),
           "busy": [(0.38, 0.55, 0.62, 1.0), (0.0, 0.0, 1.0, 0.18)],
           "why": "аватарка — по центру знизу, меню й кнопки — смугою вгорі"},
}
HPOS = {"l": 0.06, "c": 0.5, "r": 0.94}
VPOS = {"t": 0.3, "m": 0.5, "b": 0.72}
ARROWS = [("↖", "l", "t"), ("⬆", "c", "t"), ("↗", "r", "t"), ("⬅", "l", "m"), ("⏺", "c", "m"), ("➡", "r", "m"),
          ("↙", "l", "b"), ("⬇", "c", "b"), ("↘", "r", "b")]
DEFAULT_TEXT = "Зберігайте спокій — читайте перевірене"


def _font(size):
    from PIL import ImageFont
    try:
        return ImageFont.truetype(str(FONT), size)
    except OSError:
        return ImageFont.load_default()


def make_avatar(variant, px):
    """Основа (коло з лого) → квадрат px×px; білі поля навколо, щоб коло соцмережі не обрізало лого."""
    from PIL import Image
    src = Image.open(ASSETS / ("avatar_newyear.jpg" if variant == "ny" else "avatar_base.jpg")).convert("RGB")
    side = int(max(src.size) * 1.04)
    sq = Image.new("RGB", (side, side), (255, 255, 255))
    sq.paste(src, ((side - src.width) // 2, (side - src.height) // 2))
    out = io.BytesIO()
    sq.resize((px, px), Image.LANCZOS).save(out, "PNG")
    return out.getvalue()


def _wrap(draw, text, font, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=font) <= width or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def make_cover(net, bg_bytes, st):
    """Обкладинка: фон «на весь розмір» + плашка з гаслом і лого. st: text, pos{net:(h,v)}, plate, txt, logo."""
    from PIL import Image, ImageDraw, ImageFilter
    cfg = COVERS[net]
    W, H = cfg["size"]
    if bg_bytes:
        bg = Image.open(io.BytesIO(bg_bytes)).convert("RGB")
        k = max(W / bg.width, H / bg.height)
        bg = bg.resize((int(bg.width * k) + 1, int(bg.height * k) + 1), Image.LANCZOS)
        bg = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2, (bg.width - W) // 2 + W, (bg.height - H) // 2 + H))
    else:
        bg = Image.new("RGB", (W, H), (226, 240, 228))
    canvas = bg.convert("RGBA")
    if not (st.get("plate", 1) or st.get("txt", 1) or st.get("logo", 1)):
        out = io.BytesIO()
        canvas.convert("RGB").save(out, "JPEG", quality=92)
        return out.getvalue(), False
    pw = int(W * {"fb": 0.32, "x": 0.32, "tb": 0.30}.get(net, 0.34))
    pad = int(pw * 0.07)
    draw0 = ImageDraw.Draw(canvas)
    font = _font(max(18, int(pw * 0.062)))
    lines = _wrap(draw0, (st.get("text") or DEFAULT_TEXT).upper(), font, pw - 2 * pad) if st.get("txt", 1) else []
    lh = int(font.size * 1.22)
    wm = Image.open(ASSETS / "wordmark.png").convert("RGBA") if st.get("logo", 1) else None
    if wm:
        ww = int(pw * 0.5)
        wm = wm.resize((ww, int(wm.height * ww / wm.width)), Image.LANCZOS)
    ph = pad * 2 + len(lines) * lh + (int(pad * 0.6) if lines and wm else 0) + (wm.height if wm else 0)
    h, v = (st.get("pos") or {}).get(net) or cfg["pos"]
    cx, cy = HPOS[h] * W, VPOS[v] * H
    x0 = int(min(max(cx - pw / 2 if h == "c" else (cx - pw if h == "r" else cx), 0), W - pw))
    y0 = int(min(max(cy - ph / 2, int(H * 0.04)), H - ph - int(H * 0.04)))
    # колір тексту — за яскравістю фону під плашкою: на світлому — темно-зелений, на темному — білий (як у прикладах GreenPost)
    from PIL import ImageStat
    lum = sum(ImageStat.Stat(bg.crop((x0, y0, x0 + pw, y0 + ph)).convert("L")).mean) if bg else 200
    light = lum > 150
    txt_fill, sh_fill = ((38, 104, 70, 255), (255, 255, 255, 160)) if light else ((255, 255, 255, 255), (20, 60, 40, 150))
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    if st.get("plate", 1):
        r = int(min(pw, ph) * 0.08)
        d.rounded_rectangle((x0, y0, x0 + pw, y0 + ph), r, fill=(196, 226, 200, 150), outline=(150, 196, 168, 230), width=max(2, W // 600))
    y = y0 + pad
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ds = ImageDraw.Draw(shadow)
    for ln in lines:
        tw = d.textlength(ln, font=font)
        tx = x0 + (pw - tw) / 2
        ds.text((tx + 2, y + 2), ln, font=font, fill=sh_fill)
        d.text((tx, y), ln, font=font, fill=txt_fill)
        y += lh
    canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(2)))
    canvas.alpha_composite(layer)
    if wm:
        y += int(pad * 0.6) if lines else 0
        canvas.alpha_composite(wm, (x0 + (pw - wm.width) // 2, y))
    out = io.BytesIO()
    canvas.convert("RGB").save(out, "JPEG", quality=92)
    return out.getvalue(), _overlap(cfg, (x0 / W, y0 / H, (x0 + pw) / W, (y0 + ph) / H))


def _overlap(cfg, box):
    """Чи заходить плашка в зону, яку закривають аватарка й кнопки."""
    x0, y0, x1, y1 = box
    for a, b, c, e in cfg["busy"]:
        if x0 < c and x1 > a and y0 < e and y1 > b:
            return True
    return False


async def build_video(photos, audio, fmt, sec):
    """Фото (+ аудіо) → mp4: кожне фото sec секунд, заповнює кадр, плавні переходи; аудіо — під довжину відео."""
    _n, W, H = VFMT[fmt]
    tmp = Path(tempfile.mkdtemp(prefix="mkv_"))
    args = ["ffmpeg", "-y", "-loglevel", "error"]
    for i, b in enumerate(photos):
        p = tmp / f"{i}.jpg"
        p.write_bytes(b)
        args += ["-loop", "1", "-t", str(sec), "-i", str(p)]
    if audio:
        ap = tmp / "a.bin"
        ap.write_bytes(audio)
        args += ["-i", str(ap)]
    f = sec - 0.4
    parts = [f"[{i}:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps=30,format=yuv420p,"
             f"fade=t=in:st=0:d=0.4,fade=t=out:st={f}:d=0.4[v{i}]" for i in range(len(photos))]
    total = sec * len(photos)
    fc = ";".join(parts) + ";" + "".join(f"[v{i}]" for i in range(len(photos))) + f"concat=n={len(photos)}:v=1:a=0[v]"
    out = tmp / "video.mp4"
    args += ["-filter_complex", fc, "-map", "[v]"]
    if audio:
        args += ["-map", f"{len(photos)}:a", "-af", f"afade=t=out:st={max(0, total - 1.5)}:d=1.5", "-c:a", "aac", "-b:a", "160k"]
    args += ["-t", str(total), "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-movflags", "+faststart", str(out)]
    proc = await asyncio.create_subprocess_exec(*args, stderr=asyncio.subprocess.PIPE)
    _o, err = await proc.communicate()
    if proc.returncode != 0 or not out.exists():
        raise RuntimeError((err or b"").decode("utf-8", "ignore")[-300:] or "ffmpeg не зміг зібрати відео")
    return out.read_bytes()


class MakerUI:
    """Мікс до плагіна Медіа: 🎬 відео з фото, 🖼 аватарки й обкладинки GreenPost."""

    def mk_state(self, chat):
        if not hasattr(self, "_mk"):
            self._mk = {}
        return self._mk.setdefault(chat, {"photos": [], "audio": None, "fmt": "916", "sec": 3})

    def cov_state(self, chat):
        if not hasattr(self, "_cov"):
            self._cov = {}
        return self._cov.setdefault(chat, {"bg": None, "text": "", "pos": {}, "plate": 1, "txt": 1, "logo": 1, "net": "fb"})

    # ---------------------------------------------------------------- 🎬 відео
    def mkv_screen(self, chat):
        s = self.mk_state(chat)
        self.armed[chat] = "mkv"
        t = ("🎬 <b>Зробити відео</b>\n\nНадішліть сюди 2–30 фото (можна альбомом) і, за бажанням, аудіо — музику чи голос. "
             "Потім натисніть «🎬 Зібрати відео».\n\n"
             f"📸 Фото: <b>{len(s['photos'])}</b> · 🎵 Аудіо: <b>{'є' if s['audio'] else 'немає'}</b>\n"
             f"Формат: {VFMT[s['fmt']][0]} · {s['sec']} с на фото · тривалість ≈ {len(s['photos']) * s['sec']} с")
        rows = [[(("● " if s["fmt"] == k else "") + v[0], self.cb("mkv", "f", k)) for k, v in VFMT.items()],
                [(("● " if s["sec"] == n else "") + f"{n} с", self.cb("mkv", "s", n)) for n in (2, 3, 5, 8)]]
        if len(s["photos"]) >= 2:
            rows.append([("🎬 Зібрати відео", self.cb("mkv", "go"))])
        rows.append([("🧹 Почати заново", self.cb("mkv", "clr")), ("« Слайдшоу", "m:gen:video")])
        return t, rows

    async def mkv_file(self, msg):
        """Фото чи аудіо, поки збираємо відео. True — забрали."""
        chat = msg.chat_id
        s = self.mk_state(chat)
        f = None
        if msg.photo:
            f = msg.photo[-1]
            kind = "photo"
        elif msg.document and (msg.document.mime_type or "").startswith("image/"):
            f, kind = msg.document, "photo"
        elif msg.audio or msg.voice or (msg.document and (msg.document.mime_type or "").startswith("audio/")):
            f, kind = (msg.audio or msg.voice or msg.document), "audio"
        if not f:
            return False
        if (getattr(f, "file_size", 0) or 0) > 20 * 1024 * 1024:
            await msg.reply_text("Файл більший за 20 МБ — бот такий не прийме. Стисніть або надішліть менший.")
            return True
        data = bytes(await (await f.get_file()).download_as_bytearray())
        if kind == "photo":
            if len(s["photos"]) >= 30:
                await msg.reply_text("Вже 30 фото — це максимум.")
                return True
            s["photos"].append(data)
        else:
            s["audio"] = data
        if kind == "audio" or len(s["photos"]) in (1, 2) or len(s["photos"]) % 5 == 0:
            t, rows = self.mkv_screen(chat)
            await msg.reply_text(t, parse_mode="HTML", reply_markup=self.host.extra["kb"](rows))
        return True

    async def mkv_route(self, chat, x, y):
        s = self.mk_state(chat)
        if x == "f" and y in VFMT:
            s["fmt"] = y
        elif x == "s" and str(y).isdigit():
            s["sec"] = int(y)
        elif x == "clr":
            s.update(photos=[], audio=None)
        elif x == "go":
            if len(s["photos"]) < 2:
                return "Потрібно хоча б 2 фото", self.mkv_screen(chat)
            self.armed.pop(chat, None)
            photos, audio, fmt, sec = list(s["photos"]), s["audio"], s["fmt"], s["sec"]

            async def job():
                try:
                    data = await build_video(photos, audio, fmt, sec)
                    await self.host.bot().send_video(chat, io.BytesIO(data), filename="greenpost-video.mp4", supports_streaming=True,
                                                     caption=f"🎬 Готово: {len(photos)} фото · {len(photos) * sec} с · {VFMT[fmt][0]}")
                except Exception as exc:  # noqa: BLE001
                    log.exception("mkv")
                    await self.host.notify(chat, f"⚠️ Не вдалося зібрати відео: {esc(str(exc)[:200])}")
            asyncio.get_running_loop().create_task(job())
            return "🎬 Збираю…", ("🎬 Збираю відео — надішлю окремим повідомленням (зазвичай до хвилини).", [[("🎬 Ще одне відео", self.cb("mkv", "clr"))], [("« Медіа", self.cb())]])
        return None, self.mkv_screen(chat)

    # ---------------------------------------------------------------- 🖼 аватарки й обкладинки
    def brand_screen(self, chat):
        t = ("🖼 <b>Аватарки й обкладинки GreenPost</b>\n\nБез ШІ — з вашого лого. Аватарки — під Facebook, X, TikTok і Tumblr. "
             "Обкладинки — ваш фон + плашка з гаслом і лого; плашку, текст і лого можна пересувати або прибирати. "
             "Розміщення за замовчуванням — там, де аватарка й кнопки соцмережі не закривають напис. Доопрацювати можна в Canva.")
        rows = [[("👤 Аватарки", self.cb("brand", "av", "base")), ("🎄 Новорічні аватарки", self.cb("brand", "av", "ny"))],
                [("🖼 Обкладинки", self.cb("cov"))], [("« Медіа", self.cb())]]
        return t, rows

    async def brand_route(self, chat, x, y):
        if x != "av":  # «🖼 Аватарки й обкладинки» розділено: старі кнопки ведуть до аватарок
            return None, self.av_screen(chat)
        if x == "av":
            variant = "ny" if y == "ny" else "base"
            bot = self.host.bot()
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                for k, (name, px) in AVATARS.items():
                    z.writestr(f"greenpost-avatar-{k}-{px}.png", make_avatar(variant, px))
            await bot.send_photo(chat, io.BytesIO(make_avatar(variant, 720)), caption="👤 Аватарка GreenPost" + (" · новорічна" if variant == "ny" else ""))
            await bot.send_document(chat, io.BytesIO(buf.getvalue()), filename=f"greenpost-avatars-{variant}.zip",
                                    caption="📦 Файли: Facebook 720×720 · X 400×400 · TikTok 720×720 · Tumblr 512×512 (PNG, без стиснення)")
            return "👤 Надіслав", self.brand_screen(chat)
        return None, self.brand_screen(chat)

    def cov_screen(self, chat, note=""):
        s = self.cov_state(chat)
        if not s["text"]:
            try:
                saved = (self.host.extra.get("slogans_saved") or (lambda c: []))(chat)
            except Exception:  # noqa: BLE001
                saved = []
            s["text"] = (saved or [DEFAULT_TEXT])[0]
        net = s["net"]
        cfg = COVERS[net]
        h, v = s["pos"].get(net) or cfg["pos"]
        self.armed[chat] = "covbg"
        t = (f"🖼 <b>Обкладинка · {cfg['name']}</b> {cfg['size'][0]}×{cfg['size'][1]}\n\n"
             f"Фон: <b>{'ваше фото' if s['bg'] else 'не надіслано — надішліть фото сюди'}</b>\n"
             f"Гасло: «{esc(s['text'])}»\n"
             f"Тут не закриває: {cfg['why']}." + (f"\n\n{note}" if note else ""))
        grid = [(("●" if (hh, vv) == (h, v) else a), self.cb("cov", "p", hh + vv)) for a, hh, vv in ARROWS]
        rows = [[(("● " if net == k else "") + c["name"], self.cb("cov", "n", k)) for k, c in COVERS.items()],
                grid[0:3], grid[3:6], grid[6:9],
                [(("✅" if s["plate"] else "⬜") + " Плашка", self.cb("cov", "t", "plate")), (("✅" if s["txt"] else "⬜") + " Текст", self.cb("cov", "t", "txt")),
                 (("✅" if s["logo"] else "⬜") + " Лого", self.cb("cov", "t", "logo"))],
                [("✏️ Гасло", self.cb("cov", "e")), ("👁 Показати", self.cb("cov", "v"))],
                [("🎨 Згенерувати фон", self.cb("cov", "gen")), ("✍️ Редагувати: текст і лого", self.cb("cov", "ed"))],
                [("📦 Файли для всіх мереж", self.cb("cov", "all")), ("🎨 Перенести в Canva", self.cb("cov", "canva"))],
                [("« Створити", "m:hub:cr")]]
        return t, rows

    async def cov_file(self, msg):
        f = msg.photo[-1] if msg.photo else (msg.document if msg.document and (msg.document.mime_type or "").startswith("image/") else None)
        if not f:
            return False
        s = self.cov_state(msg.chat_id)
        s["bg"] = bytes(await (await f.get_file()).download_as_bytearray())
        await self.cov_send(msg.chat_id)
        return True

    async def cov_send(self, chat, note=""):
        s = self.cov_state(chat)
        img, warn = make_cover(s["net"], s["bg"], s)
        t, rows = self.cov_screen(chat, ("⚠️ Плашка частково заходить туди, де її може закрити аватарка чи кнопки." if warn else note))
        await self.host.bot().send_photo(chat, io.BytesIO(img), caption=t[:1024], parse_mode="HTML", reply_markup=self.host.extra["kb"](rows))

    async def cov_route(self, chat, x, y):
        s = self.cov_state(chat)
        if x == "n" and y in COVERS:
            s["net"] = y
        elif x == "p" and len(y) == 2:
            s["pos"][s["net"]] = (y[0], y[1])
        elif x == "t" and y in ("plate", "txt", "logo"):
            s[y] = 0 if s[y] else 1
        elif x == "e":
            self.ask(chat, "covtxt", None)
            return None, ("✏️ Напишіть гасло для обкладинки (1–2 рядки). Ідеї — у 📋 Контент-план → 💬 Гасла.", [[("« Обкладинка", self.cb("cov"))]])
        elif x == "gen":
            self.ask(chat, "covgen", None)
            return None, ("🎨 Опишіть фон обкладинки (напр. «зимовий ліс на світанку», «поле соняшників»). "
                          "Бот згенерує його у фірмових кольорах, а плашку з гаслом і лого накладе поверх.", [[("« Обкладинка", self.cb("cov"))]])
        elif x in ("ed", "canva"):
            img, _w = make_cover(s["net"], s["bg"], s)
            if x == "canva":
                return await self.to_canva(chat, img, f"greenpost-cover-{s['net']}.jpg"), None
            m = await self.host.bot().send_photo(chat, io.BytesIO(img), caption="✍️ Обкладинка — у редактор")
            ph = m.photo[-1]
            self.cap_new(chat, ("file", ph.file_id, "cover.jpg", ph.file_size or 0, m.message_id, "photo"))
            return None, self.cap_screen(chat)
        elif x == "all":
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                for k, c in COVERS.items():
                    img, _w = make_cover(k, s["bg"], s)
                    z.writestr(f"greenpost-cover-{k}-{c['size'][0]}x{c['size'][1]}.jpg", img)
            await self.host.bot().send_document(chat, io.BytesIO(buf.getvalue()), filename="greenpost-covers.zip",
                                                caption="📦 Обкладинки: Facebook 1640×624 · X 1500×500 · Tumblr 3000×1055")
            return "📦 Надіслав", None
        if x in ("n", "p", "t", "v"):
            await self.cov_send(chat)
            return None, None
        return None, self.cov_screen(chat)


# ---------------------------------------------------------------- ✂️ монтаж: різати, зшивати, музика, звук, колажі
LAYOUTS = {"21": (2, 1), "12": (1, 2), "22": (2, 2), "31": (3, 1), "13": (1, 3), "33": (3, 3)}


async def _ff(*args, timeout=600):
    proc = await asyncio.create_subprocess_exec("ffmpeg", "-y", "-loglevel", "error", *args, stderr=asyncio.subprocess.PIPE)
    try:
        _o, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise RuntimeError("ffmpeg працював задовго — спробуйте коротші файли")
    if proc.returncode in (-9, 137):  # процес убито — найчастіше бракує оперативної пам'яті сервера
        raise RuntimeError("серверу забракло оперативної пам'яті для такого великого відео (на безкоштовному тарифі Railway — 0,5 ГБ). "
                           "Спробуйте менше відео чи коротший шматок, «Підряд» замість «Сітки» або тариф Hobby")
    if proc.returncode != 0:
        raise RuntimeError((err or b"").decode("utf-8", "ignore")[-300:] or "ffmpeg не впорався")


def _mem_room():
    """(межа, вільно) оперативної пам'яті сервера в байтах; None — межі немає чи не відомо."""
    for cur, mx in (("/sys/fs/cgroup/memory.current", "/sys/fs/cgroup/memory.max"),
                    ("/sys/fs/cgroup/memory/memory.usage_in_bytes", "/sys/fs/cgroup/memory/memory.limit_in_bytes")):
        try:
            lim = open(mx).read().strip()
            if not lim.isdigit() or int(lim) >= 1 << 50:
                return None
            return int(lim), int(lim) - int(open(cur).read().strip())
        except OSError:
            continue
    return None


async def _wh(path):
    proc = await asyncio.create_subprocess_exec("ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                                                "-of", "csv=p=0", str(path), stdout=asyncio.subprocess.PIPE)
    out, _e = await proc.communicate()
    try:
        w, h = out.decode().strip().split(",")[:2]
        return int(w), int(h)
    except ValueError:
        return 0, 0


async def mem_warning(paths, out_wh, parallel=1):
    """⚠️ Лише справді великі завдання: приблизна пам'ять ffmpeg (кадри, що декодуються одночасно, + кодування результату)
    більша за вільну пам'ять сервера (на Free — 0,5 ГБ на все). Межі немає (Hobby тощо) — мовчимо."""
    room = _mem_room()
    if not room:
        return ""
    lim, free = room
    sizes = sorted([await _wh(p) for p in paths], key=lambda x: -x[0] * x[1])[:max(1, parallel)]
    need = sum(w * h * 1.5 * 16 for w, h in sizes) + out_wh[0] * out_wh[1] * 1.5 * 40
    if need < free * 0.85:
        return ""
    big = max(sizes, key=lambda x: x[0] * x[1]) if sizes else (0, 0)
    return (f"⚠️ Велике завдання: потрібно ≈{need / 1048576:.0f} МБ пам'яті, а вільно ≈{max(free, 0) / 1048576:.0f} МБ з {lim / 1048576:.0f} МБ"
            + (f" (найбільше відео {big[0]}×{big[1]})" if big[0] else "") + ". Пробую, але сервер може не впоратися — "
            "тоді краще коротший шматок, «Підряд» замість «Сітки» чи менша якість.")


async def _probe(path):
    """-> (тривалість, є_відео, є_звук)."""
    proc = await asyncio.create_subprocess_exec("ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type",
                                                "-of", "compact", str(path), stdout=asyncio.subprocess.PIPE)
    out, _e = await proc.communicate()
    t = out.decode("utf-8", "ignore")
    import re as _re
    m = _re.search(r"duration=([\d.]+)", t)
    return (float(m.group(1)) if m else 0.0), "codec_type=video" in t, "codec_type=audio" in t


def parse_time(s):
    """«1:05», «65», «0:01:05.5» → секунди."""
    s = (s or "").strip().replace(",", ".")
    if not s:
        return None
    parts = s.split(":")
    try:
        v = 0.0
        for p in parts:
            v = v * 60 + float(p)
        return v
    except ValueError:
        return None


def make_collage(photos, layout, gap=12, frame=True):
    """Колаж: сітка колонок×рядків, кожне фото заповнює свою клітинку; рамка й проміжки — кольором GreenPost."""
    from PIL import Image
    cols, rows = LAYOUTS[layout]
    cw, ch = 1080 // cols, 1080 // rows
    W, H = cw * cols + gap * (cols + 1), ch * rows + gap * (rows + 1)
    bg = Image.new("RGB", (W, H), (196, 226, 200) if frame else (255, 255, 255))
    for i, b in enumerate(photos[:cols * rows]):
        im = Image.open(io.BytesIO(b)).convert("RGB")
        k = max(cw / im.width, ch / im.height)
        im = im.resize((int(im.width * k) + 1, int(im.height * k) + 1), Image.LANCZOS)
        im = im.crop(((im.width - cw) // 2, (im.height - ch) // 2, (im.width - cw) // 2 + cw, (im.height - ch) // 2 + ch))
        c, r = i % cols, i // cols
        bg.paste(im, (gap + c * (cw + gap), gap + r * (ch + gap)))
    out = io.BytesIO()
    bg.save(out, "JPEG", quality=92)
    return out.getvalue()


class MontageUI:
    """Мікс до плагіна Медіа: ✂️ монтаж (cb «mt»)."""

    def mt_state(self, chat):
        if not hasattr(self, "_mt"):
            self._mt = {}
        return self._mt.setdefault(chat, {"files": [], "layout": "22"})

    def mt_screen(self, chat, note=""):
        s = self.mt_state(chat)
        self.armed[chat] = "mt"
        top = []  # монтаж — для самих відео; слайдшоу з фото — у «🎞 Слайдшоу»
        kinds = {"video": "🎞", "audio": "🎵", "photo": "🖼", "subs": "💬"}
        lines = ["✂️ <b>Монтаж</b>", "Надішліть сюди відео, аудіо (свій звук чи музику), фото або свої субтитри .srt (до 20 МБ кожне) — "
                 "вони стануть у список по черзі.", ""]
        lines += [f"{i}. {kinds[f['kind']]} {esc(f['name'])}" + (f" · {int(f['dur']) // 60}:{int(f['dur']) % 60:02d}" if f.get("dur") else "")
                  for i, f in enumerate(s["files"], 1)] or ["Поки порожньо."]
        if note:
            lines += ["", note]
        v = [f for f in s["files"] if f["kind"] == "video"]
        a = [f for f in s["files"] if f["kind"] == "audio"]
        p = [f for f in s["files"] if f["kind"] == "photo"]
        rows = []
        if v or a:
            rows.append([("✂️ Вирізати фрагмент", self.cb("mt", "cut")), ("🔊 Звук окремо (MP3)", self.cb("mt", "mp3"))])
            rows.append([("📝 Текст зі звуку (слова, пісні, таймкоди)", self.cb("mt", "txt"))])
            rows.append([("🗣 Озвучка іншою мовою", self.cb("mt", "dub"))])
        if v or p:
            rows.append([("🔤 Текст із фото чи кадру", self.cb("mt", "ocr"))])
        if v or p:
            rows.append([("🈯 Перекласти написи у відео чи на фото", self.cb("mt", "vt"))])
        if len(v) >= 2:  # 🔗 варіанти склейки; перед нею — порядок і обрізка
            rows.append([("🔀 Порядок і обрізка ▸", self.cb("mt", "ord"))])
            jb = [(t, self.cb("mt", "join", k)) for k, t in self.JOIN_KINDS]
            rows += [jb[i:i + 2] for i in range(0, len(jb), 2)]
        elif len(a) >= 2:
            rows.append([("🔗 Зшити аудіо по черзі", self.cb("mt", "join"))])
        if v and a:
            rows.append([("🎵 Свій звук поверх", self.cb("mt", "mix", "mix")), ("🎵 Свій звук замість", self.cb("mt", "mix", "rep"))])
        if v and any(f["kind"] == "subs" for f in s["files"]):
            rows.append([("💬 Накласти свої субтитри на відео", self.cb("mt", "sub"))])
        if v:
            rows.append([("🏷 Лого на відео", self.cb("mt", "logo")), ("⏱ " + self.logo_secs_label(chat), self.cb("stulogot", "mt"))])
            short = {"916b": "📱 9:16 з тлом", "916c": "✂️ 9:16 обрізка", "11": "⬛ 1:1", "169": "🖥 16:9"}
            fr = [(short[k], self.cb("mt", "frm", k)) for k in FRAME_TITLES]
            rows += [fr[:2], fr[2:]]
            # 🎬 усе, що вміють панель власного відео й студія скачаного: субтитри з перекладом і стилем, музика (Shazam, доріжки),
            # формати, без звуку, написи й лого, короткі ролики, безпечна версія, прибрати тексти — для будь-якого відео зі списку
            vids = [(i, f) for i, f in enumerate(s["files"]) if f["kind"] == "video" and (f.get("file_id") or f.get("job"))]
            btns = [(f"🎬 №{i + 1}: усі дії ▸", self.cb("mt", "vp", i)) for i, f in vids[-6:]]
            rows += [btns[k:k + 2] for k in range(0, len(btns), 2)]
        if len(p) >= 2:
            lay = [(("● " if s["layout"] == k else "") + f"{c}×{r}", self.cb("mt", "lay", k)) for k, (c, r) in LAYOUTS.items()]
            rows += [lay[:3], lay[3:], [("🧩 Зробити колаж", self.cb("mt", "col"))]]
        rows.append([("🧹 Очистити список", self.cb("mt", "clr")), ("« Медіа", self.cb())])
        return "\n".join(lines)[:4000], top + rows

    async def mt_add_job(self, chat, job):
        """✂️ Відео, скачане ботом, — у список монтажу (беремо з джерела ще раз, як студія)."""
        s = self.mt_state(chat)
        if len(s["files"]) >= 20:
            return await self.host.notify(chat, *self.mt_screen(chat, "У списку вже 20 файлів — очистіть або зробіть щось із наявними."))
        tmp = Path(tempfile.mkdtemp(prefix="mt_"))
        try:
            path, item = await self._studio_src(job, tmp)
        except Exception as exc:  # noqa: BLE001
            return await self.host.notify(chat, *self.mt_screen(chat, f"⚠️ Не вдалося взяти відео: {esc(str(exc)[:150])}"))
        dur = (await _probe(path))[0]
        s["files"].append({"kind": "video", "path": str(path), "name": (getattr(item, "title", "") or "відео")[:40], "dur": dur, "job": job.token})
        await self.host.notify(chat, *self.mt_screen(chat, "✂️ Скачане відео додано в монтаж."))

    async def mt_file(self, msg):
        s = self.mt_state(msg.chat_id)
        f, kind, name = None, "", ""
        dn = ((msg.document.file_name if msg.document else "") or "").lower()
        if msg.document and dn.endswith((".srt", ".vtt", ".ass", ".ssa")):
            f, kind = msg.document, "subs"
        elif msg.video or msg.video_note or (msg.document and (msg.document.mime_type or "").startswith("video/")):
            f, kind = msg.video or msg.video_note or msg.document, "video"
        elif msg.audio or msg.voice or (msg.document and (msg.document.mime_type or "").startswith("audio/")):
            f, kind = msg.audio or msg.voice or msg.document, "audio"
        elif msg.photo or (msg.document and (msg.document.mime_type or "").startswith("image/")):
            f, kind = (msg.photo[-1] if msg.photo else msg.document), "photo"
        if not f:
            return False
        if (getattr(f, "file_size", 0) or 0) > 20 * 1024 * 1024:
            await msg.reply_text("Файл більший за 20 МБ — Telegram не дає ботам такі завантажувати. Стисніть або надішліть коротший.")
            return True
        if len(s["files"]) >= 20:
            await msg.reply_text("У списку вже 20 файлів — очистіть або зробіть щось із наявними.")
            return True
        tmp = Path(tempfile.mkdtemp(prefix="mt_"))
        ext = {"video": ".mp4", "audio": ".m4a", "photo": ".jpg", "subs": ".srt"}[kind]
        name = getattr(f, "file_name", None) or f"{kind}{len(s['files']) + 1}{ext}"
        path = tmp / ("in" + (Path(name).suffix or ext))
        await (await f.get_file()).download_to_drive(str(path))
        dur = (await _probe(path))[0] if kind in ("video", "audio") else 0
        s["files"].append({"kind": kind, "path": str(path), "name": name[:40], "dur": dur,
                           "file_id": f.file_id, "size": getattr(f, "file_size", 0) or 0, "mid": msg.message_id})  # 🎬 для панелі «усі дії з відео»
        t, rows = self.mt_screen(msg.chat_id)
        await msg.reply_text(t, parse_mode="HTML", reply_markup=self.host.extra["kb"](rows))
        return True

    async def mt_send(self, chat, path, kind, caption):
        bot = self.host.bot()
        with open(path, "rb") as fh:
            if kind == "video":
                await bot.send_video(chat, fh, caption=caption, supports_streaming=True)
            elif kind == "audio":
                await bot.send_audio(chat, fh, caption=caption)
            else:
                await bot.send_photo(chat, fh, caption=caption)

    def mt_run(self, chat, coro, label):
        async def job():
            try:
                await coro
            except Exception as exc:  # noqa: BLE001
                log.exception("mt")
                await self.host.notify(chat, f"⚠️ {label}: не вдалося — {esc(str(exc)[:200])}")
        asyncio.get_running_loop().create_task(job())

    async def mt_cut(self, chat, idx, a, b):
        s = self.mt_state(chat)
        f = s["files"][idx]
        out = Path(f["path"]).with_name(f"cut{int(a)}-{int(b)}" + (".mp4" if f["kind"] == "video" else ".m4a"))
        args = ["-ss", str(a), "-to", str(b), "-i", f["path"]]
        args += (["-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-c:a", "aac"] if f["kind"] == "video" else ["-c:a", "aac", "-b:a", "192k"])
        await _ff(*args, str(out))
        await self.mt_send(chat, out, f["kind"], f"✂️ Фрагмент {a:g}–{b:g} с із «{f['name']}»")

    async def _mem_note(self, chat, paths, out_wh, parallel):
        try:
            w = await mem_warning(paths, out_wh, parallel)
        except Exception:  # noqa: BLE001
            w = ""
        if w:
            await self.host.notify(chat, w)

    async def mt_join(self, chat, how="seq"):
        s = self.mt_state(chat)
        vids = [f for f in s["files"] if f["kind"] == "video"]
        auds = [f for f in s["files"] if f["kind"] == "audio"]
        base = Path(s["files"][0]["path"]).parent
        if len(vids) >= 2 and how in ("fade", "side", "stack", "grid"):
            return await self.mt_join_layout(chat, vids, base, how)
        if len(vids) >= 2:
            await self._mem_note(chat, [f["path"] for f in vids], (1280, 720), 2)
            ins, fc = [], []
            for i, f in enumerate(vids):
                _d, _hv, ha = await _probe(f["path"])
                ins += ["-i", f["path"]]
                fc.append(f"[{i}:v]scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30[v{i}]")
                fc.append(f"[{i}:a]aresample=44100,aformat=channel_layouts=stereo[a{i}]" if ha else
                          f"anullsrc=r=44100:cl=stereo,atrim=0:{max(0.1, f['dur'])}[a{i}]")
            fc.append("".join(f"[v{i}][a{i}]" for i in range(len(vids))) + f"concat=n={len(vids)}:v=1:a=1[v][a]")
            out = base / "joined.mp4"
            await _ff(*ins, "-filter_complex", ";".join(fc), "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast",
                      "-crf", "22", "-c:a", "aac", str(out))
            await self.mt_send(chat, out, "video", f"🔗 Зшито відео: {len(vids)}")
        if len(auds) >= 2:
            ins = sum((["-i", f["path"]] for f in auds), [])
            fc = "".join(f"[{i}:a]" for i in range(len(auds))) + f"concat=n={len(auds)}:v=0:a=1[a]"
            out = base / "joined.m4a"
            await _ff(*ins, "-filter_complex", fc, "-map", "[a]", "-c:a", "aac", "-b:a", "192k", str(out))
            await self.mt_send(chat, out, "audio", f"🔗 Зшито аудіо: {len(auds)}")

    async def mt_join_layout(self, chat, vids, base, how):
        """🔗 Варіанти склейки: 🌫 з плавним переходом; ◫ поруч; ⬒ одне над одним; ▦ сіткою 2×2 (до 4)."""
        ins, fc, has_a, durs = [], [], [], []
        if how in ("side", "stack"):
            vids = vids[:2]
        elif how == "grid":
            vids = vids[:4]
        W, H = {"fade": (1280, 720), "side": (640, 720), "stack": (1080, 960), "grid": (960, 540)}[how]
        n_ = len(vids)
        await self._mem_note(chat, [f["path"] for f in vids], {"fade": (1280, 720), "side": (1280, 720), "stack": (1080, 1920),
                                                                "grid": (1920, 1080)}[how], 2 if how == "fade" else n_)
        for i, f in enumerate(vids):
            d, _hv, ha = await _probe(f["path"])
            durs.append(max(0.5, float(d or f.get("dur") or 1)))
            has_a.append(ha)
            ins += ["-i", f["path"]]
            fc.append(f"[{i}:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,format=yuv420p[v{i}]")
            fc.append(f"[{i}:a]aresample=44100,aformat=channel_layouts=stereo[a{i}]" if ha else
                      f"anullsrc=r=44100:cl=stereo,atrim=0:{durs[-1]}[a{i}]")
        n = len(vids)
        if how == "fade":
            T = 0.6
            prev, prev_a, off = "v0", "a0", 0.0
            for i in range(1, n):
                off += durs[i - 1] - T
                fc.append(f"[{prev}][v{i}]xfade=transition=fade:duration={T}:offset={max(0.0, off):.2f}[x{i}]")
                fc.append(f"[{prev_a}][a{i}]acrossfade=d={T}[y{i}]")
                prev, prev_a = f"x{i}", f"y{i}"
            vmap, amap, title = prev, prev_a, f"🌫 Склеєно з переходами: {n}"
        else:
            if how == "side":
                fc.append("[v0][v1]hstack=inputs=2[vv]")
            elif how == "stack":
                fc.append("[v0][v1]vstack=inputs=2[vv]")
            else:
                for i in range(n, 4):  # сітка неповна — чорні клітинки
                    fc.append(f"color=c=black:s={W}x{H}:r=30:d={max(durs):.2f},format=yuv420p[v{i}]")
                fc.append("[v0][v1][v2][v3]xstack=inputs=4:layout=0_0|w0_0|0_h0|w0_h0:shortest=0[vv]")
            fc.append("".join(f"[a{i}]" for i in range(n)) + f"amix=inputs={n}:duration=longest:dropout_transition=0[aa]")
            vmap, amap = "vv", "aa"
            title = {"side": "◫ Два відео поруч", "stack": "⬒ Одне над одним (9:16)", "grid": f"▦ Сітка 2×2 · відео: {n}"}[how]
        out = base / f"joined_{how}.mp4"
        extra = [] if how == "fade" else ["-shortest"] if how != "grid" else []
        await _ff(*ins, "-filter_complex", ";".join(fc), "-map", f"[{vmap}]", "-map", f"[{amap}]", "-c:v", "libx264", "-preset", "veryfast",
                  "-crf", "22", "-c:a", "aac", *extra, str(out), timeout=1800)
        await self.mt_send(chat, out, "video", title)

    # ---------------------------------------------------------------- 🔗 склейка кількох останніх відео (свої й скачані)
    JOIN_KINDS = (("seq", "🔗 Підряд"), ("fade", "🌫 З переходами"), ("side", "◫ Два поруч"), ("stack", "⬒ Одне над одним"),
                  ("grid", "▦ Сіткою 2×2"))

    def recent_add(self, chat, **src):
        """Запам'ятати відео, щойно надіслане людиною чи скачане ботом (для «🔗 Склеїти останні»)."""
        import time as _t
        lst = [r for r in self.__dict__.setdefault("_recent_v", {}).get(chat, []) if _t.time() - r["t"] < 1800]
        lst.append(dict(src, t=_t.time()))
        self._recent_v[chat] = lst[-8:]

    def recent_list(self, chat):
        import time as _t
        return [r for r in self.__dict__.get("_recent_v", {}).get(chat, []) if _t.time() - r["t"] < 1800]

    def join_row(self, chat):
        n = len(self.recent_list(chat))
        return [[(f"🔗 Склеїти останні {n} відео ▸", self.cb("jn"))]] if n >= 2 else []

    def join_screen(self, chat):
        rs = self.recent_list(chat)
        lines = [f"🔗 <b>Склеїти останні {len(rs)} відео</b> — і ваші, і скачані (за останні 30 хв):"]
        lines += [f"{i + 1}. {esc(r.get('name') or 'відео')[:50]}" for i, r in enumerate(rs)]
        lines += ["", "Оберіть, як склеїти. «Поруч» і «одне над одним» — перші два; «сітка» — до 4. "
                      "«🔀 Порядок і обрізка» — змінити порядок, обрізати чи вирізати частини перед склейкою."]
        btns = [(t, self.cb("jn", k)) for k, t in self.JOIN_KINDS]
        rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
        rows.append([("🔀 Порядок і обрізка", self.cb("jn", "mt")), ("🧹 Новий набір", self.cb("jn", "clr"))])
        rows.append([("« Медіа", self.cb())])
        return "\n".join(lines), rows

    async def join_recent(self, chat, how):
        """Беремо останні відео (свої — з Telegram, скачані — з джерела), кладемо в монтаж замість попереднього списку й склеюємо."""
        s = self.mt_state(chat)
        s["files"] = []
        tmp = Path(tempfile.mkdtemp(prefix="jn_"))
        missed = []
        for i, r in enumerate(self.recent_list(chat)):
            try:
                if r.get("job"):  # 06.12: в self.jobs живе лише останній допис — тож тримаємо сам допис у списку
                    job = r.get("jobref") or self.job_by(chat, r["job"])
                    if not job:
                        missed.append(r.get("name") or "відео")
                        log.info("join: допис %s уже недоступний", r.get("name"))
                        continue
                    (tmp / f"j{i}").mkdir(exist_ok=True)
                    path, _it = await self._studio_src(job, tmp / f"j{i}")
                else:
                    path = tmp / f"u{i}.mp4"
                    await (await self.host.bot().get_file(r["file_id"])).download_to_drive(str(path))
                dur = (await _probe(path))[0]
                s["files"].append({"kind": "video", "path": str(path), "name": (r.get("name") or "відео")[:40], "dur": dur,
                                   **({"job": r["job"]} if r.get("job") else {"file_id": r.get("file_id"), "size": r.get("size", 0), "mid": r.get("mid")})})
            except Exception as exc:  # noqa: BLE001
                missed.append(r.get("name") or "відео")
                log.info("join: не взяв %s: %s", r.get("name"), exc)
        if len([f for f in s["files"] if f["kind"] == "video"]) < 2:
            why = ("\nНе вдалося взяти: " + "; ".join(esc(m[:40]) for m in missed[:4])) if missed else ""
            return await self.host.notify(chat, "⚠️ Вдалося взяти менше двох відео — склеювати нічого." + why
                                          + "\nПерешліть ці відео в ✂️ Монтаж — звідти склеїться напевно.",
                                          [[("✂️ Монтаж", self.cb("mt"))]])
        if missed:
            await self.host.notify(chat, "⚠️ Не взяв у склейку: " + "; ".join(esc(m[:40]) for m in missed[:4]) + ". Склеюю решту.")
        if how == "mt":  # 🔀 одразу — порядок і обрізка, звідти й склейка
            return await self.host.notify(chat, *self.mt_order_screen(chat, "✂️ Останні відео — у списку монтажу."))
        await self.mt_join(chat, how)

    async def mt_mix(self, chat, mode):
        s = self.mt_state(chat)
        v = next(f for f in s["files"] if f["kind"] == "video")
        a = next(f for f in s["files"] if f["kind"] == "audio")
        dur, _hv, ha = await _probe(v["path"])
        out = Path(v["path"]).with_name("music.mp4")
        if mode == "mix" and ha:
            fc = f"[1:a]volume=0.35,afade=t=out:st={max(0, dur - 2)}:d=2[m];[0:a][m]amix=inputs=2:duration=first:dropout_transition=0[a]"
        else:
            fc = f"[1:a]afade=t=out:st={max(0, dur - 2)}:d=2[a]"
        await _ff("-i", v["path"], "-stream_loop", "-1", "-i", a["path"], "-filter_complex", fc, "-map", "0:v", "-map", "[a]",
                  "-c:v", "copy", "-c:a", "aac", "-t", str(dur), str(out))
        await self.mt_send(chat, out, "video", "🎵 Музику додано" + (" поверх звуку відео" if mode == "mix" and ha else " замість звуку"))

    async def mt_burn(self, chat):
        """💬 Свої субтитри (.srt/.vtt/.ass) — вшити в останнє відео шрифтом GreenPost (Lora)."""
        from plugins.newsroom.tools import sub_filter
        s = self.mt_state(chat)
        v = [f for f in s["files"] if f["kind"] == "video"][-1]
        sb = [f for f in s["files"] if f["kind"] == "subs"][-1]
        src = Path(sb["path"])
        if src.suffix.lower() in (".vtt",):  # WebVTT → SRT
            fixed = src.with_suffix(".srt")
            await _ff("-i", str(src), str(fixed))
            src = fixed
        out = Path(v["path"]).with_name("subbed.mp4")
        vf = sub_filter(src) if src.suffix.lower() == ".srt" else f"subtitles='{str(src)}'"
        await _ff("-i", v["path"], "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-c:a", "copy", str(out), timeout=1200)
        await self.mt_send(chat, out, "video", f"💬 Субтитри «{sb['name']}» на «{v['name']}»")

    async def mt_logo(self, chat):
        """🏷 Лого GreenPost на останнє відео — по центру, як на фото GreenPost; перші 3 с або весь час (налаштування Студії)."""
        from .studio import logo_filter, LOGO
        s = self.mt_state(chat)
        v = [f for f in s["files"] if f["kind"] == "video"][-1]
        proc = await asyncio.create_subprocess_exec("ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                                    "stream=width,height", "-of", "csv=p=0:s=x", v["path"], stdout=asyncio.subprocess.PIPE)
        out_w, _e = await proc.communicate()
        try:
            w, h = (int(x) for x in out_w.decode().strip().split("x")[:2])
        except ValueError:
            raise RuntimeError("не вдалося прочитати розмір відео")
        out = Path(v["path"]).with_name("logo.mp4")
        start_only = self.brand_start(chat)  # ⏱ 3 с за замовчанням, або як обрано в «⏱ Лого на відео»
        await _ff("-i", v["path"], "-i", str(LOGO), "-filter_complex", logo_filter(w, h, start_only=start_only),
                  "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-c:a", "copy", str(out), timeout=1200)
        await self.mt_send(chat, out, "video", f"🏷 Лого GreenPost на «{v['name']}»")

    async def mt_frame(self, chat, how):
        """📱 Формат кадру для останнього відео (як «Відео для Reels» в інструментах редакції): 9:16 з розмитим тлом чи обрізкою, 1:1, 16:9."""
        s = self.mt_state(chat)
        v = [f for f in s["files"] if f["kind"] == "video"][-1]
        W, H = {"916b": (1080, 1920), "916c": (1080, 1920), "11": (1080, 1080), "169": (1920, 1080)}[how]
        if how == "916c":
            vf = ["-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1"]
        else:  # розмите тло з того ж кадру, саме відео — цілим по центру
            vf = ["-filter_complex", f"[0:v]split[a][b];[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=24:2[bg];"
                                     f"[b]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1"]
        out = Path(v["path"]).with_name(f"frame_{how}.mp4")
        await self._mem_note(chat, [v["path"]], (W, H), 1)
        await _ff("-i", v["path"], *vf, "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-c:a", "aac", str(out), timeout=1200)
        await self.mt_send(chat, out, "video", f"{FRAME_TITLES[how]} · «{v['name']}»")

    async def mt_mp3(self, chat, idx):
        f = self.mt_state(chat)["files"][idx]
        out = Path(f["path"]).with_name("sound.mp3")
        await _ff("-i", f["path"], "-vn", "-c:a", "libmp3lame", "-b:a", "192k", str(out))
        await self.mt_send(chat, out, "audio", f"🔊 Звук із «{f['name']}»")

    async def mt_route(self, chat, x, y):
        if x in ("dub", "dl", "dgo", "dgy", "ocr"):
            return await self.dub_route(chat, x, y)
        if x in ("vt", "vtl", "vtgo", "vty", "vtp"):
            return await self.vt_route(chat, x, y)
        s = self.mt_state(chat)
        media = [i for i, f in enumerate(s["files"]) if f["kind"] in ("video", "audio")]
        if x == "vp" and y is not None and str(y).isdigit() and int(y) < len(s["files"]):
            f = s["files"][int(y)]
            if f["kind"] == "video" and (f.get("file_id") or f.get("job")):
                tok = self.vid_new(chat, f.get("file_id"), f["name"], f.get("size", 0), f.get("mid"))
                v_ = self._vids()[tok]
                v_["mt"] = True  # «« Монтаж» замість «« Медіа»
                if f.get("job"):
                    v_["job"] = f["job"]
                return None, self.vid_screen(tok)
        if x == "clr":
            s["files"] = []
        elif x == "lay" and y in LAYOUTS:
            s["layout"] = y
        elif x == "cut":
            if not media:
                return "Спершу надішліть відео чи аудіо", self.mt_screen(chat)
            self.ask(chat, "mtcut", None)
            hint = "\n".join(f"{i + 1}. {esc(s['files'][i]['name'])}" for i in media)
            return None, (f"✂️ Напишіть номер файлу й час «від–до», напр. <code>{media[-1] + 1} 0:15-0:45</code>\n"
                          f"(без номера — останній файл)\n\n{hint}", [[("« Монтаж", self.cb("mt"))]])
        elif x == "txt" and media:
            self.ask(chat, "mttxt", None)
            hint = "\n".join(f"{i + 1}. {esc(s['files'][i]['name'])}" for i in media)
            return None, ("📝 Що розпізнати? Напишіть <code>весь</code> (останній файл), номер файлу або фрагмент, напр. "
                          f"<code>{media[-1] + 1} 1:00-3:30</code>.\nПідійде й для слів пісні, якщо голос чути.\n\n{hint}", [[("« Монтаж", self.cb("mt"))]])
        elif x == "mp3" and media:
            idx = media[-1]
            self.mt_run(chat, self.mt_mp3(chat, idx), "Звук")
            return "🔊 Витягую звук…", self.mt_screen(chat, "🔊 Звук останнього файлу прийде окремим повідомленням.")
        elif x == "sub":
            if not any(f["kind"] == "subs" for f in s["files"]) or not any(f["kind"] == "video" for f in s["files"]):
                return "Потрібні відео й файл субтитрів .srt", self.mt_screen(chat)
            self.mt_run(chat, self.mt_burn(chat), "Субтитри")
            return "💬 Накладаю субтитри…", self.mt_screen(chat, "💬 Відео із субтитрами прийде окремим повідомленням.")
        elif x == "logo":
            if not any(f["kind"] == "video" for f in s["files"]):
                return "Спершу надішліть відео", self.mt_screen(chat)
            self.mt_run(chat, self.mt_logo(chat), "Лого")
            return "🏷 Накладаю лого…", self.mt_screen(chat, "🏷 Відео з логотипом прийде окремим повідомленням.")
        elif x == "frm" and y in FRAME_TITLES:
            if not any(f["kind"] == "video" for f in s["files"]):
                return "Спершу надішліть відео", self.mt_screen(chat)
            self.mt_run(chat, self.mt_frame(chat, y), "Формат кадру")
            return "📐 Переробляю кадр…", self.mt_screen(chat, f"{FRAME_TITLES[y]} — результат прийде окремим повідомленням.")
        elif x == "ord":
            return None, self.mt_order_screen(chat)
        elif x == "up" and y is not None and str(y).isdigit():
            i = int(y)
            vids = [k for k, f in enumerate(s["files"]) if f["kind"] == "video"]
            if i in vids and vids.index(i) > 0:
                j = vids[vids.index(i) - 1]
                s["files"][i], s["files"][j] = s["files"][j], s["files"][i]
            return "⬆️ Переставлено", self.mt_order_screen(chat)
        elif x == "trim" and y is not None and str(y).isdigit() and int(y) < len(s["files"]):
            f = s["files"][int(y)]
            self.ask(chat, "mttrim", int(y))
            return None, (f"✂️ <b>Обрізати «{esc(f['name'])}»</b> ({_mmss(f.get('dur') or 0)})\n\n"
                          "• залишити шматок: <code>0:05-0:20</code> (кілька: <code>0:00-0:10, 0:30-0:45</code>)\n"
                          "• вирізати частину: <code>без 0:10-0:15</code> (кілька: <code>без 0:10-0:15, 1:00-1:05</code>)",
                          [[("« Порядок і обрізка", self.cb("mt", "ord"))]])
        elif x == "join":
            how = y if y in dict(self.JOIN_KINDS) else "seq"
            self.mt_run(chat, self.mt_join(chat, how), "Склейка")
            return "🔗 Склеюю…", self.mt_screen(chat, f"{dict(self.JOIN_KINDS)[how]} — результат прийде окремим повідомленням.")
        elif x == "mix":
            self.mt_run(chat, self.mt_mix(chat, y), "Музика")
            return "🎵 Додаю музику…", self.mt_screen(chat, "🎵 Готове відео прийде окремим повідомленням.")
        elif x == "col":
            photos = [Path(f["path"]).read_bytes() for f in s["files"] if f["kind"] == "photo"]
            img = make_collage(photos, s["layout"])
            await self.host.bot().send_photo(chat, io.BytesIO(img), caption=f"🧩 Колаж {LAYOUTS[s['layout']][0]}×{LAYOUTS[s['layout']][1]}")
            await self.host.bot().send_document(chat, io.BytesIO(img), filename="collage.jpg", caption="🧩 Колаж файлом, без стиснення")
            return "🧩 Готово", None
        return None, self.mt_screen(chat)

    def mt_order_screen(self, chat, note=""):
        """🔀 Порядок відео для склейки (⬆️ — на місце вище) і обрізка кожного (✂️) — прямо в списку, до склейки."""
        s = self.mt_state(chat)
        vids = [i for i, f in enumerate(s["files"]) if f["kind"] == "video"]
        lines = ([note, ""] if note else []) + ["🔀 <b>Порядок і обрізка</b> — склеюватиметься саме в такому порядку:"]
        for n, i in enumerate(vids, 1):
            f = s["files"][i]
            lines.append(f"{n}. {esc(f['name'])} · {_mmss(f.get('dur') or 0)}" + (" ✂️" if f.get("trimmed") else ""))
        lines += ["", "⬆️ — підняти відео на місце вище. ✂️ — обрізати: залишити шматок чи вирізати частину."]
        btns = []
        for n, i in enumerate(vids, 1):
            if n > 1:
                btns.append((f"⬆️ {n}", self.cb("mt", "up", i)))
            btns.append((f"✂️ {n}", self.cb("mt", "trim", i)))
        rows = [btns[k:k + 4] for k in range(0, len(btns), 4)]
        jb = [(t, self.cb("mt", "join", k)) for k, t in self.JOIN_KINDS]
        rows += [jb[k:k + 2] for k in range(0, len(jb), 2)]
        rows.append([("« Монтаж", self.cb("mt"))])
        return "\n".join(lines)[:4000], rows

    async def mt_trim(self, chat, idx, keep):
        """✂️ Обрізка відео в самому списку: лишаємо шматки keep [(від, до)…] і склеюємо їх; файл у списку замінюється."""
        s = self.mt_state(chat)
        f = s["files"][idx]
        ins, fc = [], []
        _d, _hv, ha = await _probe(f["path"])
        for k, (a, b) in enumerate(keep):
            ins += ["-ss", f"{a:.2f}", "-to", f"{b:.2f}", "-i", f["path"]]
            fc.append(f"[{k}:v]setpts=PTS-STARTPTS[v{k}]")
            fc.append(f"[{k}:a]asetpts=PTS-STARTPTS[a{k}]" if ha else f"anullsrc=r=44100:cl=stereo,atrim=0:{b - a:.2f}[a{k}]")
        fc.append("".join(f"[v{k}][a{k}]" for k in range(len(keep))) + f"concat=n={len(keep)}:v=1:a=1[v][a]")
        out = Path(f["path"]).with_name(f"trim{secrets_tag()}.mp4")
        await _ff(*ins, "-filter_complex", ";".join(fc), "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast",
                  "-crf", "20", "-c:a", "aac", str(out), timeout=1200)
        f.update(path=str(out), dur=(await _probe(out))[0], trimmed=True)
        f.pop("file_id", None)  # обрізане — уже інший файл; панель «усі дії» відкривається з оригіналу, тож прибираємо
        await self.host.notify(chat, *self.mt_order_screen(chat, f"✂️ «{f['name']}» обрізано: тепер {_mmss(f['dur'])}."))

    def mt_trim_text(self, chat, idx, text):
        """«0:05-0:20» — залишити шматок (кілька через кому); «без 0:10-0:15» — вирізати частину (кілька через кому)."""
        import re as _re
        s = self.mt_state(chat)
        if not (0 <= idx < len(s["files"])) or s["files"][idx]["kind"] != "video":
            return "Відео вже немає в списку", self.mt_screen(chat)
        dur = float(s["files"][idx].get("dur") or 0)
        t = (text or "").strip().lower()
        cut = t.startswith(("без", "-", "вирізати", "прибрати"))
        rng = []
        for a, b in _re.findall(r"([\d:.,]+)\s*[-–—]\s*([\d:.,]+)", _re.sub(r"^(без|вирізати|прибрати|-)\s*", "", t)):
            pa, pb = parse_time(a), parse_time(b)
            if pa is not None and pb is not None and pb > pa:
                rng.append((pa, min(pb, dur) if dur else pb))
        rng = sorted(r for r in rng if not dur or r[0] < dur)
        if not rng:
            self.ask(chat, "mttrim", idx)
            return "Формат: 0:05-0:20 (залишити) або «без 0:10-0:15» (вирізати); кілька — через кому", None
        if cut:
            keep, pos = [], 0.0
            for a, b in rng:
                if a > pos:
                    keep.append((pos, a))
                pos = max(pos, b)
            if dur and pos < dur:
                keep.append((pos, dur))
        else:
            keep = rng
        keep = [(a, b) for a, b in keep if b - a >= 0.3]
        if not keep:
            self.ask(chat, "mttrim", idx)
            return "Після обрізки нічого не лишається — перевірте час", None
        self.mt_run(chat, self.mt_trim(chat, idx, keep), "Обрізка")
        return "✂️ Обрізаю…", self.mt_order_screen(chat, "✂️ Обрізаю — список оновиться, коли буде готово.")

    def mt_cut_text(self, chat, text):
        import re as _re
        s = self.mt_state(chat)
        media = [i for i, f in enumerate(s["files"]) if f["kind"] in ("video", "audio")]
        m = _re.match(r"\s*(?:(\d+)\s+)?([\d:.,]+)\s*[-–—]\s*([\d:.,]+)", text or "")
        if not m or not media:
            self.ask(chat, "mtcut", None)
            return "Формат: номер від–до, напр. 2 0:15-0:45", None
        idx = int(m.group(1)) - 1 if m.group(1) else media[-1]
        a, b = parse_time(m.group(2)), parse_time(m.group(3))
        if idx not in media or a is None or b is None or b <= a:
            self.ask(chat, "mtcut", None)
            return "Перевірте номер файлу й час: «до» має бути більше за «від»", None
        dur = s["files"][idx].get("dur") or 0
        if dur and a >= dur:
            self.ask(chat, "mtcut", None)
            return f"Файл триває лише {int(dur)} с", None
        self.mt_run(chat, self.mt_cut(chat, idx, a, min(b, dur) if dur else b), "Фрагмент")
        return "✂️ Вирізаю…", self.mt_screen(chat, "✂️ Фрагмент прийде окремим повідомленням.")


def secrets_tag():
    import secrets
    return secrets.token_hex(3)


def _mmss(t):
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60:02d}:{t % 60:02d}"


def _srt_time(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms % 3600000 // 60000:02d}:{ms % 60000 // 1000:02d},{ms % 1000:03d}"


class TranscribeUI:
    """Мікс до Монтажу: 📝 текст зі звуку (усього файлу чи фрагмента) — з таймкодами, чистим текстом і .srt."""

    async def mt_transcribe(self, chat, idx, a=None, b=None):
        import media as STT  # кореневий модуль розпізнавання мовлення (Groq / Gemini / Cloudflare)
        f = self.mt_state(chat)["files"][idx]
        out = Path(f["path"]).with_name("stt.mp3")
        args = (["-ss", str(a), "-to", str(b)] if a is not None else []) + ["-i", f["path"], "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k"]
        await _ff(*args, str(out))
        data = out.read_bytes()
        if len(data) > 19 * 1024 * 1024:
            raise RuntimeError("запис задовгий для розпізнавання — виріжте фрагмент до ~50 хвилин")
        segs, prov = await STT.transcribe_timed(data, "audio.mp3")
        off = a or 0
        if not segs:
            raise RuntimeError("мовлення не розпізнано — можливо, у записі лише музика")
        timed = "\n".join(f"[{_mmss(s + off)}] {t}" for s, _e, t in segs)
        plain = " ".join(t for _s, _e, t in segs)
        srt = "\n\n".join(f"{i}\n{_srt_time(s + off)} --> {_srt_time(e + off)}\n{t}" for i, (s, e, t) in enumerate(segs, 1))
        bot = self.host.bot()
        head = f"📝 <b>Текст зі звуку</b> · «{esc(f['name'])}»" + (f" · {_mmss(a)}–{_mmss(b)}" if a is not None else "") + f" · {esc(prov)}\n\n"
        body = esc(timed)
        for k in range(0, len(body), 3800):
            await bot.send_message(chat, (head if k == 0 else "") + body[k:k + 3800], parse_mode="HTML")
        await bot.send_document(chat, io.BytesIO(("З таймкодами\n\n" + timed + "\n\n\nСуцільним текстом\n\n" + plain).encode()),
                                filename="text.txt", caption="📄 Текст: з таймкодами й суцільний")
        await bot.send_document(chat, io.BytesIO(srt.encode()), filename="subtitles.srt", caption="💬 Субтитри .srt — для монтажу й YouTube")

    def mt_txt_text(self, chat, text):
        import re as _re
        s = self.mt_state(chat)
        media = [i for i, f in enumerate(s["files"]) if f["kind"] in ("video", "audio")]
        if not media:
            return "Спершу надішліть відео чи аудіо", None
        t = (text or "").strip().lower()
        m = _re.match(r"\s*(?:(\d+)\s*)?(?:([\d:.,]+)\s*[-–—]\s*([\d:.,]+))?\s*$", t)
        if t in ("весь", "все", "усе", "увесь", "всё", "all") or not t:
            idx, a, b = media[-1], None, None
        elif m and (m.group(1) or m.group(2)):
            idx = int(m.group(1)) - 1 if m.group(1) else media[-1]
            a, b = (parse_time(m.group(2)), parse_time(m.group(3))) if m.group(2) else (None, None)
            if idx not in media or (m.group(2) and (a is None or b is None or b <= a)):
                self.ask(chat, "mttxt", None)
                return "Перевірте номер і час: напр. «весь», «2» або «2 1:00-3:30»", None
        else:
            self.ask(chat, "mttxt", None)
            return "Напишіть «весь», номер файлу або «номер від–до»", None
        self.mt_run(chat, self.mt_transcribe(chat, idx, a, b), "Текст зі звуку")
        return "📝 Розпізнаю…", self.mt_screen(chat, "📝 Текст прийде окремими повідомленнями: з таймкодами, файлом і субтитрами .srt.")


# ---------------------------------------------------------------- 🗣 озвучка іншою мовою · 🔤 текст із кадру
DUB_LANGS = {"uk": ("🇺🇦 Українська", "uk-UA-PolinaNeural"), "en": ("🇬🇧 Англійська", "en-US-JennyNeural"),
             "pl": ("🇵🇱 Польська", "pl-PL-ZofiaNeural"), "de": ("🇩🇪 Німецька", "de-DE-KatjaNeural"),
             "fr": ("🇫🇷 Французька", "fr-FR-DeniseNeural"), "es": ("🇪🇸 Іспанська", "es-ES-ElviraNeural"),
             "ru": ("🟥 Російська", "ru-RU-SvetlanaNeural")}
LANG_NAMES = {"uk": "українську", "en": "англійську", "pl": "польську", "de": "німецьку", "fr": "французьку", "es": "іспанську", "ru": "російську"}


async def _edge_mp3(text, voice):
    import edge_tts
    buf = bytearray()
    async for ch in edge_tts.Communicate(text, voice).stream():
        if ch["type"] == "audio":
            buf += ch["data"]
    return bytes(buf)


class DubUI:
    """Мікс до Монтажу: 🗣 переклад і озвучка відео іншими мовами (+ субтитри .srt), 🔤 текст із фото чи кадру відео."""

    async def _translate_segs(self, segs, lang):
        ask = getattr(self.host, "ask_ai", None)
        if not ask:
            raise RuntimeError("ШІ недоступний для перекладу")
        out = []
        for k in range(0, len(segs), 40):
            chunk = segs[k:k + 40]
            src = "\n".join(f"{i}. {t}" for i, (_s, _e, t) in enumerate(chunk, 1))
            txt, _m = await asyncio.wait_for(ask(
                f"Переклади кожен рядок на {LANG_NAMES[lang]} мову природно, коротко (для озвучки, приблизно тієї ж довжини). "
                f"Відповідь — лише рядки у форматі «N. переклад», стільки ж рядків, без пояснень.\n\n{src}",
                system="Ти — перекладач і редактор дубляжу.", label="🗣 Переклад"), 120)
            import re as _re
            got = dict(_re.findall(r"(?m)^\s*(\d+)[.)]\s*(.+?)\s*$", txt or ""))
            out += [(s, e, got.get(str(i), t)) for i, (s, e, t) in enumerate(chunk, 1)]
        return out

    async def mt_dub(self, chat, idx, langs):
        """Той самий конвеєр, що й 🧠 озвучка YouTube: цілі речення, тон, без накладань, м'які переходи (ytlang.dub)."""
        from . import ytlang as YL
        f = self.mt_state(chat)["files"][idx]
        work = Path(tempfile.mkdtemp(prefix="dub_"))
        segs, _prov = await YL.recognize(f["path"], work)
        ask = getattr(self.host, "ask_ai", None)
        _dur, has_v, _a = await _probe(f["path"])
        bot = self.host.bot()
        for lang in langs:
            tr = await YL.translate_segs(ask, YL.phrases(segs), lang, voice=True)
            out = await YL.dub(f["path"], tr, lang, work)
            srt = YL.srt([(s, e, YL.split_tone(t)[1]) for s, e, t in tr])
            await self.mt_send(chat, out, "video" if has_v else "audio", f"🗣 Озвучка: {DUB_LANGS[lang][0]} · «{f['name']}»")
            await bot.send_document(chat, io.BytesIO(srt.encode()), filename=f"subtitles_{lang}.srt", caption=f"💬 Субтитри {DUB_LANGS[lang][0]}")

    def dub_warn(self, dur, langs):
        """Складнощі ДО спроби (як у YouTube). Немає складнощів — порожньо, і бот просто робить."""
        from . import ytlang as YL
        block, items = YL.difficulties({"duration": dur}, dub=langs[0] if langs else "", ai=bool(getattr(self.host, "ask_ai", None)))
        if len(langs) >= YL.SUBS_MANY:
            items.append((f"🗣 Багато мов — {len(langs)}", "кожна мова — окремий переклад і начитка, це довго", "залиште 1–2 мови"))
        return block, items

    def dub_screen(self, chat):
        s = self.mt_state(chat)
        sel = s.setdefault("dub", ["en"])
        rows = [[(("✅ " if k in sel else "▫️ ") + v[0], self.cb("mt", "dl", k)) for k, v in list(DUB_LANGS.items())[i:i + 2]]
                for i in range(0, len(DUB_LANGS), 2)]
        rows += [[("🗣 Озвучити останній файл", self.cb("mt", "dgo"))], [("« Монтаж", self.cb("mt"))]]
        return ("🗣 <b>Озвучка іншою мовою</b>\n\nБот розпізнає мовлення, перекладе й озвучить кожну фразу в її час; оригінальний звук "
                "стане тихим фоном. Для кожної мови — окреме відео й субтитри .srt. Позначте мови:"), rows

    async def mt_ocr(self, chat, idx, at=1.0):
        f = self.mt_state(chat)["files"][idx]
        work = Path(tempfile.mkdtemp(prefix="ocr_"))
        if f["kind"] == "video":
            img = work / "frame.jpg"
            await _ff("-ss", str(at), "-i", f["path"], "-frames:v", "1", "-q:v", "2", str(img))
            data = img.read_bytes()
        else:
            data = Path(f["path"]).read_bytes()
        from PIL import Image
        im = Image.open(io.BytesIO(data)).convert("RGB")
        im.thumbnail((1600, 1600))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=90)
        import base64
        ask = getattr(self.host, "ask_ai", None)
        txt, model = await asyncio.wait_for(ask("Випиши дослівно весь текст, який видно на зображенні, зберігаючи рядки. Нічого не додавай і не "
                                                "перекладай. Якщо тексту немає — напиши «тексту немає».", image=base64.b64encode(buf.getvalue()).decode(),
                                                label="🔤 Текст із кадру"), 120)
        await self.host.bot().send_message(chat, f"🔤 <b>Текст із {'кадру ' + _mmss(at) if f['kind'] == 'video' else 'фото'}</b> · «{esc(f['name'])}»"
                                           f" · {esc(model)}\n\n<pre>{esc((txt or '').strip())[:3500]}</pre>", parse_mode="HTML")

    async def dub_route(self, chat, x, y):
        s = self.mt_state(chat)
        media = [i for i, f in enumerate(s["files"]) if f["kind"] in ("video", "audio")]
        if x == "dub":
            return None, self.dub_screen(chat)
        if x == "dl" and y in DUB_LANGS:
            sel = s.setdefault("dub", ["en"])
            s["dub"] = [k for k in sel if k != y] if y in sel else sel + [y]
            return None, self.dub_screen(chat)
        if x in ("dgo", "dgy"):
            if not media or not s.get("dub"):
                return "Потрібні відео чи аудіо й хоча б одна мова", self.dub_screen(chat)
            if x == "dgo":
                dur, _v, _a = await _probe(s["files"][media[-1]]["path"])
                block, items = self.dub_warn(int(dur), list(s["dub"]))
                if items:
                    from .ytlang_ui import warn_text
                    rows = ([] if block else [[("▶️ Все одно озвучити", self.cb("mt", "dgy"))]]) + [[("« Назад", self.cb("mt", "dub"))]]
                    return "⚠️ Є складнощі", (warn_text(items, block), rows)
            self.mt_run(chat, self.mt_dub(chat, media[-1], list(s["dub"])), "Озвучка")
            return "🗣 Озвучую…", self.mt_screen(chat, "🗣 Розпізнаю, перекладаю й озвучую — кожна мова прийде окремим відео (кілька хвилин).")
        if x == "ocr":
            pics = [i for i, f in enumerate(s["files"]) if f["kind"] in ("video", "photo")]
            if not pics:
                return "Спершу надішліть фото чи відео", self.mt_screen(chat)
            f = s["files"][pics[-1]]
            if f["kind"] == "photo":
                self.mt_run(chat, self.mt_ocr(chat, pics[-1]), "Текст із фото")
                return "🔤 Читаю текст…", self.mt_screen(chat, "🔤 Текст із фото прийде окремим повідомленням.")
            self.ask(chat, "mtocr", pics[-1])
            return None, ("🔤 З якої секунди відео взяти кадр? Напишіть час, напр. <code>0:12</code>.", [[("« Монтаж", self.cb("mt"))]])
        return None, self.mt_screen(chat)

    def mt_ocr_text(self, chat, idx, text):
        at = parse_time(text) if text.strip() else 1.0
        if at is None:
            self.ask(chat, "mtocr", idx)
            return "Потрібен час, напр. 0:12", None
        self.mt_run(chat, self.mt_ocr(chat, int(idx), at), "Текст із кадру")
        return "🔤 Читаю текст…", self.mt_screen(chat, "🔤 Текст із кадру прийде окремим повідомленням.")
