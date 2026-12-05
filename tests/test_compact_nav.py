import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_nav_icons_when_crowded():
    old = dict(os.environ)
    os.environ.setdefault("TELEGRAM_TOKEN", "1:x")
    try:
        import faketg; faketg.install()
        import bot
    finally:  # не лишати токен іншим тестам (sandbox_build читає оточення)
        os.environ.clear()
        os.environ.update(old)
    rows = [[("A", "m:a")], [("◀️ Назад", "m:nav:back"), ("🏠 Додому", "m:nav:home"), ("Вперед ▶️", "m:nav:fwd"), ("💡", "imp:s")]]
    assert bot.compact_nav(rows)[-1] == [("◀️", "m:nav:back"), ("🏠", "m:nav:home"), ("▶️", "m:nav:fwd"), ("💡", "imp:s")]
    short = [[("◀️ Назад", "m:nav:back"), ("💡", "imp:s")]]
    assert bot.compact_nav(short) == short


def test_paging_not_in_history():
    """⬅️➡️ сторінки списку не пишуться в історію: «Назад» виходить зі списку."""
    import uilayout
    prefs = {}
    L = uilayout.Layout({}, [], {}, lambda chat: prefs, lambda chat, k, v: prefs.__setitem__(k, v))
    L.view_check = lambda d: True
    L.visit(1, "m:home")
    L.visit(1, "m:a")
    L.visit(1, "m:list")
    L.shown(1, "m:list")
    tok = uilayout.PAGING.set(True)
    L.visit(1, "m:list:8")
    L.shown(1, "m:list:8")
    uilayout.PAGING.reset(tok)
    assert L.back(1) == "m:a"


def test_compact_messages_small_models():
    import os
    env = dict(os.environ)
    try:
        os.environ.setdefault("MANAGER_DB_PATH", "/tmp/_t_m.db")
        import bot as B
        msgs = [{"role": "system", "content": "п" * 20000}] + [{"role": "user" if i % 2 else "assistant", "content": "т" * 3000} for i in range(10)]
        out, dropped = B.compact_messages(msgs, 14000)
        assert out[0]["role"] == "system" and len(out) >= 5 and dropped > 0
        huge = msgs[:3] + [{"role": "user", "content": "ш" * 50000}]
        out2, _ = B.compact_messages(huge, 14000)
        assert len(out2) == 4 and sum(len(m["content"]) for m in out2) < 20000  # історія лишилась, довге — вкорочене
    finally:
        os.environ.clear()
        os.environ.update(env)


def test_post_chat_names_defined():
    """Усі імена, що їх кличе запит до моделі, існують (раніше випало auth_headers — і бот не відповідав)."""
    import os, subprocess, sys
    r = subprocess.run([sys.executable, "-m", "pyflakes", "bot.py"], capture_output=True, text=True)
    if "No module named pyflakes" in r.stderr:
        import bot as B
        assert callable(B.auth_headers)
        return
    assert "undefined name" not in r.stdout, r.stdout
