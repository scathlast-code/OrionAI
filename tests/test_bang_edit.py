"""🪄 !edit / !зміни — змінити картинку за описом тим самим шляхом, що й кнопка «🪄 Змінити цю»."""
import asyncio, io, os, sys, shutil
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
D = "/tmp/t_bang_edit"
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


def test_bang_edit():
    import faketg
    tg = faketg.install()
    import bot
    bot.DB_PATH = D + "/bot.db"; bot.init_db()
    U = 111
    calls = []

    async def fake_edit(_bot, chat_id, data, instr):
        calls.append((chat_id, data, instr))
    orig = bot.img_edit
    bot.img_edit = fake_edit
    try:
        async def go():
            await tg.start(bot.tg_app)
            await tg.text(U, "!help")
            assert "!edit" in tg.last_text(U)
            await tg.text(U, "!edit")  # без опису — пояснення й чекаємо опис
            assert "Що змінити" in tg.last_text(U) and "Чому" in tg.last_text(U)
            assert bot.AWAIT.get(U, ("",))[0] == "imged"
            bot.LAST_IMG[U] = b"img"
            await tg.text(U, "!зміни зроби небо вечірнім")
            assert calls[-1] == (U, b"img", "зроби небо вечірнім")
            await tg.text(U, "!змінити додай місяць")
            assert calls[-1][2] == "додай місяць"
            assert bot.BANG_RE.match("!змінитися") is None  # інше слово — не команда
        asyncio.run(go())
    finally:
        bot.img_edit = orig
