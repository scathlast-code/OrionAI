"""🎙 Озвучка й субтитри YouTube: доріжки, субтитри (автора / автоматичні / автопереклад), назви мов, екрани вибору."""
import asyncio
import types

from plugins.media import ytlang as YL

INFO = {
    "title": "Тест", "duration": 300, "language": "en",
    "formats": [
        {"format_id": "1", "acodec": "opus", "vcodec": "none", "language": "en", "format_note": "English original (default), medium"},
        {"format_id": "2", "acodec": "opus", "vcodec": "none", "language": "uk", "format_note": "Ukrainian, medium"},
        {"format_id": "3", "acodec": "opus", "vcodec": "none", "language": "de-DE", "format_note": "German dubbed-auto, low"},
        {"format_id": "4", "acodec": "none", "vcodec": "avc1", "height": 720},
    ],
    "subtitles": {"en": [{}], "pl": [{}], "live_chat": [{}]},
    "automatic_captions": {"en-orig": [{}], "en": [{}], "uk": [{}], "fr": [{}], "ja": [{}]},
}
BARE = {"title": "Без нічого", "duration": 60, "formats": [{"acodec": "opus", "vcodec": "none"}], "subtitles": {}, "automatic_captions": {}}
MULTI_NO_ORIG = {"formats": [{"acodec": "opus", "language": "en"}, {"acodec": "opus", "language": "es"}]}


def test_tracks_and_subs():
    tr = YL.audio_tracks(INFO)
    assert [t["code"] for t in tr] == ["en", "uk", "de"] and tr[0]["orig"] and tr[2]["auto"]
    assert YL.original_audio(INFO) == "en" and not YL.need_audio_choice(INFO)
    assert YL.need_audio_choice(MULTI_NO_ORIG)
    assert YL.sub_kind(INFO, "en") == "own" and YL.sub_kind(INFO, "uk") == "tr" and YL.sub_kind(INFO, "it") == ""
    assert YL.sub_keys(INFO, ["en", "uk", "it"]) == "en,uk"  # мови без субтитрів — не в yt-dlp (їх робить нейромережа)
    assert any("Субтитрів немає навіть автоматичних" in x for x in YL.summary(BARE))
    assert "🟥" == YL.flag("ru")  # без прапора держави-агресора


def test_parse_lang():
    assert YL.parse_lang("Англійська") == "en" and YL.parse_lang("english") == "en"
    assert YL.parse_lang("італійською") == "it" and YL.parse_lang("pt-BR") == "pt" and YL.parse_lang("iw") == "he"
    assert YL.parse_lang("клінгонська") == ""
    assert YL.srt([(0.0, 1.5, "Привіт")]).startswith("1\n00:00:00,000 --> 00:00:01,500\nПривіт")


def _plugin():
    from plugins.media import Plugin
    from plugins.media.media import Options
    p = Plugin.__new__(Plugin)
    prefs = {}
    p.pref = lambda chat, k, d=None: prefs.get(k, d)
    p.set_pref = lambda chat, k, v: prefs.__setitem__(k, v)
    p.cb = lambda *a: ":".join(["m", "pl", "med"] + [str(x) for x in a if x != ""])
    p.ask = lambda *a, **k: None
    p.busy = lambda chat: False
    p.in_app = lambda: False
    started = []
    p._bg = lambda chat, coro: (started.append(coro), coro.close())
    item = types.SimpleNamespace(info=INFO, title="Тест", index=None, engine="yt")
    job = types.SimpleNamespace(token="t1", items=[item], options=Options(), url="https://youtu.be/abcdefghijk")
    return p, job, started


def btns(screen):
    return [(t, d) for r in screen[1] for t, d in r]


def test_flow_audio_and_two_sub_langs():
    p, job, started = _plugin()
    t, rows = p.yl_main(1, job)
    assert "Пропустити" in str(rows) and "Озвучки:" in t
    _, scr = asyncio.run(p.yl_route(1, job, "m", "av2"))
    assert any("EN ★" in b for b, _ in btns(scr)) and any(d.endswith(":an") for _, d in btns(scr))
    _, scr = asyncio.run(p.yl_route(1, job, "a", "uk"))  # українська доріжка є на YouTube
    assert "Мова субтитрів" in scr[0]
    asyncio.run(p.yl_route(1, job, "s", "en"))
    _, scr = asyncio.run(p.yl_route(1, job, "s", "it"))  # італійських немає — 🧠 нейромережею
    assert any("Далі" in b for b, _ in btns(scr))
    _, scr = asyncio.run(p.yl_route(1, job, "ok", ""))
    assert "нейромережа" in scr[0] and "англійська" in scr[0]
    asyncio.run(p.yl_route(1, job, "go", ""))
    assert job.options.audio == "uk" and job.options.sub_keys == "en" and started
    assert p.yl(job)["neural_s"] == ["it"]


