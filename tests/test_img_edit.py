"""🪄 Зміна наявної картинки за описом: точне редагування (Cloudflare img2img), запасний шлях «нова за описом» з чесною приміткою,
🇬🇧 опис англійською для генератора."""
import asyncio, io, os, sys, shutil
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
D = "/tmp/t_imgedit"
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


def _png():
    from PIL import Image
    b = io.BytesIO(); Image.new("RGB", (200, 150), "green").save(b, "PNG")
    return b.getvalue()


def test_edit_flow(monkeypatch):
    import faketg
    tg = faketg.install()
    import bot, media
    bot.DB_PATH = D + "/bot.db"; bot.init_db()
    U = 111
    asked, made = [], []

    async def llm(history, content, **k):
        asked.append(content)
        return "make the sky purple", "groq"
    monkeypatch.setattr(bot, "ask_llm", llm)

    async def edit(data, prompt, strength=0.55):
        made.append(prompt)
        return _png()
    monkeypatch.setattr(media, "edit_image", edit)

    async def go():
        await tg.start(bot.tg_app)
        bot.LAST_IMG[U] = _png()
        await tg.press(U, "m:imgx:ed")
        assert "Що змінити" in tg.last_text(U)
        monkeypatch.setattr(media, "edit_ready", lambda: True)
        n = len(tg.sent)
        await tg.text(U, "зроби небо фіолетовим")
        assert made == ["make the sky purple"]
        assert any(m == "sendPhoto" and "Змінено" in str(p.get("caption")) for c, m, p in tg.sent[n:])
        assert "Змінити ще" in str(tg.last_buttons(U))
        # без Cloudflare — чесно кажемо й малюємо нову за описом
        monkeypatch.setattr(media, "edit_ready", lambda: False)

        async def plug(prompt, **k):
            return "a green field under a purple sky", "m"
        monkeypatch.setattr(bot, "_plugin_ai", plug)
        drawn = []

        async def gen(prompt, w=1024, h=1024, order=None, seed=None):
            drawn.append(prompt)
            return _png(), "pollinations", []
        monkeypatch.setattr(media, "generate_image", gen)
        n = len(tg.sent)
        await bot.img_edit(bot.tg_app.bot, U, _png(), "небо фіолетове")
        texts = " ".join(str(p.get("text", "")) for c, m, p in tg.sent[n:])
        assert "нову" in texts and drawn == ["a green field under a purple sky"]
        bot.LAST_IMG.pop(U, None)
        await bot.img_edit(bot.tg_app.bot, U, None, "x")
        assert "Чому" in tg.last_text(U)
    asyncio.run(go())


def test_to_english(monkeypatch):
    import bot

    async def llm(history, content, **k):
        return '"a red cat on a roof"', "groq"
    monkeypatch.setattr(bot, "ask_llm", llm)
    assert asyncio.run(bot.to_english("рудий кіт на даху")) == "a red cat on a roof"
    assert asyncio.run(bot.to_english("a dog")) == "a dog"
    assert bot.EDIT_RE.match("Зміни: прибери людей") and bot.EDIT_RE.match("🪄 додай сонце") and not bot.EDIT_RE.match("Що це?")


def test_danger_selfcheck_first(monkeypatch):
    import faketg
    tg = faketg.install()
    import bot
    bot.DB_PATH = D + "/bot.db"; bot.init_db()
    U = 111

    async def go():
        await tg.start(bot.tg_app)
        t, rows = bot.scr_settings(U)
        labels = " ".join(b for r in rows for b, _d in r)
        assert "Небезпечна зона" in labels and "Самоперевірка" in labels and "Пише першим" in labels
        # 🧹 очистити лише історію поточної розмови
        did = bot.current_dialog(U)
        bot.save_message(U, "user", "привіт", dialog_id=did)
        bot.factory_reset(U, {"cur"})
        assert bot.last_messages(did) == [] and bot.current_dialog(U) == did
        await tg.press(U, "m:set:first:toggle")
        assert U in bot.first_on_chats() and bot.prefs(U).get("first")
        await tg.press(U, "m:set:first:toggle")
        assert U not in bot.first_on_chats()
        # 🔍 самоперевірка: «ОК» — мовчить, помилка — пише
        calls = []

        async def llm(history, content, preferred=None, fallback=True, exclude=()):
            calls.append(exclude)
            return ("ОК" if len(calls) == 1 else "1. Рік не 1990, а 1991."), "groq", [], []
        monkeypatch.setattr(bot, "ask_llm", llm)
        n = len(tg.sent)
        await bot.self_check(bot.tg_app.bot, U, "коли?", "x" * 300, "gemini")
        assert len(tg.sent) == n and calls[0] == ("gemini",)
        await bot.self_check(bot.tg_app.bot, U, "коли?", "x" * 300, "gemini")
        assert "Самоперевірка" in tg.last_text(U) and "1991" in tg.last_text(U)
        # 💬 пише першим — лише коли є що продовжити
        bot.save_message(U, "user", "як посадити дуб?", dialog_id=did)
        bot.save_message(U, "assistant", "Восени, у вологий ґрунт.", dialog_id=did)

        async def llm2(history, content, **k):
            return "Хочете, підкажу, де взяти саджанці?", "groq", [], []
        monkeypatch.setattr(bot, "ask_llm", llm2)
        assert await bot.first_message(bot.tg_app.bot, U)
        assert "саджанці" in tg.last_text(U) and "Не писати першим" in str(tg.last_buttons(U))
    asyncio.run(go())
