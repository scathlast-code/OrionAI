"""✍️ Написи GreenPost на фото й відео — у стилі дописів GreenPost.

Один прозорий шар W×H: лого по центру + заголовок (Lora жирним, великими літерами, білий з легкою тінню),
📍 місце (світло-зелена плашка зі шпилькою) і 🎥 автор відео (дрібно, з іконкою камери).
На фото шар накладається одразу, на відео — через ffmpeg overlay (за замовчуванням лише перші 3 с).
ПРАВИЛО: тут жодного ШІ — лише звичайне накладання елементів (Pillow + ffmpeg overlay), сам кадр не змінюється,
щоб соцмережі не знижували охоплення. ШІ — тільки там, де треба щось ПРИБРАТИ з відео чи фото (🛡 безпечна версія, водяні знаки).
Розміри зміряні зі зразків GreenPost 1080×1920 і 1170×1540 і масштабуються від меншої сторони кадру.
"""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

BRAND = Path(__file__).resolve().parents[1] / "newsroom" / "brand"
LOGO = BRAND / "logo_center.png"
PILL = (134, 201, 142)  # плашка місця, як на зразках
WHITE = (255, 255, 255)

# рядки (центр по вертикалі, частка висоти) × колонки
ROWS = {"t": (0.12, "угорі"), "u": (0.30, "вище центру"), "l": (0.73, "нижче центру"), "b": (0.86, "унизу")}
COLS = {"l": "ліворуч", "c": "по центру", "r": "праворуч"}
DEFAULT_POS = {"head": "lc", "loc": "ul", "who": "tr"}
FIELDS = {"head": "📰 Заголовок", "loc": "📍 Місце", "who": "🎥 Автор відео"}
SIZES = {"s": ("малий", 0.75), "m": ("як у GreenPost", 1.0), "l": ("більший", 1.25), "xl": ("великий", 1.5)}
# колір тексту (для «📍 Місце» — колір плашки; текст на ній білий, на світлій — темно-синій)
COLORS = {"white": ("білий", (255, 255, 255)), "mint": ("світло-зелений", PILL), "green": ("фірмовий зелений", (46, 125, 82)),
          "navy": ("темно-синій", (22, 46, 74)), "yellow": ("жовтий", (255, 214, 64)), "red": ("червоний", (220, 50, 50)),
          "black": ("чорний", (20, 20, 20))}
COLOR_BTN = {"white": "⚪ білий", "mint": "🟩 м'ятний", "green": "🟢 зелений", "navy": "🔵 синій", "yellow": "🟡 жовтий",
             "red": "🔴 червоний", "black": "⚫ чорний"}
DEFAULT_COLOR = {"head": "white", "loc": "mint", "who": "white"}
DURATIONS = {"3": "перші 3 с", "5": "перші 5 с", "10": "перші 10 с", "all": "увесь час"}


def _rgb(cfg, field):
    if (cfg.get("color") or {}).get(field) == "orig" and (cfg.get("orig") or {}).get(field):
        return tuple(cfg["orig"][field])
    return COLORS.get((cfg.get("color") or {}).get(field) or DEFAULT_COLOR[field], COLORS[DEFAULT_COLOR[field]])[1]


def _k(cfg, field):
    return SIZES.get((cfg.get("size") or {}).get(field) or "m", SIZES["m"])[1]


def _light(rgb):
    return sum(rgb) / 3 > 200


def pos_label(code):
    if code == "old":
        return "на місці старого напису"
    r, c = (code or "lc")[:1], (code or "lc")[1:2]
    return f"{ROWS.get(r, ROWS['l'])[1]}, {COLS.get(c, COLS['c'])}"


def font(size):
    p = BRAND / "Lora-Bold.ttf"
    if p.exists():
        return ImageFont.truetype(str(p), size)
    for q in ("/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if Path(q).exists():
            return ImageFont.truetype(q, size)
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


def _x(col, W, w):
    if col == "l":
        return int(W * 0.115)
    if col == "r":
        return int(W * 0.885) - w
    return (W - w) // 2


def _shadow(layer, draw_fn, s):
    """Легка тінь під білим текстом — читається на світлому тлі, як на зразках."""
    sh = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(sh), (0, 0, 0, 120))
    sh = sh.filter(ImageFilter.GaussianBlur(max(2, int(4 * s))))
    layer.alpha_composite(sh, (0, max(1, int(2 * s))))


