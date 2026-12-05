"""🗂 Давня розмова сама згортається в теку місяця; теки сортуються й перейменовуються."""
import os, sys, time, shutil
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
D = "/tmp/t_autosplit"


_OLD = {}


def setup_module(_m):
    shutil.rmtree(D, ignore_errors=True); os.makedirs(D)
    new = dict(TELEGRAM_TOKEN="1:x", ALLOWED_USERS="111", DB_PATH=D + "/bot.db", MCP_SECRET="s" * 20)
    _OLD.update(dict(os.environ))
    os.environ.update(new)


def teardown_module(_m):  # не лишати свою базу іншим тестам (sandbox_build бере DB_PATH з оточення)
    import bot
    os.environ.clear()  # і те, що додав сам bot при імпорті (MANAGER_DB_PATH…)
    os.environ.update(_OLD)
    if _OLD.get("DB_PATH"):
        bot.DB_PATH = _OLD["DB_PATH"]


def test_split_and_sort():
    import faketg; faketg.install()
    import bot, miniapp
    bot.DB_PATH = D + "/bot.db"; bot.init_db()
    U = 111
    did = bot.dialog_create(U)
    old = time.time() - 10 * 3600
    with bot.closing(bot.db()) as con, con:
        for role, t in (("user", "Як зварити борщ?"), ("assistant", "Ось рецепт")):
            con.execute("INSERT INTO messages(chat_id, role, text, ts, dialog_id) VALUES(?,?,?,?,?)", (U, role, t, old, did))
    new = bot.auto_split(U)
    assert new and new != did and bot.current_dialog(U) == new
    d = bot.dialog_get(did)
    f = bot.folder_get(d["folder_id"])
    assert f["name"].startswith("🗂 ") and "борщ" in d["title"]
    assert bot.auto_split(U) is None  # нова розмова порожня — не чіпаємо
    # продовжили стару й знову замовкли — дата в назві не дублюється
    bot.set_pref(U, "dialog", did)
    with bot.closing(bot.db()) as con, con:
        con.execute("INSERT INTO messages(chat_id, role, text, ts, dialog_id) VALUES(?,?,?,?,?)", (U, "user", "ще", old + 60, did))
    assert bot.auto_split(U)
    assert bot.dialog_get(did)["title"].count(" · ") == 1
    bot.set_pref(U, "dialog", new)
    # свіжа розмова не згортається
    with bot.closing(bot.db()) as con, con:
        for role in ("user", "assistant"):
            con.execute("INSERT INTO messages(chat_id, role, text, ts, dialog_id) VALUES(?,?,?,?,?)", (U, role, "x", time.time(), new))
    assert bot.auto_split(U) is None
    # вимкнено
    bot.set_pref(U, "split_h", 0)
    assert bot.auto_split(U, now=time.time() + 99 * 3600) is None
    # сортування і перейменування в застосунку
    bot.folder_create(U, "Я-тека"); bot.folder_create(U, "А-тека")
    r = miniapp.chats(bot, U)
    assert r["folders"][0]["name"] == "А-тека"
    r = miniapp.chat_action(bot, U, {"act": "fsort"})
    assert r["fsort"] == "new" and r["folders"][0]["name"] == "А-тека"
    fid = r["folders"][0]["id"]
    r = miniapp.chat_action(bot, U, {"act": "frename", "folder": fid, "name": "Б-тека"})
    assert any(x["name"] == "Б-тека" for x in r["folders"])
    r = miniapp.chat_action(bot, U, {"act": "trash", "did": did})
    assert did not in [x["id"] for x in r["dialogs"]]
    # екран у чаті має перемикач сортування й згортання
    txt = str(bot.scr_dialogs(U))
    assert "m:fsort" in txt and "m:fsplit" in txt


def test_today_tile_counter():
    import bot, miniapp
    U = 111

    class N:
        def today_count(self, chat):
            return 6
    real = bot.PLUGINS.get
    bot.PLUGINS.get = lambda pid, *a: N() if pid == "news" else real(pid, *a)
    try:
        m = miniapp.menu(bot, U)
    finally:
        bot.PLUGINS.get = real
    assert not any(i["label"] == "На сьогодні" for i in m["info"])  # без дубля
    tiles = [it for s in m["sections"] for it in s["items"] if it["data"] == "m:today"]
    assert tiles and tiles[0].get("count") == 6
