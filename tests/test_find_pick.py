"""Спершу знайти → обрати одну чи кілька знахідок → розмір → лише тоді пише."""
import asyncio
from tests.test_plugins_newsroom import make_host
from plugins.newsroom import Plugin as News


def test_pick_then_size(tmp_path):
    host, bot, _ = make_host(tmp_path, lambda p, n: "{}")
    p = News(host)
    ids = [p.desk.add_find("mode", "hot-1", {"title": f"Подія {i} про довкілля й енергетику", "url": f"https://x.ua/{i}", "source": "x.ua",
                                             "published": 0, "snippet": "s"}) for i in range(3)]
    ids = [i for i in ids if i]
    t, rows = p.finds_screen("mode", "hot-1")
    flat = [b for r in rows for b in r]
    assert any(b[0].startswith("☐") for b in flat) and not any("Написати з обраних" in b[0] for b in flat)
    calls = []
    p.compose = lambda *a, **k: calls.append(a) or asyncio.sleep(0)  # не писати по-справжньому
    p._bg = lambda coro: None
    run = lambda *args: asyncio.run(p.desk_route(1, args[0], list(args[1:])))  # noqa: E731
    _t, sc = run("Fp", str(ids[0]), "mode|hot-1|prio|0")
    _t, sc = run("Fp", str(ids[1]), "mode|hot-1|prio|0")
    assert any("Написати з обраних · 2" in b[0] for r in sc[1] for b in r)
    _t, sc = run("Fpw")
    assert "Якого розміру" in sc[0]
    _t, sc = run("Fpg", "news")
    assert "з 2 матеріалів" in sc[0] and p.picked() == []
    # категорія одразу шукає, а не просить розмір
    toast, sc = run("Dm", "hot")
    assert "шукаю" in sc[0] and "Що написати" not in sc[0]
