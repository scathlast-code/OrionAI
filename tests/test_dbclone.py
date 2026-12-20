"""🔁 Кілька хостингів по черзі: бази переходять через закріплену рятувальну копію в Telegram."""
import asyncio, os, sys, shutil, sqlite3, time
from datetime import datetime, timezone
from types import SimpleNamespace as NS
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
D = "/tmp/t_dbclone"
_OLD = {}


def setup_module(_m):
    shutil.rmtree(D, ignore_errors=True); os.makedirs(D + "/a")
    _OLD.update(dict(os.environ))
    os.environ.update(TELEGRAM_TOKEN="1:x", ALLOWED_USERS="111", DB_PATH=D + "/a/bot.db", MCP_SECRET="s" * 20)


def teardown_module(_m):
    import bot
    os.environ.clear(); os.environ.update(_OLD)
    if _OLD.get("DB_PATH"):
        bot.DB_PATH = _OLD["DB_PATH"]
        bot.BK.db_path = _OLD["DB_PATH"]


def test_decisions():
    import dbclone as c
    assert not c.should_restore(True, None, 0, None, 0)          # копії немає — нічого
    assert c.should_restore(True, 5, 100, None, 0)              # порожня база — беремо копію
    assert not c.should_restore(False, 5, 9999, 5, 0)           # закріплена — наша власна
    assert c.should_restore(False, 7, 10_000, 5, 1000)          # чужа й новіша — беремо
    assert not c.should_restore(False, 7, 1000, 5, 10_000)      # чужа, але старша — лишаємо свою
    assert not c.should_restore(False, 7, 1030, 5, 1000)        # різниця в межах годинників — не чіпаємо
    assert c.should_upload("new", "old", 5, 5)                  # дані змінились
    assert not c.should_upload("h", "h", 5, 5)                  # усе вже вивантажено
    assert c.should_upload("h", "h", 7, 5)                      # закріплена — чужа
    assert c.should_upload("h", "h", None, 5)                   # закріпленої немає
    assert c.should_upload("h", "h", 5, 5, 25 * 1024 * 1024)    # завелика для скачування іншим хостингом
    os.environ["DB_CLONE"] = "0"
    try:
        assert not c.enabled()
    finally:
        os.environ.pop("DB_CLONE")
    assert c.enabled()


class FakeBot:
    """Чат власника в Telegram: надіслані документи, закріплене повідомлення, скачування файлів."""
    def __init__(self):
        self.docs, self.pinned, self.texts, self.n = {}, None, [], 100

    async def send_document(self, uid, f, caption=None, **k):
        self.n += 1
        data = f.input_file_content if hasattr(f, "input_file_content") else f.field_tuple[1]
        self.docs[self.n] = (getattr(f, "filename", "x.zip"), data)
        return NS(message_id=self.n)

    async def pin_chat_message(self, uid, mid, **k):
        name, data = self.docs[mid]
        self.pinned = NS(message_id=mid, date=datetime.now(timezone.utc),
                         document=NS(file_name=name, file_size=len(data), file_id=str(mid)))

    async def unpin_chat_message(self, *a, **k):
        pass

    async def delete_message(self, *a, **k):
        pass

    async def get_chat(self, uid):
        return NS(pinned_message=self.pinned)

    async def get_file(self, fid):
        data = self.docs[int(fid)][1]

        async def dl():
            return bytearray(data)
        return NS(download_as_bytearray=dl)

    async def send_message(self, uid, text, **k):
        self.texts.append(text)


def _use_db(bot, path):
    bot.DB_PATH = path
    bot.BK.db_path = path
    os.environ["DB_PATH"] = path
    bot.init_db()


def test_handoff_between_hosts():
    import faketg; faketg.install()
    import bot
    tg = FakeBot()
    # 🚂 хостинг А (Railway, з диском): є дані — під час запуску/зупинки вивантажує копію
    _use_db(bot, D + "/a/bot.db")
    bot.kv_set("clone_marker", "з хостингу А")
    err = asyncio.run(bot.lifeboat_handoff(tg, "запуск"))
    assert err == "" and tg.pinned is not None, err
    first = tg.pinned.message_id
    assert asyncio.run(bot.lifeboat_handoff(tg, "зупинка")) == "" and tg.pinned.message_id == first  # не змінилось — не дублюємо

    # 🌐 хостинг Б (Render, без диска): база порожня — підхоплює копію А
    os.makedirs(D + "/b", exist_ok=True)
    _use_db(bot, D + "/b/bot.db")
    assert bot.kv_get("clone_marker") is None
    when = asyncio.run(bot.lifeboat_restore(tg))
    assert when and bot.kv_get("clone_marker") == "з хостингу А"
    assert bot.kv_get("lifeboat_msg") == str(first)  # копія тепер «наша» — Б не вивантажує її вдруге
    assert asyncio.run(bot.lifeboat_handoff(tg, "запуск")) == "" and tg.pinned.message_id == first

    # Б працює, дані змінились; зупинка — нова копія
    bot.kv_set("clone_marker", "з хостингу Б")
    asyncio.run(bot.lifeboat_handoff(tg, "зупинка"))
    assert tg.pinned.message_id != first

    # 🚂 знову А: його диск старіший — підхоплює новіші дані Б (і лишає свою стару базу поруч)
    _use_db(bot, D + "/a/bot.db")
    bot.kv_set("lifeboat_t", str(time.time() - 3600))  # А востаннє вивантажувався годину тому
    assert bot.kv_get("clone_marker") == "з хостингу А"
    when = asyncio.run(bot.lifeboat_restore(tg, local_empty=False))
    assert when and bot.kv_get("clone_marker") == "з хостингу Б"
    assert any(f.startswith("bot.db.pre-restore") for f in os.listdir(D + "/a"))
    assert "іншому хостингу" in tg.texts[-1]
    # і тепер, коли копія закріплена й «наша», повторний старт нічого не відновлює
    assert asyncio.run(bot.lifeboat_restore(tg, local_empty=False)) is None


def test_manager_db_goes_along():
    import bot
    _use_db(bot, D + "/a/bot.db")
    with sqlite3.connect(D + "/a/manager.db") as con:
        con.execute("CREATE TABLE IF NOT EXISTS t (x)")
    os.environ["MANAGER_TOKEN"] = "2:y"
    try:
        assert "manager.db" in [rel for rel, _ in bot.BK.extra_dbs()]
    finally:
        os.environ.pop("MANAGER_TOKEN")
