"""✍️ Написи й шаблони GreenPost на фото й відео.

Шаблон = розмір кадру (фото й відео обрізаються під нього, як на зразках редакції) + список ЕЛЕМЕНТІВ, які
накладаються по черзі (перший — на задньому плані, останній — на передньому):
  • text   — 📰 заголовок / 📍 місце / 🎥 автор із редактора або свій текст; колір, підкладка (форма й колір), великі літери,
             курсив, значок 📍 чи 📹, ширина рядка; емодзі в тексті малюються кольоровими;
  • box    — рамка-плашка (заокруглена чи пряма) будь-якого фірмового кольору й розміру;
  • logo   — лого GreenPost (фірмове · кольорове · біле);
  • arrows — стрілки «>>>» (гортати далі);
  • emoji  — емодзі, напр. 😠.
У кожного елемента: місце (x, y, прив'язка ліворуч / по центру / праворуч), розмір, колір, порядок шарів.
Шрифт — завжди Lora жирний (курсив — Lora жирний курсив).
ПРАВИЛО: тут жодного ШІ — лише звичайне накладання (Pillow + ffmpeg), кадр не змінюється, щоб соцмережі не знижували охоплення.
"""
from __future__ import annotations

import copy
import io
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

BRAND = Path(__file__).resolve().parents[1] / "newsroom" / "brand"
LOGO = BRAND / "logo_center.png"
LOGOS = {"brand": ("фірмове (біле Post)", "logo_center.png"), "color": ("кольорове (синє Post)", "logo_color.png"),
         "white": ("біле", "logo_white.png")}
EMOJI_FONT = BRAND / "NotoColorEmoji.ttf"
WHITE = (255, 255, 255)

# фірмові кольори GreenPost (брендбук 2020) + білий, як на зразках
COLORS = {"white": ("білий", WHITE), "light": ("світло-зелений", (140, 197, 148)),
          "green": ("темно-зелений", (37, 107, 74)), "navy": ("темно-синій", (16, 42, 49))}
COLOR_BTN = {"white": "⚪ білий", "light": "🟩 світло-зел.", "green": "🟢 темно-зел.", "navy": "🔵 темно-син."}
SHAPES = {"pill": "заокруглена", "soft": "м'які кути", "rect": "прямокутна"}
ICONS = {"": "без значка", "pin": "📍", "cam": "📹"}
FIELDS = {"head": "📰 Заголовок", "loc": "📍 Місце", "who": "🎥 Автор відео"}
TYPES = {"text": "✏️ Текст", "box": "▭ Плашка", "logo": "🏷 Лого", "arrows": "⋙ Стрілки", "emoji": "😀 Емодзі", "patch": "🔷 Знак із кадру"}
DURATIONS = {"3": "перші 3 с", "5": "перші 5 с", "10": "перші 10 с", "all": "увесь час"}
FORMATS = {  # розмір полотна; None — як у джерела
    "story": ("📱 1080×1920", "Reels, TikTok, Shorts, сторіс", (1080, 1920)),
    "post": ("🖼 1170×1540", "Instagram, TikTok (пост)", (1170, 1540)),
    "square": ("⬛ 1080×1080", "Telegram, Facebook, Threads, Tumblr, YouTube, X", (1080, 1080)),
    "wide": ("🌄 1170×824", "горизонтальне: сайт, Facebook", (1170, 824)),
    "orig": ("🎞 як у джерела", "без зміни розміру", None),
}
FITS = {"crop": "полотно потрібного розміру, кадр заповнює його повністю (без полів і тла)"}
SCALE_MIN, SCALE_MAX = 0.3, 4.0


# ================================================================ елементи
def T(src="", txt="", x=0.5, y=0.8, ax="c", scale=1.0, w=0.82, color="white", bg="", shape="pill", upper=True, italic=False,
      icon="", name=""):
    return {"t": "text", "src": src, "txt": txt, "x": x, "y": y, "ax": ax, "scale": scale, "w": w, "color": color, "bg": bg,
            "shape": shape, "upper": upper, "italic": italic, "icon": icon, "name": name}


def LG(x=0.5, y=0.5, scale=1.0, kind="brand"):
    return {"t": "logo", "x": x, "y": y, "ax": "c", "scale": scale, "logo": kind}


def BX(x=0.5, y=0.85, w=0.77, h=0.13, color="light", shape="soft"):
    return {"t": "box", "x": x, "y": y, "ax": "c", "w": w, "h": h, "color": color, "shape": shape, "scale": 1.0}


