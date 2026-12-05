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
