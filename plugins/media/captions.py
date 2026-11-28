"""✍️ Написи GreenPost на фото й відео — у стилі дописів GreenPost.

Один прозорий шар W×H: лого по центру + 📰 заголовок, 📍 місце, 🎥 автор відео.
Кожен напис людина налаштовує сама: місце (12 позицій + точний зсув), розмір, колір (фірмові), підкладка (так/ні, колір), курсив.
Шрифт — завжди Lora жирний (курсив — Lora жирний курсив).
На фото шар накладається одразу, на відео — через ffmpeg overlay (за замовчуванням лише перші 3 с).
ПРАВИЛО: тут жодного ШІ — лише звичайне накладання елементів (Pillow + ffmpeg overlay), сам кадр не змінюється,
щоб соцмережі не знижували охоплення. ШІ — тільки там, де треба щось ПРИБРАТИ з відео чи фото.
Типові розміри зміряні зі зразків GreenPost 1080×1920 і 1170×1540 і масштабуються від меншої сторони кадру.
"""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

BRAND = Path(__file__).resolve().parents[1] / "newsroom" / "brand"
LOGO = BRAND / "logo_center.png"
WHITE = (255, 255, 255)

# фірмові кольори GreenPost (брендбук 2020) + білий, яким написані зразки
COLORS = {"white": ("білий", WHITE), "light": ("світло-зелений", (140, 195, 148)),
          "green": ("темно-зелений", (37, 107, 74)), "navy": ("темно-синій", (16, 42, 49))}
COLOR_BTN = {"white": "⚪ білий", "light": "🟩 світло-зел.", "green": "🟢 темно-зел.", "navy": "🔵 темно-син."}

# рядки (центр по вертикалі, частка висоти) × колонки
ROWS = {"t": (0.12, "угорі"), "u": (0.30, "вище центру"), "l": (0.73, "нижче центру"), "b": (0.86, "унизу")}
COLS = {"l": "ліворуч", "c": "по центру", "r": "праворуч"}
FIELDS = {"head": "📰 Заголовок", "loc": "📍 Місце", "who": "🎥 Автор відео"}
BASE = {"head": 53, "loc": 33, "who": 31}  # кегль на 1080 px меншої сторони, як на зразках
DEFAULT = {  # як на зразках GreenPost
    "head": {"pos": "lc", "off": [0, 0], "scale": 1.0, "color": "white", "bg": "", "italic": False},
    "loc": {"pos": "ul", "off": [0, 0], "scale": 1.0, "color": "white", "bg": "light", "italic": False},
    "who": {"pos": "tr", "off": [0, 0], "scale": 1.0, "color": "white", "bg": "", "italic": False},
}
DURATIONS = {"3": "перші 3 с", "5": "перші 5 с", "10": "перші 10 с", "all": "увесь час"}
SCALE_MIN, SCALE_MAX = 0.4, 3.0


def style(cfg, f):
    st = {**DEFAULT[f], **((cfg.get("st") or {}).get(f) or {})}
    st["off"] = list(st.get("off") or [0, 0])
    return st


def pos_label(code):
    if code == "old":
        return "на місці старого напису"
    r, c = (code or "lc")[:1], (code or "lc")[1:2]
    return f"{ROWS.get(r, ROWS['l'])[1]}, {COLS.get(c, COLS['c'])}"


def color_name(key):
    return "як був" if key in ("orig", "orig_bg") else COLORS.get(key, COLORS["white"])[0]


def font(size, italic=False):
    p = BRAND / ("Lora-BoldItalic.ttf" if italic else "Lora-Bold.ttf")
    if not p.exists():
        p = BRAND / "Lora-Bold.ttf"
    if p.exists():
        return ImageFont.truetype(str(p), size)
    return ImageFont.load_default(size)


def wrap(draw, text, fnt, width):
    lines, cur = [], ""
    for word in text.split():
        test = (cur + " " + word).strip()
        if draw.textlength(test, font=fnt) <= width or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def _rgb(cfg, f, key):
    if key == "orig":
        v = (cfg.get("orig") or {}).get(f)
        return tuple(v) if v else WHITE
    if key == "orig_bg":
        v = (cfg.get("orig_bg") or {}).get(f)
        return tuple(v) if v else COLORS["light"][1]
    return COLORS.get(key, COLORS["white"])[1]


def _shadow(layer, draw_fn, s):
    """Легка тінь під текстом без підкладки — читається на будь-якому тлі, як на зразках."""
    sh = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(sh), (0, 0, 0, 120))
    sh = sh.filter(ImageFilter.GaussianBlur(max(2, int(4 * s))))
    layer.alpha_composite(sh, (0, max(1, int(2 * s))))