def AR(x=0.933, y=0.874, scale=1.0, color="white"):
    return {"t": "arrows", "x": x, "y": y, "ax": "c", "scale": scale, "color": color}


def EM(ch="😠", x=0.5, y=0.5, scale=1.0):
    return {"t": "emoji", "txt": ch, "x": x, "y": y, "ax": "c", "scale": scale}


# стандартні шаблони — зміряні зі зразків редакції GreenPost (28.11)
PRESETS = [
    {"id": "p1", "name": "Лише лого · горизонтальне", "fmt": "wide", "els": [LG()]},
    {"id": "p2", "name": "Пост: заголовок унизу", "fmt": "post", "els": [T("head", y=0.803, scale=0.86), LG()]},
    {"id": "p3", "name": "Сторіс: автор + заголовок", "fmt": "story",
     "els": [T("who", x=0.92, y=0.125, ax="r", scale=0.62, icon="cam", w=0.6), T("head", y=0.73, scale=1.0), LG()]},
    {"id": "p4", "name": "Пост: картка-плашка + стрілки", "fmt": "post",
     "els": [BX(0.505, 0.873, 0.774, 0.134, "light", "soft"), T("head", y=0.853, scale=0.66, w=0.74),
             LG(0.5, 0.915, 0.92, "color"), AR(0.933, 0.874)]},
    {"id": "p5", "name": "Пост: заголовок на плашці + місце", "fmt": "post",
     "els": [BX(0.497, 0.893, 0.68, 0.058, "light", "pill"), T("head", y=0.836, scale=0.78, bg="green", upper=False, w=0.9),
             T("loc", x=0.5, y=0.893, scale=0.78, color="green", bg="white", upper=False, icon="pin"),
             EM("😠", 0.245, 0.893, 1.25), EM("😠", 0.765, 0.893, 1.25), AR(0.938, 0.887)]},
    {"id": "p6", "name": "Пост: місце + автор + заголовок + стрілки", "fmt": "post",
     "els": [T("loc", x=0.139, y=0.33, ax="l", scale=0.62, bg="light", icon="pin", w=0.3, shape="soft"),
             T("who", x=0.91, y=0.13, ax="r", scale=0.5, icon="cam", w=0.27), T("head", y=0.746, scale=1.12), LG(), AR(0.933, 0.874)]},
    {"id": "p7", "name": "Сторіс: місце + автор + заголовок", "fmt": "story",
     "els": [T("loc", x=0.186, y=0.271, ax="l", scale=0.58, bg="light", icon="pin", w=0.4, shape="soft"),
             T("who", x=0.89, y=0.12, ax="r", scale=0.45, icon="cam", w=0.27), T("head", y=0.736, scale=0.82), LG()]},
]


# ширина лого з шаблонів редакції GreenPost (зміряно 28.11), px
LOGO_PX = {(1080, 1920): 245, (1170, 1540): 203, (1170, 824): 195, (1080, 1080): 189}


def logo_width(W, H):
    """Ширина лого для кадру W×H — як у шаблонах редакції; для інших розмірів — пропорційно найближчому."""
    if (W, H) in LOGO_PX:
        return LOGO_PX[(W, H)]
    ratio = H / max(1, W)
    (bw, bh), px = min(LOGO_PX.items(), key=lambda kv: abs(kv[0][1] / kv[0][0] - ratio))
    return int(px * W / bw)


def presets():
    return [{**copy.deepcopy(p), "fit": "crop", "dur": "3"} for p in PRESETS]


def el_label(e):
    if e["t"] == "text":
        return FIELDS.get(e.get("src"), "✏️ «" + (e.get("txt") or "")[:14] + "»")
    if e["t"] == "emoji":
        return "😀 " + (e.get("txt") or "")
    if e["t"] == "patch":
        return "🔷 " + (e.get("label") or "знак")[:20]
    return TYPES.get(e["t"], "🧩 Елемент")


def color_name(key):
    return "як був" if key in ("orig", "orig_bg") else COLORS.get(key, COLORS["white"])[0]


# ================================================================ малювання
def font(size, italic=False):
    p = BRAND / ("Lora-BoldItalic.ttf" if italic else "Lora-Bold.ttf")
    if not p.exists():
        p = BRAND / "Lora-Bold.ttf"
    return ImageFont.truetype(str(p), max(6, int(size))) if p.exists() else ImageFont.load_default(max(6, int(size)))