def _in_box(out, text, box, ink, k, W, H):
    """Новий текст на місці старого: та сама рамка (розмір підбираємо, щоб влазив), колір — як вибрано чи як був."""
    x0, y0, bw, bh = int(box[0] * W), int(box[1] * H), max(10, int(box[2] * W)), max(8, int(box[3] * H))
    d = ImageDraw.Draw(out)
    parts = text.splitlines() or [text]
    best = None
    for size in range(max(12, int(bh * 1.1 * k)), 9, -2):
        fnt = font(size)
        lines = [ln for part in parts for ln in (wrap(d, part, fnt, int(bw * 1.08)) or [""])]
        lh = int(size * 1.25)
        if len(lines) * lh <= bh * 1.15 * k + 4 and max(d.textlength(ln, font=fnt) for ln in lines) <= bw * 1.12 * max(1.0, k):
            best = (fnt, lines, lh)
            break
    if not best:
        fnt = font(10)
        best = (fnt, wrap(d, text, fnt, bw), 12)
    fnt, lines, lh = best
    top = y0 + (bh - len(lines) * lh) // 2
    items = [(x0 + (bw - int(d.textlength(ln, font=fnt))) // 2, top + i * lh, ln) for i, ln in enumerate(lines)]

    def draw(dr, fill):
        for x, y, ln in items:
            dr.text((x, y), ln, font=fnt, fill=fill)
    if ink == WHITE or not _light(ink):
        _shadow(out, draw, min(W, H) / 1080) if ink == WHITE else None
    draw(ImageDraw.Draw(out), tuple(ink) + (255,))


def layer(W, H, cfg):
    """-> RGBA-шар W×H з лого й написами з cfg: head / loc / who (тексти), pos {поле: 'lc'…}, logo (bool)."""
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    s = min(W, H) / 1080
    pos = {**DEFAULT_POS, **(cfg.get("pos") or {})}
    if cfg.get("logo", True) and LOGO.is_file():
        lw = max(80, int(min(W, H) * 0.175))
        lg = Image.open(LOGO).convert("RGBA")
        lg = lg.resize((lw, max(1, int(lg.height * lw / lg.width))), Image.LANCZOS)
        out.alpha_composite(lg, ((W - lw) // 2, (H - lg.height) // 2))

    boxes = cfg.get("boxes") or {}
    for f in ("head",):  # 📌 на місці старого напису (місце й автор — нижче, тієї ж форми)
        if pos.get(f) == "old" and boxes.get(f) and (cfg.get(f) or "").strip():
            _in_box(out, cfg[f].strip().upper(), boxes[f], _rgb(cfg, f), _k(cfg, f), W, H)
    head = (cfg.get("head") or "").strip().upper() if pos.get("head") != "old" else ""
    if head:
        r, c = (pos["head"] + "c")[0], (pos["head"] + "c")[1]
        fnt = font(max(16, int(53 * s * _k(cfg, "head"))))
        d = ImageDraw.Draw(out)
        lines = [ln for part in head.splitlines() for ln in (wrap(d, part, fnt, int(W * 0.8)) or [""])][:8]  # свої розриви рядків — як написано
        lh = int(fnt.size * 1.32)
        y0 = int(H * ROWS.get(r, ROWS["l"])[0] - len(lines) * lh / 2)
        items = []
        for i, ln in enumerate(lines):
            w = int(d.textlength(ln, font=fnt))
            items.append((_x(c, W, w), y0 + i * lh, ln))

        def draw_head(dr, fill):
            for x, y, ln in items:
                dr.text((x, y), ln, font=fnt, fill=fill)
        ink = _rgb(cfg, "head")
        if not _light(ink) or ink == WHITE:
            _shadow(out, draw_head, s) if ink == WHITE else None
        draw_head(ImageDraw.Draw(out), ink + (255,))

    loc = (cfg.get("loc") or "").strip().upper()
    lbox = boxes.get("loc") if pos.get("loc") == "old" else None
    if loc and (lbox or pos.get("loc") != "old"):
        r, c = (pos["loc"] + "l")[0], (pos["loc"] + "l")[1]
        k = _k(cfg, "loc")
        s2 = (lbox[3] * H / 58 * k) if lbox else s * k
        fnt = font(max(12, int(33 * s2)))
        d = ImageDraw.Draw(out)
        bg = tuple((cfg.get("orig_bg") or {}).get("loc") or ()) if (lbox and (cfg.get("color") or {}).get("loc") == "orig") else ()
        bg = bg or (_rgb(cfg, "loc") if (cfg.get("color") or {}).get("loc") != "orig" else PILL)
        txt_ink = (22, 46, 74) if _light(bg) and bg != PILL else WHITE
        ph, icon = int(58 * s2), int(44 * s2)
        tw = int(d.textlength(loc, font=fnt))
        pw = icon + tw + int(30 * s2)
        if lbox:
            x, y = int(lbox[0] * W), int(lbox[1] * H)
        else:
            x = _x(c, W, pw)
            y = int(H * ROWS.get(r, ROWS["u"])[0] - ph / 2)
        d.rounded_rectangle((x, y, x + pw, y + ph), int(14 * s2), fill=tuple(bg) + (255,))
        cx, cy, rr = x + int(26 * s2), y + int(ph * 0.4), max(3, int(9 * s2))  # 📍 шпилька
        d.line((cx, cy, cx, y + int(ph * 0.82)), fill=(70, 120, 150, 255), width=max(2, int(3 * s2)))
        d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=(225, 45, 45, 255))
        d.ellipse((cx - rr // 2 - 1, cy - rr // 2 - 1, cx - rr // 6, cy - rr // 6), fill=(255, 170, 170, 255))
        bb = d.textbbox((0, 0), loc, font=fnt)
        d.text((x + icon, y + (ph - (bb[3] - bb[1])) // 2 - bb[1]), loc, font=fnt, fill=txt_ink + (255,))

    who = (cfg.get("who") or "").strip().upper()
    wbox = boxes.get("who") if pos.get("who") == "old" else None
    s = min(W, H) / 1080
    if who and (wbox or pos.get("who") != "old"):
        r, c = (pos["who"] + "r")[0], (pos["who"] + "r")[1]
        s = (wbox[3] * H / 30 if wbox else s) * _k(cfg, "who")
        fnt = font(max(12, int(31 * s)))
        d = ImageDraw.Draw(out)
        txt = ": " + who
        ink = _rgb(cfg, "who")
        cam_w, cam_h = int(34 * s), int(24 * s)
        tw = int(d.textlength(txt, font=fnt))
        if wbox:  # той самий правий край і висота, що в старого напису
            x = int((wbox[0] + wbox[2]) * W) - (cam_w + int(4 * s) + tw)
            yc = int((wbox[1] + wbox[3] / 2) * H)
        else:
            x = _x(c, W, cam_w + int(4 * s) + tw)
            yc = int(H * ROWS.get(r, ROWS["t"])[0])
        bb = d.textbbox((0, 0), txt, font=fnt)
        ty = yc - (bb[3] - bb[1]) // 2 - bb[1]

        def draw_who(dr, fill):
            dr.text((x + cam_w + int(4 * s), ty), txt, font=fnt, fill=fill)
        if ink == WHITE:
            _shadow(out, draw_who, s)
        d = ImageDraw.Draw(out)
        bx, by = x, yc - cam_h // 2  # 🎥 камера
        d.rounded_rectangle((bx, by, bx + int(cam_w * 0.72), by + cam_h), max(2, int(4 * s)), fill=(175, 185, 195, 255))
        d.polygon([(bx + int(cam_w * 0.74), yc), (bx + cam_w, by + int(2 * s)), (bx + cam_w, by + cam_h - int(2 * s))], fill=(175, 185, 195, 255))
        d.ellipse((bx + int(6 * s), by + int(6 * s), bx + int(18 * s), by + int(18 * s)), fill=(90, 100, 110, 255))
        draw_who(d, ink + (255,))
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
