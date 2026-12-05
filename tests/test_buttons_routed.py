"""Кожна кнопка новинарні має дійти до свого обробника, а не мовчки відкрити головний екран.
Так губилися «💬 Гасла до свят і сезонів», «📋 Промт для іншого ШІ», «🔁 Іншою моделлю», вибір місяця плану й список днів."""
import asyncio
import glob
import pathlib
import re

from test_plugins_lists import news

ROOT = pathlib.Path(__file__).resolve().parents[1]
NEEDS_ARG = {"tg"}  # перемикачі, що без параметра й мають вести на головний екран


class Fallback(Exception):
    pass


def test_every_newsroom_button_is_routed(tmp_path):
    src = "\n".join(open(f, encoding="utf-8").read() for f in glob.glob(str(ROOT / "plugins/newsroom/*.py")))
    names = sorted(set(re.findall(r'self\.cb\(\s*"([A-Za-z0-9_]+)"', src)) - NEEDS_ARG)
    p, _ = news(tmp_path)

    def boom(*a, **k):
        raise Fallback()
    p.home = boom
    bad = []
    for n in names:
        try:
            asyncio.run(asyncio.wait_for(p.route(None, None, 1, [n]), 5))
        except Fallback:
            bad.append(n)
        except Exception:  # noqa: BLE001 — обробник є, просто без потрібних параметрів
            pass
    assert not bad, bad