def _icon(d, f, x, yc, size):
    """📍 шпилька для місця, 🎥 камера для автора — малюємо самі (шрифту емодзі на сервері може не бути)."""
    if f == "loc":
        rr = max(3, int(size * 0.27))
        cx, cy = x + rr + 1, yc - int(size * 0.12)
        d.line((cx, cy, cx, yc + int(size * 0.42)), fill=(70, 120, 150, 255), width=max(2, int(size * 0.09)))
        d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=(225, 45, 45, 255))
        d.ellipse((cx - rr // 2 - 1, cy - rr // 2 - 1, cx - rr // 6, cy - rr // 6), fill=(255, 170, 170, 255))
    elif f == "who":
        cw, ch = int(size * 1.1), int(size * 0.78)
        by = yc - ch // 2
        d.rounded_rectangle((x, by, x + int(cw * 0.72), by + ch), max(2, int(size * 0.13)), fill=(175, 185, 195, 255))
        d.polygon([(x + int(cw * 0.74), yc), (x + cw, by + 2), (x + cw, by + ch - 2)], fill=(175, 185, 195, 255))
        d.ellipse((x + int(size * 0.2), by + int(size * 0.2), x + int(size * 0.58), by + int(size * 0.58)), fill=(90, 100, 110, 255))


def _item(out, f, text, cfg, W, H):
    st = style(cfg, f)
    s = min(W, H) / 1080
    box = (cfg.get("boxes") or {}).get(f) if st["pos"] == "old" else None
    d = ImageDraw.Draw(out)
    bg = st.get("bg") or ""
    prefix = ": " if f == "who" else ""
    parts = [(prefix + p) if i == 0 else p for i, p in enumerate(text.splitlines() or [text])]
    if box:  # 📌 на місці старого: розмір — від висоти старого напису
        bw, bh = box[2] * W, box[3] * H
        if f == "head":
            size = int(bh * 1.1)
            while size > 10:
                fnt = font(size, st["italic"])
                lines = [ln for p in parts for ln in (wrap(d, p, fnt, int(bw * 1.08)) or [""])]
                if len(lines) * size * 1.25 <= bh * 1.15 + 4 and max(d.textlength(ln, font=fnt) for ln in lines) <= bw * 1.12:
                    break
                size -= 2
        else:
            size = int(bh / 1.76) if bg else int(bh * 0.95)
        size = max(10, int(size * st["scale"]))
    else:
        size = max(10, int(BASE[f] * s * st["scale"]))
    fnt = font(size, st["italic"])
    lines = [ln for p in parts for ln in (wrap(d, p, fnt, int(W * 0.8)) or [""])][:8]
    lh = int(size * (1.32 if f == "head" else 1.25))
    icon_w = int(size * 1.3) if f in ("loc", "who") else 0
    widths = [int(d.textlength(ln, font=fnt)) for ln in lines]
    padx, pady = (int(size * 0.45), int(size * 0.38)) if bg else (0, 0)
    block_w = max(widths) + icon_w + 2 * padx
    block_h = len(lines) * lh - (lh - size) + 2 * pady
    if box:
        bx, by, bw_, bh_ = box[0] * W, box[1] * H, box[2] * W, box[3] * H
        align = {"head": "c", "loc": "l", "who": "r"}[f]
        x0 = int(bx if align == "l" else bx + bw_ - block_w if align == "r" else bx + (bw_ - block_w) / 2)
        y0 = int(by + (bh_ - block_h) / 2)
    else:
        r, align = (st["pos"] + "lc")[0], (st["pos"] + "lc")[1]
        x0 = int(W * 0.115) if align == "l" else int(W * 0.885) - block_w if align == "r" else (W - block_w) // 2
        y0 = int(H * ROWS.get(r, ROWS["l"])[0] - block_h / 2)
    x0 += int(st["off"][0] * W)
    y0 += int(st["off"][1] * H)
    ink = _rgb(cfg, f, st["color"])
    if bg:  # підкладка
        d.rounded_rectangle((x0, y0, x0 + block_w, y0 + block_h), int(size * 0.42), fill=tuple(_rgb(cfg, f, bg)) + (255,))
    bb = d.textbbox((0, 0), "Н", font=fnt)
    items = []
    inner = block_w - 2 * padx - icon_w
    for i, (ln, w) in enumerate(zip(lines, widths)):
        lx = x0 + padx + icon_w + (0 if align == "l" else inner - w if align == "r" else (inner - w) // 2)
        items.append((lx, y0 + pady + i * lh - bb[1] + (size - (bb[3] - bb[1])) // 2, ln))

    def draw(dr, fill):
        for x, y, ln in items:
            dr.text((x, y), ln, font=fnt, fill=fill)
    if not bg and sum(ink) / 3 > 120:  # світлий текст без підкладки — з легкою тінню
        _shadow(out, draw, s)
    d = ImageDraw.Draw(out)
    if icon_w:
        _icon(d, f, x0 + padx, y0 + pady + size // 2, size)
    draw(d, tuple(ink) + (255,))


def layer(W, H, cfg):
    """-> RGBA-шар W×H: написи head / loc / who зі стилями cfg["st"] і лого по центру (поверх усього)."""
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    for f in ("head", "loc", "who"):
        text = (cfg.get(f) or "").strip()
        if text and not (style(cfg, f)["pos"] == "old" and not (cfg.get("boxes") or {}).get(f)):
            _item(out, f, text.upper(), cfg, W, H)
    if cfg.get("logo", True) and LOGO.is_file():  # лого — останнім, щоб ніщо його не перекривало
        lw = max(80, int(min(W, H) * 0.175))
        lg = Image.open(LOGO).convert("RGBA")
        lg = lg.resize((lw, max(1, int(lg.height * lw / lg.width))), Image.LANCZOS)
        out.alpha_composite(lg, ((W - lw) // 2, (H - lg.height) // 2))
    return out


def on_image(data, cfg):
    """Фото (байти) -> JPEG із написами й лого."""
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGBA")
    img.alpha_composite(layer(img.width, img.height, cfg))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=94)
    return buf.getvalue()


def layer_png(W, H, cfg, path):
    layer(W, H, cfg).save(path)
    return path


def video_filter(dur="3"):
    when = f":enable='lte(t,{int(dur)})'" if str(dur).isdigit() else ""
    return f"[0:v][1:v]overlay=0:0{when}"


# ================================================================ 📐 шаблони під соцмережі
FORMATS = {  # розмір полотна; None — як у джерела
    "story": ("📱 9:16 · 1080×1920", "Reels, TikTok, Shorts, сторіс", (1080, 1920)),
    "post": ("🖼 1170×1540", "Instagram, TikTok (пост)", (1170, 1540)),
    "square": ("⬛ 1080×1080", "Telegram, Facebook, Threads, Tumblr, YouTube, X", (1080, 1080)),
    "orig": ("🎞 як у джерела", "без зміни розміру", None),
}
FITS = {"blur": "розмите тло з того ж кадру", "crop": "обрізати до розміру", "pad": "темні поля"}
DEFAULT_TEMPLATES = [
    {"id": "t1", "name": "Reels · TikTok · сторіс", "fmt": "story", "fit": "blur"},
    {"id": "t2", "name": "Instagram · TikTok пост", "fmt": "post", "fit": "blur"},
    {"id": "t3", "name": "Квадрат: Telegram · Facebook · Threads · X", "fmt": "square", "fit": "blur"},
]


def tpl_size(tpl, w, h):
    f = FORMATS.get(tpl.get("fmt"), FORMATS["orig"])[2]
    return f if f else (w - w % 2, h - h % 2)


def fit_filter(tpl, w, h):
    """ffmpeg: джерело -> полотно шаблону ([v]); звичайне масштабування, без ШІ."""
    W, H = tpl_size(tpl, w, h)
    fit = tpl.get("fit", "blur")
    if FORMATS.get(tpl.get("fmt"), FORMATS["orig"])[2] is None:
        return f"[0:v]scale={W}:{H},setsar=1[v]", (W, H)
    if fit == "crop":
        return f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1[v]", (W, H)
    if fit == "pad":
        return (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=0x101010,setsar=1[v]",
                (W, H))
    return (f"[0:v]split[s1][s2];[s1]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=24:2[bg];"
            f"[s2]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[v]", (W, H))


def tpl_video_filter(tpl, w, h, dur="3"):
    base, size = fit_filter(tpl, w, h)
    when = f":enable='lte(t,{int(dur)})'" if str(dur).isdigit() else ""
    return base + f";[v][1:v]overlay=0:0{when}", size


def fit_image(img, tpl):
    """Pillow: фото -> полотно шаблону (те саме, що fit_filter для відео)."""
    W, H = tpl_size(tpl, *img.size)
    if FORMATS.get(tpl.get("fmt"), FORMATS["orig"])[2] is None:
        return img
    fit = tpl.get("fit", "blur")
    if fit == "crop":
        return ImageOps.fit(img, (W, H), Image.LANCZOS)
    fg = img.copy()
    fg.thumbnail((W, H), Image.LANCZOS)
    if fit == "pad":
        canvas = Image.new("RGBA", (W, H), (16, 16, 16, 255))
    else:
        canvas = ImageOps.fit(img, (W, H), Image.LANCZOS).filter(ImageFilter.GaussianBlur(28)).convert("RGBA")
    canvas.alpha_composite(fg.convert("RGBA"), ((W - fg.width) // 2, (H - fg.height) // 2))
    return canvas


def tpl_image(data, cfg, tpl):
    """Фото -> JPEG у шаблоні: полотно + написи зі стилем шаблону + лого."""
    img = fit_image(ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGBA"), tpl)
    img.alpha_composite(layer(img.width, img.height, tpl_cfg(cfg, tpl)))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=94)
    return buf.getvalue()


def tpl_cfg(cfg, tpl):
    """Тексти — з редактора, вигляд (місце, розмір, кольори, лого, тривалість) — з шаблону."""
    out = {**cfg, "st": tpl.get("st") or cfg.get("st"), "logo": tpl.get("logo", cfg.get("logo", True)), "dur": tpl.get("dur", cfg.get("dur", "3"))}
    if FORMATS.get(tpl.get("fmt"), FORMATS["orig"])[2] is not None:  # інше полотно — «на місці старого» не має сенсу
        out["st"] = {f: ({**v, "pos": DEFAULT[f]["pos"]} if v.get("pos") == "old" else v) for f, v in (out["st"] or {}).items()}
    return out
