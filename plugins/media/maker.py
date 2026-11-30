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
        rows.append([("🧹 Почати заново", self.cb("mkv", "clr")), ("« Медіа", self.cb())])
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
                [("📦 Файли для всіх мереж", self.cb("cov", "all"))], [("« Аватарки й обкладинки", self.cb("brand"))]]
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