EMOJI_RE = re.compile("([\U0001F300-\U0001FAFF☀-➿⭐⭕⌚-⏿Ⓜ〰〽\U0001F000-\U0001F2FF]"
                      "[️‍\U0001F3FB-\U0001F3FF]*)")
_EMOJI_CACHE = {}


def _emoji_img(ch, size):
    key = (ch, int(size))
    if key not in _EMOJI_CACHE:
        if not EMOJI_FONT.is_file():
            return None
        f = ImageFont.truetype(str(EMOJI_FONT), 109)
        im = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((0, 0), ch, font=f, embedded_color=True)
        bb = im.getbbox()
        if not bb:
            return None
        im = im.crop(bb)
        k = size / max(1, im.height)
        _EMOJI_CACHE[key] = im.resize((max(1, int(im.width * k)), max(1, int(size))), Image.LANCZOS)
    return _EMOJI_CACHE[key]


def _runs(text):
    return [p for p in EMOJI_RE.split(text) if p]


def rich_len(d, text, fnt, size):
    w = 0
    for p in _runs(text):
        if EMOJI_RE.fullmatch(p):
            im = _emoji_img(p, size * 0.95)
            w += (im.width if im else 0) + int(size * 0.08)
        else:
            w += d.textlength(p, font=fnt)
    return int(w)


def rich_draw(img, xy, text, fnt, size, fill):
    """Текст з кольоровими емодзі; xy — лівий верх рядка заввишки size."""
    d = ImageDraw.Draw(img)
    x, y = xy
    bb = d.textbbox((0, 0), "Н", font=fnt)
    ty = y - bb[1] + (size - (bb[3] - bb[1])) // 2
    for p in _runs(text):
        if EMOJI_RE.fullmatch(p):
            im = _emoji_img(p, size * 0.95)
            if im:
                if fill[3] == 255:  # у тіні емодзі не малюємо
                    img.alpha_composite(im, (int(x), int(y + (size - im.height) / 2)))
                x += im.width + int(size * 0.08)
        else:
            d.text((x, ty), p, font=fnt, fill=fill)
            x += d.textlength(p, font=fnt)


def wrap(d, text, fnt, size, width):
    lines, cur = [], ""
    for word in [w for w in text.split(" ") if w]:  # нерозривний пробіл (після 📹:) не ділимо
        test = (cur + " " + word).strip()
        if rich_len(d, test, fnt, size) <= width or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def _rgb(cfg, key, field=""):
    if key == "orig":
        v = (cfg.get("orig") or {}).get(field)
        return tuple(v) if v else WHITE
    if key == "orig_bg":
        v = (cfg.get("orig_bg") or {}).get(field)
        return tuple(v) if v else COLORS["light"][1]
    return COLORS.get(key, COLORS["white"])[1]


