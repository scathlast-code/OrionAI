import asyncio

from plugins.media import vidpanel as V


def test_helpers():
    assert V.parse_numbered("1| Hello\n2| World\n9| x", 2) == {1: "Hello", 2: "World"}
    st = V.sub_style("lbi", "l", "t")
    assert "Italic=1" in st and "Bold=1" in st and "FontSize=18" in st and "Alignment=8" in st
    assert "palettegen" in " ".join(V.ffmpeg_fmt_args("gif")) and "-vn" in V.ffmpeg_fmt_args("mp3")


def test_panel_screens_and_settings(tmp_path):
    from plugins import Host
    from plugins.media import Plugin
    h = Host(data_dir=str(tmp_path), admins=lambda: [1], is_admin=lambda u: True)
    p = Plugin(h)
    tok = p.vid_new(1, "FILEID", "кліп.mp4", 1000, 5)
    t, rows = p.vid_screen(tok)
    labels = [b[0] for r in rows for b in r]
    for want in ("🗣 Розшифрувати голос", "🔤 Субтитри ▸", "🎵 Музика з відео ▸", "🔊 Увесь звук", "🔇 Без звуку",
                 "🔁 Інший формат ▸", "🏷 Лого GreenPost", "✍️ Текст і лого ▸"):
        assert want in labels, labels
    _x, (t, rows) = asyncio.run(p.route(None, None, 1, ["vp", tok, "sl", "en"]))
    assert "English" in t and any(b[0] == "● 🇬🇧 English" for r in rows for b in r)
    assert any(b[0].endswith("Російською") for r in rows for b in r)
    asyncio.run(p.route(None, None, 1, ["vp", tok, "sp", "t"]))
    asyncio.run(p.route(None, None, 1, ["vp", tok, "sf", "l"]))
    v = p._vids()[tok]
    assert (v["lang"], v["pos"], v["font"]) == ("en", "t", "l")
    _x, (t, rows) = asyncio.run(p.route(None, None, 1, ["vp", tok, "mus"]))
    assert any("Розпізнати музику" in b[0] for r in rows for b in r)
    v["music"] = {"segs": [{"artist": "A", "title": "Song1", "a": 0, "b": 20}, {"artist": "", "title": "Song2", "a": 40, "b": 60}]}
    t, rows = p.vid_mus_screen(tok)
    assert "Song1" in t and "Song2" in t and any(b[1].endswith(":ms:1:clean") for r in rows for b in r)
    assert tok in p.__dict__["_capu"]  # «✍️ Текст і лого» відкриває той самий файл у редакторі написів


def test_translate_keeps_timing():
    class P(V.VidPanelUI):
        pass
    p = P()

    async def ask_ai(prompt, **k):
        return "1| Привіт\n2| Світ", "m"
    p.host = type("H", (), {"ask_ai": staticmethod(ask_ai)})()
    out = asyncio.run(p.vid_translate([(0, 1, "Hello"), (1, 2, "World"), (2, 3, "!")], "uk"))
    assert out == [(0, 1, "Привіт"), (1, 2, "Світ"), (2, 3, "!")]


def test_downloaded_video_subtitles_use_same_screen(tmp_path):
    from plugins import Host
    from plugins.media import Plugin
    p = Plugin(Host(data_dir=str(tmp_path), admins=lambda: [1], is_admin=lambda u: True))
    job = type("J", (), {"token": "jt1", "items": [type("I", (), {"title": "Кліп"})()]})()
    p.job_by = lambda chat, t: job if t == "jt1" else None
    _x, (t, rows) = asyncio.run(p.route(None, None, 1, ["stu", "jt1", "subs"]))
    labels = [b[0] for r in rows for b in r]
    assert "Субтитри" in t and any(l.endswith("Російською") for l in labels) and "▶️ Зробити субтитри" in labels
