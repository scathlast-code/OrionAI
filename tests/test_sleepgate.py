"""😴 06.12: режим сну — фонова робота лише після пробудження; будильник кожні 2 год + до ранкових звітів і запланованого."""
import asyncio
import time

import sleepgate as g


def test_gate_open_in_always_and_after_touch():
    g.set_mode(lambda: "always")
    g._state["t"] = time.time() - 10_000
    assert g.awake()
    g.set_mode(lambda: "timer")
    assert not g.awake() and g.left() == 0
    g.touch()
    assert g.awake() and g.left() > 0
    g.set_mode(lambda: "always")


def test_idle_callbacks_run_once_when_closed():
    calls = []

    async def close():
        calls.append(1)
    g._idle.clear()
    g.on_idle(close)
    g.set_mode(lambda: "timer")
    g._state["t"] = time.time() - 10_000
    orig = asyncio.sleep

    async def fast(_s):
        await orig(0)

    async def run():
        asyncio.sleep, t = fast, None
        try:
            t = asyncio.ensure_future(g.watch())
            for _ in range(5):
                await orig(0)
        finally:
            t.cancel()
            asyncio.sleep = orig
    asyncio.run(run())
    g.set_mode(lambda: "always")
    g._idle.clear()
    assert calls == [1]


def test_before():
    assert g.before("07:30", 3) == "07:27" and g.before("00:01", 3) == "23:58"


def test_media_railway_hook():
    from plugins.media import media as M
    old = M.RAILWAY_LINE
    try:
        M.RAILWAY_LINE = lambda: "🚂 Railway: лишилось ≈$4.20 з $5.00"
        assert M._rw().endswith("$5.00") and M._rw().startswith("\n")
        M.RAILWAY_LINE = lambda: ""
        assert M._rw() == ""
    finally:
        M.RAILWAY_LINE = old
