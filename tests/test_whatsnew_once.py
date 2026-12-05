"""🆕 Згадка про оновлення: лише після /start чи нового дня, і одне й те саме — не двічі."""
import asyncio
import os


def test_whatsnew_once(tmp_path):
    env = dict(os.environ)
    try:
        os.environ["MANAGER_DB_PATH"] = str(tmp_path / "m.db")
        import bot as B
        orig = (B.whatsnew_items, B.bot_version)
        sent = []

        class Bot:
            async def send_message(self, uid, text, **k):
                sent.append(text)
        uid = 991
        items = ["05.12 · A", "05.12 · B"]
        B.whatsnew_items = lambda limit=6: list(items)
        B.bot_version = lambda: "v1"
        asyncio.run(B.whatsnew_maybe(Bot(), uid, True))  # нова людина — без згадки
        assert not sent
        items.insert(0, "05.12 · C")
        B.bot_version = lambda: "v2"
        asyncio.run(B.whatsnew_maybe(Bot(), uid, False))  # той самий день, не /start — мовчить
        assert not sent
        asyncio.run(B.whatsnew_maybe(Bot(), uid, True))  # /start — лише нове
        assert len(sent) == 1 and "C" in sent[0] and "· A" not in sent[0]
        B.bot_version = lambda: "v3"
        asyncio.run(B.whatsnew_maybe(Bot(), uid, True))  # нового немає — не повторює
        assert len(sent) == 1
    finally:
        try:
            B.whatsnew_items, B.bot_version = orig
        except NameError:
            pass
        os.environ.clear()
        os.environ.update(env)
