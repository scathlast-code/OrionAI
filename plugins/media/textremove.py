"""🧽 Прибрати чужі тексти з відео чи фото (заголовки, підписи, локації, автори, субтитри, водяні знаки-написи).

Тут ПРАЦЮЄ ШІ — але лише щоб ЗНАЙТИ, де написи (модель із зором бачить кадри й повертає рамки й текст).
Саме прибирання — звичайний ffmpeg delogo (домальовує фон із країв рамки) у потрібні секунди.
Знайдений текст можна взяти за основу своїх написів у «✍️ Написи й лого» (замінити на свої).
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
from pathlib import Path

log = logging.getLogger(__name__)

TXT_SYSTEM = ("Ти бачиш кадр відео чи фото. Знайди ВСІ написи, накладені редактором поверх зображення: заголовки, підписи, локацію, "
              "автора, субтитри, текстові водяні знаки й логотипи медіа. НЕ бери текст, що є на справжніх предметах у кадрі "
              "(вивіски, номери машин, одяг, шоломи, документи) і НЕ бери логотип GreenPost — це наше лого, його не чіпаємо. Відповідай лише JSON: "
              '{"texts":[{"box":[x,y,w,h],"text":"як написано","kind":"title|caption|location|author|subtitle|watermark"}]} — '
              "x, y, w, h — частки від ширини й висоти кадру (0–1), рамка щільно навколо напису. Немає — {\"texts\":[]}.")
KINDS = {"title": "заголовок", "caption": "підпис", "location": "локація", "author": "автор", "subtitle": "субтитри",
         "watermark": "водяний знак"}


def parse_texts(answer):
    """-> [(box, text, kind)] з відповіді ШІ."""
    m = re.search(r"\{.*\}", answer or "", re.S)
    if not m:
        return []
    try:
        d = json.loads(m.group(0))
    except ValueError:
        return []
    out = []
    for t in d.get("texts") or []:
        if not isinstance(t, dict):
            continue
        b = t.get("box")
        if not (isinstance(b, list) and len(b) == 4):
            continue
        try:
            x, y, w, h = (max(0.0, min(1.0, float(v))) for v in b)
        except (TypeError, ValueError):
            continue
        if w < 0.01 or h < 0.006 or w > 0.98 or h > 0.4:
            continue
        if re.sub(r"\W+", "", str(t.get("text") or "").lower()) in ("greenpost", "greenpostua", "грінпост"):
            continue  # наше лого GreenPost ніколи не прибираємо
        kind = str(t.get("kind") or "caption")
        out.append(((x, y, min(w, 1 - x), min(h, 1 - y)), str(t.get("text") or "").strip()[:200], kind if kind in KINDS else "caption"))
    return out


def _iou(a, b):
    ax2, ay2, bx2, by2 = a[0] + a[2], a[1] + a[3], b[0] + b[2], b[1] + b[3]
    iw, ih = max(0.0, min(ax2, bx2) - max(a[0], b[0])), max(0.0, min(ay2, by2) - max(a[1], b[1]))
    inter = iw * ih
    return inter / max(1e-9, a[2] * a[3] + b[2] * b[3] - inter)


def _norm(t):
    return re.sub(r"\W+", "", (t or "").lower())


def merge_hits(hits, times, duration):
    """hits: {час: [(box, text, kind)]} -> [{"box", "text", "kind", "a", "b"}] — один напис = одна рамка й проміжок часу."""
    groups = []
    for t in sorted(hits):
        for box, text, kind in hits[t]:
            g = next((g for g in groups if _iou(g["box"], box) > 0.3 or (_norm(text) and _norm(text) == _norm(g["text"]))), None)
            if g:
                x1, y1 = min(g["box"][0], box[0]), min(g["box"][1], box[1])
                x2, y2 = max(g["box"][0] + g["box"][2], box[0] + box[2]), max(g["box"][1] + g["box"][3], box[1] + box[3])
                g["box"] = (x1, y1, x2 - x1, y2 - y1)
                g["seen"].append(t)
                if len(text) > len(g["text"]):
                    g["text"] = text
            else:
                groups.append({"box": box, "text": text, "kind": kind, "seen": [t]})
    ts = sorted(times)
    for g in groups:
        first, last = min(g["seen"]), max(g["seen"])
        before = [t for t in ts if t < first]
        after = [t for t in ts if t > last]
        g["a"] = 0.0 if not before else round((before[-1] + first) / 2, 2)
        g["b"] = round(duration, 2) if not after else round((last + after[0]) / 2, 2)
        g.pop("seen")
    return groups


def sample_times(duration):
    if duration <= 0:
        return [0.0]
    base = [0.5, 1.5, 2.5, 4.0, duration * 0.3, duration * 0.55, duration * 0.8, duration - 0.4]
    out = []
    for t in base:
        t = round(max(0.0, min(duration - 0.1, t)), 2)
        if all(abs(t - u) > 0.7 for u in out):
            out.append(t)
    return sorted(out)


def delogo_chain(groups, width, height, video=True):
    """-> фільтр ffmpeg: delogo для кожного напису (на відео — лише в його секунди)."""
    parts = []
    for g in groups:
        x, y, w, h = g["box"]
        px, py = max(1, int(x * width) - 6), max(1, int(y * height) - 6)
        pw, ph = min(int(w * width) + 12, width - px - 2), min(int(h * height) + 12, height - py - 2)
        if pw < 4 or ph < 4:
            continue
        en = f":enable='between(t,{g['a']},{g['b']})'" if video else ""
        parts.append(f"delogo=x={px}:y={py}:w={pw}:h={ph}{en}")
    return ",".join(parts)


def main_text(groups):
    """Найпомітніший напис (заголовок чи найбільший) — щоб підставити у «✍️ Написи»."""
    pick = [g for g in groups if g["kind"] == "title"] or [g for g in groups if g["kind"] in ("caption", "subtitle")]
    if not pick:
        return ""
    return max(pick, key=lambda g: g["box"][2] * g["box"][3])["text"]


def found_hints(groups):
    h = {"head": main_text(groups)}
    for kind, key in (("location", "loc"), ("author", "who")):
        g = next((g for g in groups if g["kind"] == kind and g["text"]), None)
        if g:
            h[key] = re.sub(r"^[^\wА-Яа-яЇїІіЄєҐґ]+", "", g["text"]).strip()
    return {k: v for k, v in h.items() if v}


class TextRemover:
    """Міксин: знайти й прибрати написи з файлу."""

    async def find_texts(self, path, kind):
        """-> (написи, тривалість) — ШІ дивиться на кілька кадрів."""
        from .common import run
        from . import media as M
        dur = float(await self._duration(path) or 0) if kind == "video" else 0.0
        times = sample_times(dur) if kind == "video" else [0.0]
        tmp = Path(path).parent / f"_tf_{Path(path).stem[:20]}"
        tmp.mkdir(exist_ok=True)
        sem = asyncio.Semaphore(3)

        async def one(t):
            async with sem:
                f = tmp / f"{t:.2f}.jpg"
                try:
                    if kind == "video":
                        await run(*M.FF, "-ss", str(t), "-i", str(path), "-frames:v", "1", "-vf", "scale=768:-2", str(f), timeout=60)
                    else:
                        await run(*M.FF, "-i", str(path), "-vf", "scale=768:-2", str(f), timeout=60)
                    ans, _m = await asyncio.wait_for(self.host.ask_ai("Які написи накладені на цей кадр?", system=TXT_SYSTEM,
                                                                      label="🧽 Написи в кадрі", image=base64.b64encode(f.read_bytes()).decode()), 60)
                    return t, parse_texts(ans)
                except Exception:  # noqa: BLE001
                    log.info("textremove: кадр %s не перевірено", t, exc_info=True)
                    return t, []
        res = dict(await asyncio.gather(*(one(t) for t in times)))
        return merge_hits(res, times, dur), dur

    async def remove_texts(self, path, kind, groups, out):
        """Прибирає вибрані написи звичайним ffmpeg delogo -> шлях до чистого файлу."""
        from .common import run
        from . import media as M
        w, h = await self._probe_wh(path)
        vf = delogo_chain(groups, w or 1080, h or 1920, video=(kind == "video"))
        if not vf:
            return Path(path)
        if kind == "video":
            await run(*M.FF, "-i", str(path), "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                      "-c:a", "copy", "-movflags", "+faststart", str(out), timeout=1800)
        else:
            await run(*M.FF, "-i", str(path), "-vf", vf, "-q:v", "2", str(out), timeout=120)
        return Path(out)


def field_boxes(groups):
    """Рамки старих написів для полів редактора: 📰 заголовок, 📍 місце, 🎥 автор."""
    out = {}
    heads = [g for g in groups if g["kind"] == "title"] or [g for g in groups if g["kind"] in ("caption", "subtitle")]
    if heads:
        out["head"] = max(heads, key=lambda g: g["box"][2] * g["box"][3])
    for kind, key in (("location", "loc"), ("author", "who")):
        g = next((g for g in groups if g["kind"] == kind), None)
        if g:
            out[key] = g
    return out


def sample_ink(img, box):
    """Колір старого напису: найсвітліші чи найтемніші пікселі в рамці (текст контрастний до тла)."""
    W, H = img.size
    x, y, w, h = box
    crop = img.convert("RGB").crop((int(x * W), int(y * H), max(int(x * W) + 2, int((x + w) * W)), max(int(y * H) + 2, int((y + h) * H))))
    px = sorted(crop.getdata(), key=lambda p: sum(p))
    if not px:
        return (255, 255, 255)
    n = max(1, len(px) // 8)
    lo, hi = px[:n], px[-n:]
    mean = lambda ps: tuple(int(sum(c[i] for c in ps) / len(ps)) for i in range(3))  # noqa: E731
    mid = sum(sum(p) for p in px) / len(px) / 3
    bright = mean(hi)
    return bright if sum(bright) / 3 - mid > mid - sum(mean(lo)) / 3 or sum(bright) / 3 > 200 else mean(lo)


def sample_bg(img, box):
    """Колір тла напису (плашки): медіана пікселів рамки."""
    W, H = img.size
    x, y, w, h = box
    crop = img.convert("RGB").crop((int(x * W), int(y * H), max(int(x * W) + 2, int((x + w) * W)), max(int(y * H) + 2, int((y + h) * H))))
    px = sorted(crop.getdata(), key=lambda p: sum(p))
    return px[len(px) // 2] if px else (134, 201, 142)


def pill_color(img, box):
    """Колір підкладки старого напису, якщо вона була (тло рамки помітно відрізняється від кадру навколо), інакше None."""
    W, H = img.size
    rgb = img.convert("RGB")
    x, y, w, h = box
    x0, y0, x1, y1 = int(x * W), int(y * H), int((x + w) * W), int((y + h) * H)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    inside = sample_bg(rgb, box)
    m = max(4, int((y1 - y0) * 0.6))
    ring = []
    for xx, yy in ((x0 - m, y0), (x1 + m, y0), (x0, y0 - m), (x0, y1 + m), (x1, y1 + m), (x1, y0 - m)):
        if 0 <= xx < W and 0 <= yy < H:
            ring.append(rgb.getpixel((xx, yy)))
    if not ring:
        return None
    out = tuple(sorted(c[i] for c in ring)[len(ring) // 2] for i in range(3))
    dist = sum(abs(a - b) for a, b in zip(inside, out))
    return inside if dist > 90 else None
