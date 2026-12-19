"""🈯 Переклад відео із заміною вшитих написів (мікс до ✂️ Монтажу).

Як працює (усе безкоштовно, без нових ключів):
1. Кадри відео беремо з кроком 1–5 с (не більше MAX_FRAMES), однакові поспіль не перевіряємо вдруге.
2. Кадри складаємо по 4 в одну картинку 2×2 і питаємо модель із зором Оріона (host.ask_ai з image): де написи і який текст.
3. Однакові написи в сусідніх кадрах зливаємо в проміжки часу; перекладаємо кожен унікальний напис ШІ одним запитом.
4. ffmpeg: місце старого напису розмиваємо, зверху — переклад (DejaVu Sans, кирилиця) на напівпрозорій підкладці, у той самий час.

Складнощі (задовге відео, рідкий крок кадрів) — попередження ДО спроби, і лише коли вони справді є.
"""
from __future__ import annotations

import asyncio
import base64
import difflib
import io
import json
import math
import re
from pathlib import Path

MAX_FRAMES = 120        # ≈30 запитів до моделі із зором (по 4 кадри)
MAX_MIN = 30            # довше — не беремося: крок кадрів був би завеликий
SLOW_MIN = 8            # довше — попереджаємо: крок кадрів рідший, короткі написи можна пропустити
MAX_OVERLAYS = 80       # більше замін ffmpeg за раз не тягне на 0,5 ГБ пам'яті — лишаємо найдовші
TILE_W = 640
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def step_for(dur):
    """Крок між кадрами, с: якомога частіше, але не більше MAX_FRAMES кадрів."""
    return float(max(1, math.ceil(max(dur, 1) / MAX_FRAMES)))


def warn_text(items, block):
    """Екран «⚠️ Складнощі» — ДО спроби і лише коли складнощі справді є."""
    from html import escape as esc
    lines = ["⛔️ <b>Цього не зроблю</b>" if block else "⚠️ <b>Перед початком: є складнощі</b>", ""]
    for what, why, tip in items:
        lines += [f"<b>{esc(what)}</b>", f"<i>Чому:</i> {esc(why)}", f"<i>Що зробити:</i> {esc(tip)}", ""]
    if not block:
        lines.append("Можна все одно спробувати — або повернутися.")
    return "\n".join(lines).strip()


def difficulties(dur, has_video=True, ai=True):
    """-> (блокує, [(що, чому, що зробити)]). Порожньо — складнощів немає: бот нічого не каже й робить."""
    items, block = [], False
    if not has_video:
        return True, [("🎞 Це не відео", "написи бувають лише в кадрі", "надішліть у Монтаж відео")]
    if not ai:
        block = True
        items.append(("🤖 Немає моделі ШІ", "написи читає й перекладає модель із зором, а жодна зараз не відповідає",
                      "спробуйте за кілька хвилин (/limits)"))
    if dur > MAX_MIN * 60:
        block = True
        items.append((f"⏱ Відео задовге — {int(dur) // 60} хв", f"безкоштовних запитів до моделі із зором вистачає на ~{MAX_MIN} хв відео",
                      "виріжте потрібний шматок («✂️ Вирізати фрагмент») і перекладіть його"))
    elif dur > SLOW_MIN * 60:
        st = step_for(dur)
        items.append((f"⏱ Довге відео — {int(dur) // 60} хв", f"кадри перевірятимуться раз на {st:.0f} с: написи, що з'являються "
                      f"коротше, можна пропустити; триватиме ~{max(3, int(dur) // 120)} хв",
                      "можна все одно спробувати або перекласти коротший шматок"))
    return block, items


# ---------------------------------------------------------------- кадри
async def frames(path, dur, work):
    """-> [(час, Path jpg)] з кроком step_for(dur)."""
    from .maker import _ff
    st = step_for(dur)
    out = Path(work) / "vt_frames"
    out.mkdir(exist_ok=True)
    await _ff("-i", str(path), "-vf", f"fps=1/{st},scale={TILE_W}:-2", "-q:v", "4", str(out / "f%04d.jpg"), timeout=900)
    files = sorted(out.glob("f*.jpg"))[:MAX_FRAMES]
    return [(min(i * st + st / 2, max(dur - 0.1, 0)), f) for i, f in enumerate(files)], st


