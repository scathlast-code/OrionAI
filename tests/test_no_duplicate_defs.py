"""Друге визначення функції з тим самим іменем мовчки перекриває перше (так «Простори» й «Простори команд» плуталися).
Тест не дає цьому повернутися в головних модулях."""
import ast
import collections
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
FILES = ["bot.py", "community.py", "miniapp.py", "plugins/newsroom/observances.py", "plugins/newsroom/__init__.py",
         "plugins/editorial/__init__.py"]


def test_no_duplicate_top_level_or_class_functions():
    for f in FILES:
        t = ast.parse((ROOT / f).read_text(encoding="utf-8"))
        top = collections.Counter(n.name for n in t.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))
        assert not [k for k, v in top.items() if v > 1], f
        for cls in (n for n in t.body if isinstance(n, ast.ClassDef)):
            c = collections.Counter(m.name for m in cls.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)))
            assert not [k for k, v in c.items() if v > 1], (f, cls.name)