def _radius(shape, h):
    return {"pill": h // 2, "soft": int(h * 0.28), "rect": 0}.get(shape, h // 2)


def _anchor_x(e, W, w):
    x = e.get("x", 0.5) * W
    return int(x if e.get("ax") == "l" else x - w if e.get("ax") == "r" else x - w / 2)


def _shadow(img, fn, s):
    sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
    fn(sh, (0, 0, 0, 120))
    sh = sh.filter(ImageFilter.GaussianBlur(max(2, int(4 * s))))
    img.alpha_composite(sh, (0, max(1, int(2 * s))))


def _text_el(out, e, cfg, W, H):
    s = min(W, H) / 1080
    src = e.get("src") or ""
    text = ((cfg.get(src) if src else e.get("txt")) or "").strip()
    if not text:
        return
    if e.get("upper", True):
        text = text.upper()
    if e.get("icon") == "cam":
        text = "📹:\u00a0" + text
    elif e.get("icon") == "pin":
        text = "📍" + text
    d = ImageDraw.Draw(out)
    box = e.get("fit")  # 📌 на місці старого напису: рамка [x, y, w, h]
    bg = e.get("bg") or ""
    if box:
        bw, bh = box[2] * W, box[3] * H
        multi = src == "head" or e.get("kind") in ("title", "caption", "subtitle", "watermark")
        size = int(bh / 1.64) if bg else int(bh * (1.1 if multi else 0.95))
        if multi:
            while size > 10:
                fnt = font(size, e.get("italic"))
                ls = [ln for p in text.splitlines() for ln in (wrap(d, p, fnt, size, int(bw * 1.08)) or [""])]
                if len(ls) * size * 1.3 <= bh * 1.15 + 4 and max(rich_len(d, ln, fnt, size) for ln in ls) <= bw * 1.12:
                    break
                size -= 2
        size = max(8, int(size * e.get("scale", 1.0)))
        maxw = int(bw * 1.12) if multi else W
    else:
        size = max(8, int(50 * s * e.get("scale", 1.0)))
        maxw = int(W * e.get("w", 0.82))
    fnt = font(size, e.get("italic"))
    lines = [ln for p in text.splitlines() for ln in (wrap(d, p, fnt, size, maxw) or [""])][:10]
    lh = int(size * 1.3)
    widths = [rich_len(d, ln, fnt, size) for ln in lines]
    padx, pady = (int(size * 0.5), int(size * 0.32)) if bg else (0, 0)
    bw_ = max(widths) + 2 * padx
    bh_ = len(lines) * lh - (lh - size) + 2 * pady
    if box:
        align = {"head": "c", "loc": "l", "who": "r"}.get(src) or {"location": "l", "author": "r"}.get(e.get("kind"), "c")
        x0 = int(box[0] * W if align == "l" else (box[0] + box[2]) * W - bw_ if align == "r" else (box[0] + box[2] / 2) * W - bw_ / 2)
        y0 = int((box[1] + box[3] / 2) * H - bh_ / 2)
        x0 += int(e.get("dx", 0) * W)
        y0 += int(e.get("dy", 0) * H)
    else:
        align = e.get("ax", "c")
        x0 = _anchor_x(e, W, bw_)
        y0 = int(e.get("y", 0.8) * H - bh_ / 2)
    key = e.get("fkey") or src
    ink = _rgb(cfg, e.get("color", "white"), key)
    if bg:
        bgc = _rgb(cfg, bg, key)
        ImageDraw.Draw(out).rounded_rectangle((x0, y0, x0 + bw_, y0 + bh_), _radius(e.get("shape", "pill"), min(bh_, int(size * 1.9))),
                                              fill=tuple(bgc) + (255,))
    inner = bw_ - 2 * padx
    pos = [(x0 + padx + (0 if align == "l" else inner - w if align == "r" else (inner - w) // 2), y0 + pady + i * lh, ln)
           for i, (ln, w) in enumerate(zip(lines, widths))]

    def draw(img, fill):
        for x, y, ln in pos:
            rich_draw(img, (x, y), ln, fnt, size, fill)
    if not bg and sum(ink) / 3 > 120:  # світлий текст без підкладки — з легкою тінню, як на зразках
        _shadow(out, draw, s)
    draw(out, tuple(ink) + (255,))


def _el(out, e, cfg, W, H):
    s = min(W, H) / 1080
    t = e.get("t")
    if t == "text":
        return _text_el(out, e, cfg, W, H)
    if t == "logo":
        p = BRAND / LOGOS.get(e.get("logo", "brand"), LOGOS["brand"])[1]
        if not p.is_file():
            return
        lw = max(40, int(logo_width(W, H) * e.get("scale", 1.0)))
        lg = Image.open(p).convert("RGBA")
        lg = lg.resize((lw, max(1, int(lg.height * lw / lg.width))), Image.LANCZOS)
        out.alpha_composite(lg, (_anchor_x(e, W, lw), int(e.get("y", 0.5) * H - lg.height / 2)))
    elif t == "box":
        bw, bh = int(e.get("w", 0.7) * W * e.get("scale", 1.0)), int(e.get("h", 0.1) * H * e.get("scale", 1.0))
        x0, y0 = _anchor_x(e, W, bw), int(e.get("y", 0.85) * H - bh / 2)
        ImageDraw.Draw(out).rounded_rectangle((x0, y0, x0 + bw, y0 + bh), _radius(e.get("shape", "soft"), min(bh, int(110 * s))),
                                              fill=tuple(_rgb(cfg, e.get("color", "light"))) + (255,))
    elif t == "arrows":
        size = int(40 * s * e.get("scale", 1.0))
        x0, yc = _anchor_x(e, W, int(size * 1.96)), int(e.get("y", 0.87) * H)
        d = ImageDraw.Draw(out)
        ink = tuple(_rgb(cfg, e.get("color", "white"))) + (255,)
        for i in range(3):
            x = x0 + i * int(size * 0.62)
            d.polygon([(x, yc - size // 2), (x + int(size * 0.32), yc - size // 2), (x + int(size * 0.72), yc),
                       (x + int(size * 0.32), yc + size // 2), (x, yc + size // 2), (x + int(size * 0.4), yc)], fill=ink)
    elif t == "patch":  # знак / рамка / символ із самого кадру — вирізаний і поставлений знову (можна посунути чи змінити розмір)
        p = Path(e.get("img") or "")
        if not p.is_file():
            return
        im = Image.open(p).convert("RGBA")
        bx = e.get("fit") or [0.4, 0.4, 0.2, 0.2]
        k = e.get("scale", 1.0)
        bw, bh = max(2, int(bx[2] * W * k)), max(2, int(bx[3] * H * k))
        im = im.resize((bw, bh), Image.LANCZOS)
        cx, cy = (bx[0] + bx[2] / 2 + e.get("dx", 0)) * W, (bx[1] + bx[3] / 2 + e.get("dy", 0)) * H
        out.alpha_composite(im, (int(cx - bw / 2), int(cy - bh / 2)))
    elif t == "emoji":
        im = _emoji_img(e.get("txt") or "😀", int(64 * s * e.get("scale", 1.0)))
        if im:
            out.alpha_composite(im, (_anchor_x(e, W, im.width), int(e.get("y", 0.5) * H - im.height / 2)))


def el_window(e, dur="3"):
    """У які секунди відео показувати елемент: свій проміжок (знайдений у кадрі) або тривалість шаблону."""
    if e.get("en"):
        return (round(float(e["en"][0]), 2), round(float(e["en"][1]), 2))
    return ("all",) if not str(dur).isdigit() else (0.0, float(dur))


def visible(e):
    """Знайдений у кадрі елемент малюємо лише якщо його змінили (незмінений — лишається в кадрі як був)."""
    return "found" not in e or e.get("dirty")


def layer(W, H, cfg, window=None):
    """-> RGBA-шар W×H: елементи cfg["els"] по черзі (перший — найглибше, останній — спереду);
    window — лише елементи з цим проміжком часу (для відео з кількома проміжками)."""
    import logging
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    for e in cfg.get("els") or []:
        if not visible(e) or (window is not None and el_window(e, cfg.get("dur", "3")) != window):
            continue
        try:
            _el(out, e, cfg, W, H)
        except Exception:  # noqa: BLE001 — один зіпсований елемент не ламає решту
            logging.getLogger(__name__).info("element failed", exc_info=True)
    return out


def layer_png(W, H, cfg, path):
    layer(W, H, cfg).save(path)
    return path


def on_image(data, cfg):
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGBA")
    img.alpha_composite(layer(img.width, img.height, cfg))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=94)
    return buf.getvalue()


def video_filter(dur="3"):
    when = f":enable='lte(t,{int(dur)})'" if str(dur).isdigit() else ""
    return f"[0:v][1:v]overlay=0:0{when}"


# ================================================================ шаблони: розмір кадру
def _canvas(tpl):
    if tpl.get("size"):
        return tuple(tpl["size"])
    return FORMATS.get(tpl.get("fmt"), FORMATS["orig"])[2]


def tpl_size(tpl, w, h):
    f = _canvas(tpl)
    return f if f else (w - w % 2, h - h % 2)


def fit_filter(tpl, w, h):
    """ffmpeg: джерело -> полотно шаблону ([v]); звичайне масштабування й обрізання, без ШІ."""
    W, H = tpl_size(tpl, w, h)
    fit = "crop"  # лише зміна розміру полотна: кадр заповнює його повністю, жодних полів чи заливки тлом
    if _canvas(tpl) is None:
        return f"[0:v]scale={W}:{H},setsar=1[v]", (W, H)
    if fit == "blur":
        return (f"[0:v]split[s1][s2];[s1]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=24:2[bg];"
                f"[s2]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[v]", (W, H))
    if fit == "pad":
        return (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=0x101010,setsar=1[v]",
                (W, H))
    return f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1[v]", (W, H)


def tpl_video_filter(tpl, w, h, dur="3"):
    base, size = fit_filter(tpl, w, h)
    when = f":enable='lte(t,{int(dur)})'" if str(dur).isdigit() else ""
    return base + f";[v][1:v]overlay=0:0{when}", size


def fit_image(img, tpl):
    W, H = tpl_size(tpl, *img.size)
    if _canvas(tpl) is None:
        return img
    return ImageOps.fit(img, (W, H), Image.LANCZOS)  # лише зміна розміру полотна — без полів і заливки
    fit = tpl.get("fit", "crop")
    if fit == "crop":
        return ImageOps.fit(img, (W, H), Image.LANCZOS)
    fg = img.copy()
    fg.thumbnail((W, H), Image.LANCZOS)
    canvas = (Image.new("RGBA", (W, H), (16, 16, 16, 255)) if fit == "pad"
              else ImageOps.fit(img, (W, H), Image.LANCZOS).filter(ImageFilter.GaussianBlur(28)).convert("RGBA"))
    canvas.alpha_composite(fg.convert("RGBA"), ((W - fg.width) // 2, (H - fg.height) // 2))
    return canvas


def tpl_cfg(cfg, tpl):
    """Тексти й кольори старих написів — з редактора; елементи й тривалість — з шаблону."""
    els = tpl.get("els") or []
    if cfg.get("has_logo"):  # у джерелі вже є наше лого — друге не ставимо, старе лишається як є
        els = [e for e in els if e.get("t") != "logo"]
    return {**cfg, "els": els, "dur": tpl.get("dur", cfg.get("dur", "3"))}


def tpl_image(data, cfg, tpl):
    img = fit_image(ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGBA"), tpl)
    img.alpha_composite(layer(img.width, img.height, tpl_cfg(cfg, tpl)))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=94)
    return buf.getvalue()


def windows(cfg):
    """Різні проміжки часу елементів (порядок — як у шарах)."""
    seen = []
    for e in cfg.get("els") or []:
        if visible(e):
            w = el_window(e, cfg.get("dur", "3"))
            if w not in seen:
                seen.append(w)
    return seen


def tpl_video_filter_multi(tpl, w, h, wins):
    """Полотно шаблону + кілька шарів (входи 1..N), кожен у свої секунди."""
    base, size = fit_filter(tpl, w, h)
    chain, cur = base, "v"
    for i, win in enumerate(wins, 1):
        when = "" if win == ("all",) else f":enable='between(t,{win[0]},{win[1]})'"
        nxt = f"o{i}"
        chain += f";[{cur}][{i}:v]overlay=0:0{when}[{nxt}]"
        cur = nxt
    return chain, size, cur


def found_template(groups, orig=None, orig_bg=None, patches=None):
    """«✏️ Зміни в кадрі»: кожен знайдений напис чи знак — елемент на своєму місці й у свої секунди.
    Незмінений лишається в кадрі як був; змінений — старий прибирається, новий малюється; видалений — прибирається."""
    field = {"title": "head", "location": "loc", "author": "who"}
    els = []
    for i, g in enumerate(groups):
        en = [g.get("a", 0.0), g.get("b", 99999.0)]
        if g["kind"] == "shape":
            els.append({"t": "patch", "img": (patches or {}).get(i, ""), "fit": list(g["box"]), "found": i, "dirty": False,
                        "en": en, "scale": 1.0, "label": g.get("text") or "знак"})
            continue
        f = field.get(g["kind"], "")
        ink = (orig or {}).get(i) or (orig or {}).get(f)
        bg = (orig_bg or {}).get(i) or (orig_bg or {}).get(f)
        el = {**T("", txt=g["text"], upper=bool(g["text"]) and g["text"] == g["text"].upper(), color="orig" if ink else "white", bg="orig_bg" if bg else "", shape="soft",
                  icon=""), "fit": list(g["box"]), "found": i, "dirty": False, "en": en, "kind": g["kind"], "fkey": str(i)}
        els.append(el)
    return {"id": "rep", "name": "✏️ Зміни в кадрі", "fmt": "orig", "fit": "crop", "dur": "3", "els": els}


def replace_template(boxes, orig, orig_bg, logo=False):
    """«📌 Заміна на місці старого»: та сама рамка, розмір, форма й колір, що були в старих написів (полотно — як у джерела)."""
    els = []
    for f in ("loc", "who", "head"):
        if boxes.get(f):
            els.append({**T(f, color="orig" if orig.get(f) else "white", bg="orig_bg" if (orig_bg or {}).get(f) else "",
                            shape="soft", icon={"loc": "pin", "who": "cam"}.get(f, "")), "fit": list(boxes[f])})
    return {"id": "rep", "name": "📌 Заміна на місці старого", "fmt": "orig", "fit": "crop", "dur": "3", "els": els + ([LG()] if logo else [])}