def _thumb(p):
    from PIL import Image
    with Image.open(p) as im:
        return list(im.convert("L").resize((48, 27)).tobytes())


def same_frame(a, b, tol=3.0):
    """Кадри майже однакові (той самий напис) — вдруге не питаємо модель."""
    return bool(a) and bool(b) and sum(abs(x - y) for x, y in zip(a, b)) / len(a) < tol


def grid(paths):
    """До 4 кадрів → одна картинка 2×2 (JPEG, base64), розмір плитки."""
    from PIL import Image
    ims = [Image.open(p).convert("RGB") for p in paths]
    w, h = ims[0].size
    g = Image.new("RGB", (w * 2, h * 2), "black")
    for k, im in enumerate(ims):
        g.paste(im.resize((w, h)), ((k % 2) * w, (k // 2) * h))
    buf = io.BytesIO()
    g.save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode(), (w, h)


PROMPT = ("На зображенні {n} кадр(и) одного відео сіткою 2×2 (зліва направо, згори вниз: 1, 2, 3, 4). Для КОЖНОГО кадру знайди написи, "
          "розраховані на глядача: вшиті субтитри, заголовки, підписи, титри, текст на табличках у кадрі. Пропусти логотипи, "
          "вотермарки, дрібний нерозбірливий текст і номерні знаки. Координати — у межах СВОГО кадру, від 0 до 1000: [x0, y0, x1, y1]. "
          'Відповідь — лише JSON: {{"frames":[{{"i":1,"items":[{{"box":[x0,y0,x1,y1],"text":"дослівно"}}]}}]}}. Кадр без написів — "items":[].')


def parse_boxes(txt, n):
    """Відповідь моделі → {номер кадру 1..n: [(box 0..1 як (x0,y0,x1,y1), text)]}. Зламаний JSON — порожньо."""
    m = re.search(r"\{.*\}", txt or "", re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except ValueError:
        data = {}
    out = {i: [] for i in range(1, n + 1)}
    for fr in data.get("frames") or []:
        i = fr.get("i")
        if not isinstance(i, int) or i not in out:
            continue
        for it in fr.get("items") or []:
            b, t = it.get("box"), (it.get("text") or "").strip()
            if not t or not isinstance(b, list) or len(b) != 4:
                continue
            try:
                x0, y0, x1, y1 = (max(0.0, min(1.0, float(v) / 1000)) for v in b)
            except (TypeError, ValueError):
                continue
            if x1 - x0 > 0.01 and y1 - y0 > 0.01:
                out[i].append(((x0, y0, x1, y1), t))
    return out


async def read_texts(ask, shots):
    """[(час, jpg)] → [(час, [(box, text)])]. Однакові кадри поспіль — результат попереднього."""
    seen, todo, res = None, [], {}
    thumbs = [_thumb(p) for _t, p in shots]
    for k, th in enumerate(thumbs):
        if seen is not None and same_frame(thumbs[seen], th):
            res[k] = seen  # посилання на кадр із тим самим вмістом
        else:
            todo.append(k)
            seen = k
    for j in range(0, len(todo), 4):
        part = todo[j:j + 4]
        img, _wh = grid([shots[k][1] for k in part])
        txt, _m = await asyncio.wait_for(ask(PROMPT.format(n=len(part)), image=img, label="🈯 Написи у відео"), 180)
        got = parse_boxes(txt, len(part))
        for n, k in enumerate(part, 1):
            res[k] = got[n]
    out = []
    for k, (t, _p) in enumerate(shots):
        v = res.get(k, [])
        out.append((t, res[v] if isinstance(v, int) else v))
    return out


def _iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter or 1)


def _like(a, b):
    return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio() >= 0.8


def tracks(found, step, dur):
    """[(час, [(box, text)])] → [{start, end, box, text}]: той самий напис у сусідніх кадрах — один проміжок."""
    live, done = [], []
    for t, items in found:
        nxt = []
        for box, text in items:
            hit = next((tr for tr in live if _iou(tr["box"], box) > 0.4 and _like(tr["text"], text)), None)
            if hit:
                live.remove(hit)
                hit["end"] = t + step / 2
                hit["box"] = tuple(max(a, b) if i >= 2 else min(a, b) for i, (a, b) in enumerate(zip(hit["box"], box)))
                if len(text) > len(hit["text"]):
                    hit["text"] = text
                nxt.append(hit)
            else:
                nxt.append({"start": max(0.0, t - step / 2), "end": t + step / 2, "box": box, "text": text})
        done += live
        live = nxt
    done += live
    for tr in done:
        tr["end"] = min(tr["end"], dur or tr["end"])
    return sorted((tr for tr in done if tr["end"] - tr["start"] > 0.2), key=lambda x: x["start"])


async def translate(ask, texts, lang_name):
    """Унікальні написи → {оригінал: переклад}. Уже цією мовою — як є."""
    uniq = list(dict.fromkeys(texts))
    out = {}
    for k in range(0, len(uniq), 50):
        chunk = uniq[k:k + 50]
        src = "\n".join(f"{i}. {t.replace(chr(10), ' / ')}" for i, t in enumerate(chunk, 1))
        txt, _m = await asyncio.wait_for(ask(
            f"Переклади кожен напис з відео {lang_name} мовою. Коротко, приблизно тієї ж довжини — переклад стане на місце "
            "напису в кадрі. Імена, назви брендів і числа не змінюй. «/» — перенос рядка, збережи його. "
            f"Якщо напис уже цією мовою — лиши як є. Відповідь — лише рядки «N. переклад», стільки ж рядків.\n\n{src}",
            system="Ти — перекладач написів для відео.", label="🈯 Переклад написів"), 180)
        got = dict(re.findall(r"(?m)^\s*(\d+)[.)]\s*(.+?)\s*$", txt or ""))
        out.update({t: got.get(str(i), t).replace(" / ", "\n") for i, t in enumerate(chunk, 1)})
    return out


# ---------------------------------------------------------------- малювання
def plate(text, w, h, font=FONT):
    """PNG розміром w×h: переклад, підібраний за розміром, білий із темним контуром на напівпрозорій підкладці."""
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=max(2, h // 8), fill=(0, 0, 0, 115))

    def load(sz):
        try:
            return ImageFont.truetype(font, sz)
        except OSError:
            return ImageFont.load_default()

    def wrap(f):
        lines = []
        for para in text.split("\n"):
            cur = ""
            for word in para.split():
                test = (cur + " " + word).strip()
                if d.textlength(test, font=f) <= w * 0.94 or not cur:
                    cur = test
                else:
                    lines.append(cur)
                    cur = word
            lines.append(cur)
        return lines
    size = max(8, int(h * 0.8))
    while size > 8:
        f = load(size)
        lines = wrap(f)
        lh = int(size * 1.18)
        if lh * len(lines) <= h * 0.96 and all(d.textlength(x, font=f) <= w * 0.96 for x in lines):
            break
        size -= 1
    f, lines, lh = load(size), wrap(load(size)), int(size * 1.18)
    y = (h - lh * len(lines)) // 2
    for line in lines:
        x = (w - d.textlength(line, font=f)) / 2
        d.text((x, y), line, font=f, fill="white", stroke_width=max(1, size // 12), stroke_fill="black")
        y += lh
    return im


def _even(v):
    return max(2, int(v) // 2 * 2)


async def render(path, trs, work, vw, vh):
    """Розмити старі написи й накласти переклади у їхній час. trs: [{start,end,box,text}] (text — переклад)."""
    from .maker import _ff
    work = Path(work)
    ins, fc, cur = [], [], "[0:v]"
    for k, tr in enumerate(trs):
        x0, y0, x1, y1 = tr["box"]
        pad = 0.01
        x, y = _even(max(0, (x0 - pad) * vw)), _even(max(0, (y0 - pad) * vh))
        w, h = _even(min(vw - x, (x1 - x0 + 2 * pad) * vw)), _even(min(vh - y, (y1 - y0 + 2 * pad) * vh))
        png = work / f"vt_{k}.png"
        plate(tr["text"], w, h).save(png)
        ins += ["-i", str(png)]
        en = f"between(t,{tr['start']:.2f},{tr['end']:.2f})"
        r = max(2, min(w, h) // 4)
        fc.append(f"[0:v]crop={w}:{h}:{x}:{y},boxblur={r}:3[b{k}]")
        fc.append(f"{cur}[b{k}]overlay={x}:{y}:enable='{en}'[u{k}]")
        fc.append(f"[u{k}][{k + 1}:v]overlay={x}:{y}:enable='{en}'[v{k}]")
        cur = f"[v{k}]"
    out = work / "translated.mp4"
    if not trs:
        raise RuntimeError("у відео не знайшлося написів для перекладу")
    script = work / "vt_filter.txt"
    script.write_text(";".join(fc))
    await _ff("-i", str(path), *ins, "-filter_complex_script", str(script), "-map", cur, "-map", "0:a?",
              "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-c:a", "copy", str(out), timeout=1800)
    return out


async def video_size(path):
    proc = await asyncio.create_subprocess_exec("ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                                "stream=width,height", "-of", "csv=p=0", str(path), stdout=asyncio.subprocess.PIPE)
    out, _e = await proc.communicate()
    m = re.match(r"(\d+),(\d+)", out.decode().strip())
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


async def translate_video(ask, path, dur, lang_name, work, progress=None):
    """Увесь конвеєр. -> (шлях до відео, [(оригінал, переклад)], скільки замін пропущено через межу)."""
    if not ask:
        raise RuntimeError("немає моделі ШІ, щоб прочитати й перекласти написи")
    vw, vh = await video_size(path)
    if not vw:
        raise RuntimeError("не вдалося прочитати розмір кадру — схоже, це не відео")
    shots, step = await frames(path, dur, work)
    if progress:
        await progress(f"🔎 Читаю написи на {len(shots)} кадрах…")
    found = await read_texts(ask, shots)
    trs = tracks(found, step, dur)
    if not trs:
        raise RuntimeError("у відео не знайшлося написів для перекладу (модель їх не побачила)")
    dropped = 0
    if len(trs) > MAX_OVERLAYS:
        keep = sorted(trs, key=lambda x: x["end"] - x["start"], reverse=True)[:MAX_OVERLAYS]
        dropped = len(trs) - len(keep)
        trs = sorted(keep, key=lambda x: x["start"])
    if progress:
        await progress(f"🈯 Перекладаю {len(trs)} написів…")
    tr = await translate(ask, [x["text"] for x in trs], lang_name)
    pairs = [(x["text"], tr.get(x["text"], x["text"])) for x in trs]
    trs = [dict(x, text=tr.get(x["text"], x["text"])) for x in trs]
    if progress:
        await progress("🎬 Замінюю написи у відео…")
    out = await render(path, trs, work, vw, vh)
    return out, pairs, dropped


# ---------------------------------------------------------------- фото
PHOTO_PROMPT = ("Знайди на фото написи, нанесені поверх зображення: підписи, заголовки, вшиті субтитри, текст на плашках і банерах. "
                "Природний текст у самій сцені (вивіски, татуювання, упаковка, номерні знаки), логотипи й вотермарки — пропусти. "
                "Координати від 0 до 1000: [x0, y0, x1, y1]. "
                'Відповідь — лише JSON: {"frames":[{"i":1,"items":[{"box":[x0,y0,x1,y1],"text":"дослівно"}]}]}. Без написів — "items":[].')


def paint(im, trs):
    """Pillow: розмиває місця старих написів і ставить переклади; решта фото — без змін. trs: [{box, text}]."""
    from PIL import ImageFilter
    im = im.convert("RGB")
    vw, vh = im.size
    for tr in trs:
        x0, y0, x1, y1 = tr["box"]
        pad = 0.01
        x, y = int(max(0, (x0 - pad) * vw)), int(max(0, (y0 - pad) * vh))
        w, h = int(min(vw - x, (x1 - x0 + 2 * pad) * vw)), int(min(vh - y, (y1 - y0 + 2 * pad) * vh))
        if w < 4 or h < 4:
            continue
        patch = im.crop((x, y, x + w, y + h)).filter(ImageFilter.GaussianBlur(max(2, min(w, h) // 4)))
        im.paste(patch, (x, y))
        p = plate(tr["text"], w, h)
        im.paste(p, (x, y), p)
    return im


async def translate_photo(ask, path, lang_name, work):
    """Фото → (шлях до перекладеного фото, [(оригінал, переклад)]). Розмір і решта фото — як були."""
    from PIL import Image
    if not ask:
        raise RuntimeError("немає моделі ШІ, щоб прочитати й перекласти написи")
    with Image.open(path) as src:
        im = src.convert("RGB")
    buf = io.BytesIO()
    small = im.copy()
    small.thumbnail((1600, 1600))
    small.save(buf, "JPEG", quality=88)
    txt, _m = await asyncio.wait_for(ask(PHOTO_PROMPT, image=base64.b64encode(buf.getvalue()).decode(), label="🈯 Написи на фото"), 180)
    items = parse_boxes(txt, 1)[1]
    if not items:
        raise RuntimeError("на фото не знайшлося нанесених написів для перекладу (модель їх не побачила)")
    tr = await translate(ask, [t for _b, t in items], lang_name)
    pairs = [(t, tr.get(t, t)) for _b, t in items]
    out = Path(work) / "translated.png"
    paint(im, [{"box": b, "text": tr.get(t, t)} for b, t in items]).save(out)
    return out, pairs


# ---------------------------------------------------------------- екрани (мікс до Монтажу)
VT_LANGS = {"uk": ("🇺🇦 Українська", "українською"), "en": ("🇬🇧 Англійська", "англійською"), "pl": ("🇵🇱 Польська", "польською"),
            "de": ("🇩🇪 Німецька", "німецькою"), "fr": ("🇫🇷 Французька", "французькою"), "es": ("🇪🇸 Іспанська", "іспанською")}


class VTextUI:
    """✂️ Монтаж → 🈯 Перекласти написи у відео."""

    def vt_screen(self, chat):
        s = self.mt_state(chat)
        lang = s.setdefault("vt", "uk")
        rows = [[(("✅ " if k == lang else "▫️ ") + v[0], self.cb("mt", "vtl", k)) for k, v in list(VT_LANGS.items())[i:i + 3]]
                for i in range(0, len(VT_LANGS), 3)]
        kinds = {f["kind"] for f in s["files"]}
        if "video" in kinds:
            rows.append([("🈯 Перекласти написи в останньому відео", self.cb("mt", "vtgo"))])
        if "photo" in kinds:
            rows.append([("🖼 Перекласти написи на останньому фото", self.cb("mt", "vtp"))])
        rows.append([("« Монтаж", self.cb("mt"))])
        return ("🈯 <b>Переклад написів у відео й на фото</b>\n\nБот прочитає вшиті субтитри, заголовки й підписи в кадрі, перекладе їх і поставить "
                "переклад на місце оригіналу в той самий час (старий напис розмивається). Природний текст у кадрі (вивіски, татуювання) не чіпає, решта кадру лишається як була. На фото — так само. Звук не змінюється — озвучити можна "
                "окремо через «🗣 Озвучка іншою мовою». Мова перекладу:"), rows

    def vt_warn(self, dur, has_video):
        return difficulties(dur, has_video, ai=bool(getattr(getattr(self, "host", None), "ask_ai", None)))

    async def vt_route(self, chat, x, y):
        s = self.mt_state(chat)
        vids = [i for i, f in enumerate(s["files"]) if f["kind"] == "video"]
        if x == "vt":
            return None, self.vt_screen(chat)
        if x == "vtl" and y in VT_LANGS:
            s["vt"] = y
            return None, self.vt_screen(chat)
        if x == "vtp":
            pics = [i for i, f in enumerate(s["files"]) if f["kind"] == "photo"]
            if not pics:
                return "Спершу надішліть фото", self.vt_screen(chat)
            self.mt_run(chat, self.mt_vphoto(chat, pics[-1], s.get("vt", "uk")), "Переклад написів на фото")
            return "🖼 Перекладаю…", self.mt_screen(chat, "🖼 Читаю й перекладаю написи — фото прийде окремим повідомленням (і файлом без стиснення).")
        if x in ("vtgo", "vty"):
            if not vids:
                return "Спершу надішліть відео", self.vt_screen(chat)
            f = s["files"][vids[-1]]
            if x == "vtgo":
                block, items = self.vt_warn(float(f.get("dur") or 0), True)
                if items:
                    rows = ([] if block else [[("▶️ Все одно перекласти", self.cb("mt", "vty"))]]) + [[("« Назад", self.cb("mt", "vt"))]]
                    return "⚠️ Є складнощі", (warn_text(items, block), rows)
            self.mt_run(chat, self.mt_vtext(chat, vids[-1], s.get("vt", "uk")), "Переклад написів")
            return "🈯 Перекладаю…", self.mt_screen(chat, "🈯 Читаю й перекладаю написи — готове відео прийде окремим повідомленням.")
        return None, self.vt_screen(chat)

    async def mt_vtext(self, chat, idx, lang):
        import tempfile
        from plugins import esc
        f = self.mt_state(chat)["files"][idx]
        work = Path(tempfile.mkdtemp(prefix="vt_"))
        bot = self.host.bot()
        msg = await bot.send_message(chat, "🈯 Беру кадри…")

        async def progress(text):
            try:
                await msg.edit_text(text)
            except Exception:  # noqa: BLE001
                pass
        dur = float(f.get("dur") or 0)
        if not dur:
            from .maker import _probe
            dur, _v, _a = await _probe(f["path"])
        out, pairs, dropped = await translate_video(getattr(self.host, "ask_ai", None), f["path"], dur, VT_LANGS[lang][1], work, progress)
        cap = f"🈯 Написи {VT_LANGS[lang][1]} · «{f['name']}» · замін: {len(pairs)}"
        if dropped:
            cap += f"\n⚠️ Ще {dropped} коротких написів не замінено: за раз сервер тягне до {MAX_OVERLAYS} замін — переклад їх є у списку нижче."
        await self.mt_send(chat, out, "video", cap[:1000])
        listing = "\n".join(f"• {esc(a[:80])} → <b>{esc(b[:80])}</b>" for a, b in dict.fromkeys(pairs))
        await progress("✅ Готово")
        await bot.send_message(chat, f"🈯 <b>Що замінено</b>\n{listing}"[:3900], parse_mode="HTML")

    async def mt_vphoto(self, chat, idx, lang):
        import tempfile
        from plugins import esc
        f = self.mt_state(chat)["files"][idx]
        work = Path(tempfile.mkdtemp(prefix="vtp_"))
        out, pairs = await translate_photo(getattr(self.host, "ask_ai", None), f["path"], VT_LANGS[lang][1], work)
        bot = self.host.bot()
        cap = f"🖼 Написи {VT_LANGS[lang][1]} · «{f['name']}» · замін: {len(pairs)}"
        await self.mt_send(chat, out, "photo", cap)
        with open(out, "rb") as fh:
            await bot.send_document(chat, fh, filename="translated.png", caption="📄 Те саме фото файлом — без стиснення Telegram")
        listing = "\n".join(f"• {esc(a[:80])} → <b>{esc(b[:80])}</b>" for a, b in dict.fromkeys(pairs))
        await bot.send_message(chat, f"🖼 <b>Що замінено</b>\n{listing}"[:3900], parse_mode="HTML")
