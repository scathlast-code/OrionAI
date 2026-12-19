"""🗂 Сховище: в архіві й кошику — лише непорожні види, і з місцем у назві (без двох однакових наборів кнопок)."""
import os, sys, shutil
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
D = "/tmp/t_storage_box"
_OLD = {}


def setup_module(_m):
    shutil.rmtree(D, ignore_errors=True); os.makedirs(D)
    _OLD.update(dict(os.environ))
    os.environ.update(TELEGRAM_TOKEN="1:x", ALLOWED_USERS="111", DB_PATH=D + "/bot.db", MCP_SECRET="s" * 20)


def teardown_module(_m):
    import bot
    os.environ.clear(); os.environ.update(_OLD)
    if _OLD.get("DB_PATH"):
        bot.DB_PATH = _OLD["DB_PATH"]


def _labels(rows):
    return [t for row in rows for t, _d in row]


def test_box_buttons_only_nonempty_and_distinct():
    import faketg; faketg.install()
    import bot
    bot.DB_PATH = D + "/bot.db"; bot.init_db()
    U = 111
    _t, rows = bot.scr_box(U, "archived")
    assert not any("· 0" in t for t in _labels(rows))  # порожньо — жодних кнопок «· 0»
    d1, d2 = bot.dialog_create(U, "Перша"), bot.dialog_create(U, "Друга")
    bot.set_state("d", d1, "archived")
    bot.set_state("d", d2, "trash")
    arch, trash = _labels(bot.scr_box(U, "archived")[1]), _labels(bot.scr_box(U, "trash")[1])
    assert "💬 Розмови в архіві · 1" in arch
    assert "💬 Розмови у кошику · 1" in trash
    assert not {t for t in arch if "·" in t} & {t for t in trash if "·" in t}
    assert not any(t.startswith("📁") for t in arch)  # тек в архіві немає — і кнопки немає


def test_hint_not_repeated_when_screen_already_says_it():
    import asyncio, faketg
    tg = faketg.install()
    import bot
    bot.DB_PATH = D + "/bot.db"; bot.init_db()

    async def go():
        await tg.start(bot.tg_app)
        await tg.text(111, "/start")
        await tg.press(111, "m:hub:pins")
        return tg.out(111)[-1].get("text", "")
    text = asyncio.run(go())
    assert text.count("Усе відкладене в одному місці") == 1
