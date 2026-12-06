import time
from plugins.media import Plugin


def _p():
    p = Plugin.__new__(Plugin)
    p.cb = lambda *a: ":".join(str(x) for x in a)
    return p


def test_recent_join_row_and_views():
    p = _p()
    assert p.join_row(1) == []
    p.recent_add(1, file_id="a", name="один")
    p.recent_add(1, job="tok", name="два")
    assert "Склеїти останні 2" in p.join_row(1)[0][0][0]
    t, rows = p.join_screen(1)
    labels = [b[0] for r in rows for b in r]
    assert "🌫 З переходами" in labels and "🔀 Порядок і обрізка" in labels
    assert p.is_view(["mt"]) and not p.is_view(["mt", "join", "seq"]) and not p.is_view(["jn", "fade"]) and p.is_view(["mt", "ord"])


def test_trim_parsing_keep_and_cut():
    p = _p()
    st = {"files": [{"kind": "video", "path": "/x.mp4", "name": "v", "dur": 60.0}]}
    p.mt_state = lambda c: st
    runs = []
    p.mt_run = lambda chat, coro, label: (runs.append(coro.cr_frame.f_locals["keep"]), coro.close())
    p.ask = lambda *a: None
    p.mt_order_screen = lambda c, n="": ("t", [])
    seen = []
    orig = Plugin.mt_trim

    async def fake(self, chat, idx, keep):
        seen.append(keep)
    Plugin.mt_trim = fake
    try:
        p.mt_trim_text(1, 0, "без 0:10-0:15, 0:40-0:45")
        p.mt_trim_text(1, 0, "0:05-0:20")
    finally:
        Plugin.mt_trim = orig
    assert runs == [[(0.0, 10.0), (15.0, 40.0), (45.0, 60.0)], [(5.0, 20.0)]]
