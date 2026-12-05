"""Прогрес роботи: етапи запам'ятовуються, у чаті — «✓ зроблено / ▸ зараз», для застосунку — частка й список кроків."""
import ast
import math
import pathlib
import re
import time
from html import escape as esc

SRC = pathlib.Path(__file__).resolve().parents[1] / "bot.py"


def _progress_cls():
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Progress")
    ns = {"time": time, "math": math, "re": re, "esc": esc, "secrets": __import__("secrets"),
          "typical_time": lambda t: None, "demarkdown": lambda x: x}
    exec(compile(ast.Module(body=[cls], type_ignores=[]), str(SRC), "exec"), ns)
    return ns["Progress"]


def test_steps_history_and_text():
    P = _progress_cls()
    p = P(None, 1, "Пишу статтю")
    p.step(1, 3, "Читаю джерела")
    p.step(1, 3, "Читаю джерела")  # повтор не дублюється
    p.step(2, 3, "Звіряю факти")
    assert [h[1] for h in p.history] == ["Читаю джерела", "Звіряю факти"]
    t = p._text()
    assert "✓ Читаю джерела" in t and "▸ Звіряю факти" in t and "━" in t
    assert 0 < p.frac() < 1


def test_article_progress_shows_done_and_current_steps():
    from plugins.newsroom.desk_ui import Progress
    p = Progress(None, 1, "Стаття")
    p._note("🔎 Крок 1 з 3: шукаю свіже в інтернеті…")
    p.stage = "✍️ Крок 2 з 3: пишу текст…"
    p._note(p.stage)
    t = p._text()
    assert "✓ 🔎 Крок 1 з 3" in t and "▸ ✍️ Крок 2 з 3" in t and "━" in t
