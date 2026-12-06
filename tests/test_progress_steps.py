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
    p.set("Gemini мовчить — пробую іншу модель")
    assert [(h[1], h[2]) for h in p.history] == [("1. Читаю джерела", 0), ("2. Звіряю факти", 0), ("Gemini мовчить — пробую іншу модель", 1)]
    t = p._text()
    assert "✓ 1. Читаю джерела" in t and "✓ 2. Звіряю факти" in t and "└ ▸ Gemini мовчить" in t and "▰" in t
    assert 0 < p.frac() < 1


def test_article_progress_shows_done_and_current_steps():
    from plugins.newsroom.desk_ui import Progress
    p = Progress(None, 1, "Стаття")
    p._note("🔎 Крок 1 з 3: шукаю свіже в інтернеті…")
    p.stage = "✍️ Крок 2 з 3: пишу текст…"
    p._note(p.stage)
    t = p._text()
    p._note("↪️ Gemini не відповіла — пише Groq")
    t = p._text()
    assert "✓ 🔎 Крок 1 з 3" in t and "✓ ✍️ Крок 2 з 3" in t and "└ ▸ ↪️ Gemini" in t and "⏱" in t


def test_miniapp_keeps_brand_font_and_colours():
    """Захист від випадкового стирання: Lora підключено, фірмові кольори на місці."""
    html = (SRC.parent / "miniapp" / "index.html").read_text(encoding="utf-8")
    assert html.count("@font-face{font-family:Lora") == 3 and "15px/1.4 Lora}" in html and "Georgia" not in html
    for c in ("#277055", "#93D09B", "#ffffff"):
        assert c in html


def test_gemini_fallback_reason_is_specific():
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "gem_why")
    ns = {"re": re, "time": time, "GEM_WHY": {}}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), str(SRC), "exec"), ns)
    assert "503" in ns["gem_why"](503, '{"error":{"message":"This model is currently experiencing high demand"}}', "m")
    assert "за хвилину" in ns["gem_why"](429, "Resource exhausted", "m")
    assert "внутрішній збій" in ns["gem_why"](500, "", "m") and "забагато людей" in ns["gem_why"](503, "", "m")
    assert "денну" in ns["gem_why"](429, "quota per day exceeded", "m")
    assert ns["GEM_WHY"]["m"][0].startswith("на сьогодні")


def test_ru_risk_needs_evidence_and_logo_secs():
    from plugins.media import related as R
    from plugins.media.studio import logo_filter
    assert "ru" not in R.verify_ru({"ru"}, "За давнім повір'ям, на свято Миколая російська нечисть отримує 122 мм.", "", "")
    assert "ru" in R.verify_ru({"ru"}, "", "", "Это просто видео, что тут сказать")
    assert "lte(t,3)" in logo_filter(1080, 1920, 3) and "lte(t,10)" in logo_filter(1080, 1920, 10) and "enable" not in logo_filter(1080, 1920, 0)
    assert "lte(t," in logo_filter(1080, 1920, True)