def test_skip_absent_when_choice_required_and_typed_language():
    p, job, _ = _plugin()
    job.items[0].info = MULTI_NO_ORIG
    assert "Пропустити" not in str(p.yl_main(1, job)[1])
    job.items[0].info = INFO
    asyncio.run(p.yl_route(1, job, "m", "a"))
    toast, scr = p.yl_text(1, job, "yla", "японська")  # доріжки немає, голос edge-tts є → нейроозвучка
    assert p.yl(job)["neural_a"] and p.yl(job)["a"] == "ja" and "Перед завантаженням" in scr[0]
    toast, scr = p.yl_text(1, job, "yla", "клінгонська")
    assert "Не впізнав" in scr[0] and "Чому" in scr[0]


def test_bare_video_offers_own_subs():
    p, job, _ = _plugin()
    job.items[0].info = BARE
    asyncio.run(p.yl_route(1, job, "m", "s"))
    _, scr = asyncio.run(p.yl_route(1, job, "s", "uk"))
    _, scr = asyncio.run(p.yl_route(1, job, "s", "en"))  # кілька мов — можна, якщо робить нейромережа
    assert p.yl(job)["neural_s"] == ["uk", "en"] and "немає навіть автоматичних" in scr[0]


def test_neural_path_sends_srt_and_dub(monkeypatch, tmp_path):
    from plugins.media import media as M
    p, job, _ = _plugin()
    sent, notes = [], []

    class Bot:
        async def send_document(self, chat, f, filename="", caption=""):
            sent.append(filename)

    class Host:
        bot = staticmethod(lambda: Bot())
        async def ask_ai(self, *a, **k):
            return "1. Привіт", "m"
        async def notify(self, chat, text, rows=None):
            notes.append(text)
    p.host = Host()

    async def status(chat, msg, text, rows=None):
        return None
    p._status = status

    async def send_doc(chat, path, caption=""):
        sent.append(path.name)
    p.send_doc = send_doc

    async def fetch(item, source, o, work, progress=None):
        f = work / "v.mp4"; f.write_bytes(b"x")
        return f, [], item.info

    async def recognize(path, work):
        return [(0.0, 1.0, "Hello")], "groq_stt"

    async def dub(path, segs, code, work):
        f = work / f"dub_{code}.mp4"; f.write_bytes(b"y")
        return f
    monkeypatch.setattr(M, "fetch", fetch)
    monkeypatch.setattr(YL, "recognize", recognize)
    monkeypatch.setattr(YL, "dub", dub)
    asyncio.run(p.yl_neural(1, job, dub="uk", subs=["uk", "pl"]))
    assert sent == ["subtitles_uk.srt", "subtitles_pl.srt", "dub_uk.mp4"] and not notes

    async def bad(path, work):
        raise RuntimeError("мовлення не розпізнано")
    monkeypatch.setattr(YL, "recognize", bad)
    asyncio.run(p.yl_neural(1, job, dub="", subs=["uk"]))
    assert notes and "Чому" in notes[-1] and "мовлення не розпізнано" in notes[-1]
    job.items[0].info = dict(INFO, duration=3 * 3600)
    asyncio.run(p.yl_neural(1, job, dub="uk"))
    assert "Нейромережею не зроблю" in notes[-1]


def test_fetch_uses_exact_sub_keys(monkeypatch, tmp_path):
    from plugins.media import media as M
    seen = {}

    async def run(*args, **kw):
        seen["args"] = args
        (tmp_path / "media.mp4").write_bytes(b"v")
        (tmp_path / "media.en.srt").write_text("1\n")
    monkeypatch.setattr(M, "run", run)
    monkeypatch.setattr(M, "allow_extractor", lambda info: None)

    async def ok(*a, **k):
        return True
    monkeypatch.setattr(M, "has_audio", ok)
    item = types.SimpleNamespace(info={"webpage_url": "https://example.com/v", "title": "T"}, title="T", index=None, engine="yt")
    o = M.Options(sub_keys="en,uk")
    monkeypatch.setattr(M, "check_url", ok)
    monkeypatch.setattr(M, "same_media", lambda s, i: True)
    path, tracks, _ = asyncio.run(M.fetch(item, "https://example.com/v", o, tmp_path))
    a = seen["args"]
    assert a[a.index("--sub-langs") + 1] == "en,uk" and "--convert-subs" in a and tracks


def test_dub_mix_with_ffmpeg(monkeypatch, tmp_path):
    import shutil, subprocess
    if not shutil.which("ffmpeg"):
        return
    src = tmp_path / "in.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=green:s=160x120:d=4", "-f", "lavfi",
                    "-i", "sine=f=440:d=4", "-shortest", "-c:v", "libx264", "-c:a", "aac", str(src)], check=True)

    async def tts(text, code):
        out = tmp_path / f"t{len(text)}.mp3"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=880:d=0.5", str(out)], check=True)
        return out.read_bytes()
    monkeypatch.setattr(YL, "tts_mp3", tts)
    segs = [(0.2 * i, 0.2 * i + 0.4, "x" * (i + 1)) for i in range(45)]  # >40 — дві пачки
    out = asyncio.run(YL.dub(src, segs, "uk", tmp_path))
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(out)],
                           capture_output=True, text=True).stdout
    assert "video" in probe and "audio" in probe
