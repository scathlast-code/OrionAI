"""💬 Підказка до кнопки: з'являється згори екрана й сама зникає через HINT_SECONDS (тут — 1 с)."""
import asyncio, os, sys, shutil
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
shutil.rmtree("/tmp/thint", ignore_errors=True); os.makedirs("/tmp/thint", exist_ok=True)
os.environ.update(TELEGRAM_TOKEN="1:x", ALLOWED_USERS="111", DB_PATH="/tmp/thint/bot.db", MCP_SECRET="s" * 20, GROQ_API_KEY="k")
import faketg; tg = faketg.install()
import bot


async def main():
    bot.init_db(); await tg.start(bot.tg_app)
    bot.HINT_SECONDS = 1
    await tg.text(111, "/start")
    await tg.press(111, "m:nt")
    first = tg.last_text(111)
    assert first.startswith("💬") and "нотатки" in first.lower(), first[:200]
    await asyncio.sleep(1.6)
    after = tg.last_text(111)
    assert not after.startswith("💬"), after[:200]
    await tg.press(111, "m:nt")  # удруге — без підказки
    assert not tg.last_text(111).startswith("💬")
    await tg.press(111, "m:today")
    assert not tg.last_text(111).startswith("💬")
    bot.set_pref(111, "btn_hints", False)
    await tg.press(111, "m:tl")
    assert not tg.last_text(111).startswith("💬")
    await tg.press(111, "m:tour:0")
    assert "OrionAI" in tg.last_text(111)
    await tg.press(111, "m:tour:2")
    assert "Новинарня" in tg.last_text(111)
    print("OK hints")

asyncio.run(main())
