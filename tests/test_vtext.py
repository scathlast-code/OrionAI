"""🈯 Переклад написів у відео: розбір відповіді моделі, злиття в проміжки, попередження лише за складнощів, повний конвеєр з ffmpeg."""
import asyncio
import json
import shutil
import subprocess
import types

from plugins.media import vtext as VT


def test_parse_and_tracks():
    txt = 'Ось: {"frames":[{"i":1,"items":[{"box":[100,800,900,900],"text":"Hello world"}]},{"i":2,"items":[]},' \
          '{"i":9,"items":[{"box":[0,0,10,10],"text":"x"}]}]}'
    got = VT.parse_boxes(txt, 2)
    assert got[1] == [((0.1, 0.8, 0.9, 0.9), "Hello world")] and got[2] == []
    assert VT.parse_boxes("не JSON", 1) == {1: []}
    box = (0.1, 0.8, 0.9, 0.9)
    found = [(1.0, [(box, "Hello world")]), (3.0, [(box, "Hello world!")]), (5.0, []), (7.0, [((0.1, 0.1, 0.5, 0.2), "Title")])]
    trs = VT.tracks(found, 2.0, 8.0)
    assert [(t["start"], t["end"], t["text"]) for t in trs] == [(0.0, 4.0, "Hello world!"), (6.0, 8.0, "Title")]


def test_difficulties_only_when_present():
    assert VT.difficulties(120) == (False, [])
    block, items = VT.difficulties(12 * 60)
    assert not block and "Довге відео" in items[0][0] and "раз на 6 с" in items[0][1]
    block, items = VT.difficulties(45 * 60)
    assert block and "задовге" in items[0][0]
    assert VT.difficulties(60, ai=False)[0]
    assert VT.step_for(60) == 1.0 and VT.step_for(1800) == 15.0


def test_plate_fits_text():
    im = VT.plate("Привіт, світе! Дуже довгий напис, що має поміститися", 300, 40)
    assert im.size == (300, 40) and im.getbbox()


def test_warning_screen_in_montage():
    from plugins.media import Plugin
    p = Plugin.__new__(Plugin)
    st = {"files": [{"kind": "video", "path": "/x.mp4", "name": "v", "dur": 15 * 60}]}
    p.mt_state = lambda chat: st
    p.cb = lambda *a: ":".join(str(x) for x in a)
    p.host = types.SimpleNamespace(ask_ai=lambda *a, **k: None)
    started = []
    p.mt_run = lambda chat, coro, label: (started.append(label), coro.close())
    p.mt_screen = lambda chat, note="": (note, [])
    toast, scr = asyncio.run(p.vt_route(1, "vtgo", None))
    assert "складнощі" in toast and "Все одно" in str(scr[1]) and not started
    asyncio.run(p.vt_route(1, "vty", None))
    assert started == ["Переклад написів"]
    st["files"][0]["dur"] = 60  # коротке — без попередження, одразу робить
    asyncio.run(p.vt_route(1, "vtgo", None))
    assert started == ["Переклад написів"] * 2


def test_pipeline_with_ffmpeg(tmp_path):
    if not shutil.which("ffmpeg"):
        return
    src = tmp_path / "in.mp4"
    font = VT.FONT
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=navy:s=320x180:d=4", "-f", "lavfi",
                    "-i", "sine=f=440:d=4", "-shortest", "-vf",
                    f"drawtext=fontfile={font}:text='Hello':fontcolor=white:fontsize=24:x=(w-tw)/2:y=140:enable='lt(t,2)'",
                    "-c:v", "libx264", "-c:a", "aac", str(src)], check=True)
    calls = []

    async def ask(prompt, image=None, system=None, label=None):
        calls.append(bool(image))
        if image:
            n = int(prompt.split("На зображенні ")[1].split(" ")[0])
            frames = [{"i": i, "items": [{"box": [300, 740, 700, 900], "text": "Hello"}] if i <= 2 else []} for i in range(1, n + 1)]
            return json.dumps({"frames": frames}), "m"
        return "1. Привіт", "m"
    out, pairs, dropped = asyncio.run(VT.translate_video(ask, src, 4.0, "українською", tmp_path))
    assert out.exists() and pairs == [("Hello", "Привіт")] and not dropped
    assert calls.count(True) == 1  # 4 кадри — один запит 2×2
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(out)],
                           capture_output=True, text=True).stdout
    assert "video" in probe and "audio" in probe


def test_photo_only_text_changes(tmp_path):
    from PIL import Image, ImageDraw, ImageChops
    src = tmp_path / "p.png"
    im = Image.new("RGB", (400, 200), "teal")
    ImageDraw.Draw(im).rectangle((0, 0, 60, 60), fill="orange")  # «решта фото» — має лишитися як була
    ImageDraw.Draw(im).text((150, 160), "SALE TODAY", fill="white")
    im.save(src)

    async def ask(prompt, image=None, **k):
        if image:
            return json.dumps({"frames": [{"i": 1, "items": [{"box": [350, 780, 700, 880], "text": "SALE TODAY"}]}]}), "m"
        return "1. РОЗПРОДАЖ СЬОГОДНІ", "m"
    out, pairs = asyncio.run(VT.translate_photo(ask, src, "українською", tmp_path))
    res = Image.open(out).convert("RGB")
    assert res.size == (400, 200) and pairs == [("SALE TODAY", "РОЗПРОДАЖ СЬОГОДНІ")]
    assert ImageChops.difference(res.crop((0, 0, 100, 100)), im.crop((0, 0, 100, 100))).getbbox() is None
    assert ImageChops.difference(res.crop((130, 150, 290, 180)), im.crop((130, 150, 290, 180))).getbbox()
