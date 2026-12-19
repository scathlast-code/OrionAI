"""📨 Переслане редакцією: сортування за важливістю, темою, місцем і частотою; кнопка в Новинарні за темою."""
import asyncio
import time
from contextlib import closing

from plugins.editorial import sorting as S


def test_rules():
    assert S.importance("Терміново: вибух у Харкові")[0] == "urgent"
    assert S.importance("Кажуть, нібито підвищать тарифи")[0] == "fake"
    assert S.importance("Кабмін ухвалив постанову")[0] == "important"
    assert S.importance("Просто новина")[0] == "usual"
    assert S.geography("Пожежа у Львові") == "📍 Львівська"
    assert S.geography("Рішення ЄС щодо клімату") == "🌍 Світ"
    assert S.bare_link("https://example.com/a") and not S.bare_link("Ось новина про ліси https://x.ua")
    assert S.frequency(40).startswith("📈") and S.frequency(0).startswith("🆕") and S.frequency(None) == ""


def test_folder_and_newsroom_button(tmp_path):
    from tests.test_plugins_lists import news
    from plugins.editorial import Plugin
    np_, _ = news(tmp_path)
    p = Plugin(np_.host)
    np_.host.extra["plugin"] = lambda pid: np_ if pid == "news" else (p if pid == "red" else None)
    now = time.time()
    with closing(p.db()) as con, con:
        for i, t in enumerate(["Терміново: у Харкові аварія на підстанції, графіки відключень світла",
                               "Вирубка лісу на Закарпатті: екоактивісти б'ють на сполох",
                               "https://example.com/zzz"]):
            con.execute("INSERT INTO items(chat,msg,kind,text,author,at,key) VALUES(-100,?,?,?,?,?,?)", (i, "news", t, "Лариса", now, f"k{i}"))
        np_.desk.q("SELECT 1")
    t, rows = p.fw_screen(1)
    assert "Переслане редакцією · 3" in t and "🔴 Термінове" in t and "❔" not in t.split("Термінове")[0]
    t, _ = p.fw_screen(1, group="topic")
    assert "⚡️ Енергетика" in t and "🌿 Екологія" in t and S.UNSORTED in t
    t, _ = p.fw_screen(1, topic="eco")
    assert "Вирубка" in t and "Харкові" not in t
    _, rows = np_.D_mode("eco")
    assert any("📨 Переслане редакцією · 1" == b for r in rows for b, _d in r)
    _, rows = np_.D_mode("hot")
    assert not any("📨" in b for r in rows for b, _d in r)
    _, rows = np_.D_home(1)
    assert any(d == "m:pl:red:fw" for r in rows for _b, d in r)
    toast, scr = asyncio.run(p.route(None, None, 1, ["fw", "-", "topic"]))
    assert "Переслане" in scr[0]


def test_digest_three_variants(tmp_path):
    from tests.test_plugins_lists import news
    np_, _ = news(tmp_path)
    sent = []

    class Bot:
        async def send_message(self, chat, text, **k):
            sent.append(("msg", text))

        async def send_document(self, chat, f, filename="", caption=""):
            sent.append(("doc", filename))
    np_.host.bot = lambda: Bot()
    np_.add_collected(1, "forward", "Обстріл Харкова\nПостраждали двоє", "Суспільне", "https://t.me/s/1")
    np_.add_collected(1, "forward", "Обстріл Харкова\nДодаткові деталі", "Укрінформ", "https://t.me/s/2")
    np_.add_collected(1, "text", "Ще новина https://x.ua/a")
    t, rows = np_.digest_screen(1)
    labels = " ".join(b for r in rows for b, _d in r)
    assert "1. Список посилань" in labels and "2. Усе одним текстом" in labels and "3. Готуй" in labels
    assert len(np_.links_list(np_.collected(1))) == 3 and "x.ua/a" in np_.links_list(np_.collected(1))[2]
    merged = np_.merged_text(np_.collected(1))
    assert merged.count("Обстріл Харкова") == 1 and "Додаткові деталі" in merged and "Постраждали двоє" in merged
    asyncio.run(np_.digest_route(1, "cvl", None, None))
    asyncio.run(np_.digest_route(1, "cvt", None, None))
    assert sent[0][0] == "msg" and "href" in sent[0][1] and sent[1][0] == "msg"
    np_.add_collected(1, "text", "довгий " * 1000)
    asyncio.run(np_.digest_route(1, "cvt", None, None))
    assert sent[-1] == ("doc", "collected.txt")
