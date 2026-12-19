"""⚡ Ідеї з UDream: !-команди, кнопки під картинкою (⬆️ ×2, ✂️ без фону, ⚡ оптимізувати), вкладки застосунку,
🪄 пам'ять з розмов; ❔ пояснення «не знайшов / не зміг»; 🧩 компактні кнопки."""
import asyncio, io, json, os, sys, shutil
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
D = "/tmp/t_udream"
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
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (300, 220), (235, 235, 240))
    ImageDraw.Draw(im).ellipse((90, 50, 210, 170), fill=(30, 120, 60))
    b = io.BytesIO(); im.save(b, "PNG")
    return b.getvalue()


def test_imgtools():
    import imgtools
    from PIL import Image
    out, note = imgtools.upscale2(_png())
    assert Image.open(io.BytesIO(out)).size == (600, 440) and "×2" in note
    out, note = imgtools.remove_bg(_png())
    im = Image.open(io.BytesIO(out))
    assert im.mode == "RGBA" and im.size[0] < 300 and im.getpixel((0, 0))[3] < 60  # кут — прозорий, обрізано до предмета
    try:
        imgtools.upscale2(b"not an image")
        assert False
    except imgtools.ImgError as e:
        assert "Чому" in e.html() and "Що зробити" in e.html()


def test_failnote():
    import failnote as f
    t = f.enrich("<b>Новину не знайдено.</b>\n\nІнше")
    assert t.split("\n")[1].startswith("<i>Чому:</i>") and t.endswith("Інше")
    assert "Що зробити" in f.enrich("🔎 Нічого свіжого не знайшов.")
    assert "Чому" in f.enrich("Не вдалося зберегти.", html=False) and "<i>" not in f.enrich("Не вдалося зберегти.", html=False)
    for already in ("Не вдалося передати — можливо, людина зупинила бота.", "⚠️ Не вдалося.\nПричини: ліміт",
                    "Усе гаразд", "Не вдалося X.\n<i>Чому:</i> бо так"):
        assert f.enrich(already) == already
    assert f.enrich("Не вдалося зберегти. " + "x" * 600).endswith("x")  # довгий екран — не чіпаємо


def test_bang_and_buttons():
    import faketg
    tg = faketg.install()
    import bot, miniapp
    bot.DB_PATH = D + "/bot.db"; bot.init_db()
    U = 111

    async def go():
        await tg.start(bot.tg_app)
        await tg.text(U, "!help")
        assert "!gen" in tg.last_text(U) and "!bg" in tg.last_text(U)
        await tg.text(U, "!gen")
        assert "Що намалювати" in tg.last_text(U) and "Чому" in tg.last_text(U)
        bot.LAST_IMG.pop(U, None)
        await tg.text(U, "!up")
        assert "Не знайшов картинки" in tg.last_text(U) and "Що зробити" in tg.last_text(U)
        bot.LAST_IMG[U] = _png()
        n = len(tg.sent)
        await tg.text(U, "!up")
        docs = [p for c, m, p in tg.sent[n:] if c == U and m == "sendDocument"]
        assert docs and "×2" in str(docs[-1].get("caption"))
        await tg.text(U, "!фон")
        docs = [p for c, m, p in tg.sent[n:] if c == U and m == "sendDocument"]
        assert len(docs) == 2 and "Без фону" in str(docs[-1].get("caption"))
        bot.LAST_PROMPT.pop((U, "image"), None)
        await tg.press(U, "m:again:image")
        assert "Не знайшов попереднього опису" in tg.last_text(U)
        await tg.text(U, "!menu")
        assert tg.last_buttons(U)
    asyncio.run(go())
    labels = [t for r in bot.IMG_ROWS for t, _ in r]
    for want in ("Спробувати ще", "Оптимізувати", "Перефразувати", "Розширити", "Upscale ×2", "Файл"):
        assert any(want in t for t in labels), want
    assert "opt" in bot.IMG_REWRITE
    # 📱 вкладки: швидкі «🎨 Картинка», «👤 Пам'ять» — у переліку для панелі й зберігаються
    m = miniapp.menu(bot, U)
    assert {"img", "me"} <= {t["key"] for t in m["tab_extra"]}
    r = miniapp.save_tabs(bot, U, ["chat", "img", "me"])
    assert [t["key"] for t in r["tabs"]] == ["chat", "img", "me"] and r["tabs"][1]["data"] == "m:gen:image"


def test_pmem_auto():
    import faketg
    faketg.install()
    import bot
    bot.DB_PATH = D + "/bot.db"; bot.init_db()
    U = 111
    with bot.closing(bot.db()) as con, con:
        for t in ("Я редактор екологічного медіа", "Зараз готую звіт за листопад", "Люблю короткі відповіді"):
            con.execute("INSERT INTO messages(chat_id, role, text, ts) VALUES(?,?,?,?)", (U, "user", t, 0))

    async def fake_llm(history, content, **kw):
        return json.dumps({"core": "Редактор екомедіа", "focus": "звіт за листопад", "facts": ["любить короткі відповіді"]}, ensure_ascii=False), "m"
    old = bot.ask_llm
    bot.ask_llm = fake_llm
    try:
        t, rows = asyncio.run(bot.pmem_action(U, ["m", "me", "auto"]))
        assert "Пропозиція" in t and any(d == "m:me:autook" for r in rows for _, d in r)
        assert bot.PM.norm(bot.prefs(U).get("pmem"))["core"] == ""  # без «✅» нічого не збережено
        asyncio.run(bot.pmem_action(U, ["m", "me", "autook"]))
        m = bot.PM.norm(bot.prefs(U).get("pmem"))
        assert m["core"] == "Редактор екомедіа" and "любить короткі відповіді" in m["facts"]
    finally:
        bot.ask_llm = old


def test_compact_rows():
    import faketg
    faketg.install()
    import bot
    rows = bot.merge_short_rows([[("📋", "a")], [("💡", "b")], [("🔍", "c"), ("✖️", "d")], [("« Меню", "m:home")]])
    assert rows[0] == [("📋", "a"), ("💡", "b"), ("🔍", "c"), ("✖️", "d")] and rows[-1] == [("« Меню", "m:home")]
    rows = bot.merge_short_rows([[("✅ Так", "x"), ("Ні", "y")], [("Пізніше", "z")], [("Дуже довга кнопка тут", "w")]])
    assert rows[0] == [("✅ Так", "x"), ("Ні", "y"), ("Пізніше", "z")] and len(rows) == 2
    rows = bot.merge_short_rows([[("1", "m:nav:x")], [("2", "y")]])
    assert len(rows) == 2  # навігацію не зливаємо


def test_bang_in_miniapp():
    """Ті самі команди в застосунку: текст «!help» і фото з підписом «!bg»."""
    import faketg
    faketg.install()
    import bot, miniapp
    bot.DB_PATH = D + "/bot.db"; bot.init_db()
    U = 111

    async def go():
        if not getattr(bot.tg_app.bot, "_initialized", False):
            await bot.tg_app.initialize()
        r = await miniapp.run(bot, U, "say", text="!help")
        assert "!gen" in json.dumps(r, ensure_ascii=False)
        r = await miniapp.run(bot, U, "file", text="!bg", file=("photo.png", _png(), "image/png"))
        s = json.dumps(r, ensure_ascii=False)
        assert "Без фону" in s or r.get("media"), s[:500]
    asyncio.run(go())
