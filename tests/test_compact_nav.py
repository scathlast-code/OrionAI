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
