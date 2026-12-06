import asyncio

from plugins.media import Plugin


def test_music_segments_and_lines():
    seg = Plugin.music_segments
    per = [(0, ("A", "Song1")), (20, ("A", "Song1")), (40, None), (60, ("B", "Song2")), (80, ("B", "Song2")), (100, ("A", "Song1"))]
    segs = seg(per, 115)
    assert [(g["title"], g["a"], g["b"]) for g in segs] == [("Song1", 0, 40), ("Song2", 60, 100), ("Song1", 100, 115)]
    p = Plugin.__new__(Plugin)
    p._esc = lambda t: t
    txt = Plugin.music_lines(p, "done", segs, 115)
    assert "0:00–0:40 A — Song1" in txt and "1:00–1:40 B — Song2" in txt and "1:40–1:55" in txt
    assert Plugin.music_lines(p, "done", [], 30).strip() == "🎵 Відео без музики"
    assert Plugin.music_lines(p, "unknown", [], 30) == ""  # перервано — про музику нічого не стверджуємо
    assert "без музики" in Plugin.music_lines(p, "skip", [], 30)
    whole = Plugin.music_lines(p, "done", [{"artist": "A", "title": "S", "a": 0, "b": 30}], 30)
    assert "–" not in whole.split("A — S")[0][-6:]  # пісня на все відео — без хронометражу


def test_ff_progress_reports(tmp_path):
    import subprocess
    from plugins.media.common import ff_progress
    src = tmp_path / "s.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25", "-t", "6", "-pix_fmt", "yuv420p", str(src)], check=True)
    seen = []

    async def cb(frac, left):
        seen.append(frac)
    asyncio.run(ff_progress(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vf", "hue=s=0", "-c:v", "libx264", "-preset", "ultrafast",
                             str(tmp_path / "o.mp4")], 6.0, cb))
    assert seen and seen[-1] >= 0.95 and (tmp_path / "o.mp4").stat().st_size > 1000
