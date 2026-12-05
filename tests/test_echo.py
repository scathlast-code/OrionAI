import asyncio

import httpx

from plugins.newsroom.echo import classify
from plugins.newsroom.lists import parse_text
from tests.test_plugins_lists import news

OURS = ("У Дарницькому районі столиці облаштують екопарк і висадять 800 дерев, повідомили в КМДА. На території з’являться "
        "велодоріжки, зони відпочинку і станція сортування відходів, а роботи завершать до кінця року.")


def test_rewrite_is_never_plagiarism():
    b = ["GreenPost"]
    assert classify(OURS + " ", OURS, b)[0] == "plagiarism"
    assert classify(OURS + " Джерело: GreenPost", OURS, b)[0] == "copy"
    rewrite = ("Столична влада оголосила, що на Осокорках у Дарницькому районі з’явиться новий екопарк: там посадять "
               "близько 800 дерев і зроблять велодоріжки, пишуть у КМДА.")
    assert classify(rewrite, OURS, b)[0] == "retell"
    half = OURS[: len(OURS) // 2] + " А ще місто планує нові маршрути автобусів і ремонт доріг у кількох районах столиці цього року."
    assert classify(half, OURS, b)[0] in ("quote", "retell")
    assert classify("У Львові відкрили новий трамвайний маршрут до вокзалу, повідомили в міськраді.", OURS, b)[0] is None
    assert classify("Дякуємо GreenPost за матеріал про ліси Карпат", OURS, b)[0] == "mention"


PAGE = """<meta property="og:title" content="Чужий канал"><div class="tgme_channel_info"></div>
<div data-post="other_chan/5"><div class="tgme_widget_message_text js-message_text">старий</div></div>
<div data-post="other_chan/6"><a class="tgme_widget_message_forwarded_from_name" href="https://t.me/greenpostua">GreenPost</a>
<div class="tgme_widget_message_text js-message_text">{ours}</div></div>
<div data-post="other_chan/7"><div class="tgme_widget_message_text js-message_text">{ours} </div></div>"""


def test_repost_and_plagiarism_detected_not_ingested(tmp_path):
    p, sent = news(tmp_path)
    p.store.set("publish_username", "greenpostua")
    p.store.set("publish_title", "GreenPost 🌿")
    p.desk.add_ours("GreenPost", "https://t.me/greenpostua/4100", "Екопарк", OURS)
    pages = [PAGE.split('<div data-post="other_chan/6">')[0]]
    p.web.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=pages[0])))
    lid = p.lists.create_list("Чужі")
    p.lists.add_entries(lid, parse_text("@other_chan")[0][0][1])
    asyncio.run(p.check_sources(force=True))          # перше читання — лише запам'ятати
    pages[0] = PAGE.format(ours=OURS)
    n, _ = asyncio.run(p.check_sources(force=True))
    kinds = sorted(e["kind"] for e in p.echo.items())
    assert kinds == ["plagiarism", "repost"] and n == 0   # наш текст новиною не вважається
    assert any("Плагіат" in t or "Репост" in t for _c, t, _r in sent)


def test_own_site_or_channel_is_never_an_echo(tmp_path):
    """Наш сайт чи наш канал — це наша публікація, а не «репост» чи «плагіат»."""
    from plugins.newsroom import echo as E
    p, _sent = news(tmp_path)
    text = "У Києві відкрили новий екопарк для мешканців району, де висадили понад тисячу дерев і облаштували алеї."
    p.desk.add_ours("GreenPost", "https://t.me/greenpostua/28283", "Екопарк", text)
    assert p.echo.check(text, "GreenPost", "https://greenpost.ua/news/eko-park-i123") is None
    assert p.echo.check(text, "GreenPost", "https://t.me/greenpostua/28283") is None
    assert p.echo.check(text, "GreenPost", "https://t.me/greenpostua/28300") is None
    assert E.classify(text, text, ["GreenPost"], url="https://chuzhyi.ua/novyna")[0] == "plagiarism"
    rec = p.echo.check(text, "Чужий", "https://chuzhyi.ua/novyna")
    assert rec and rec["kind"] == "plagiarism" and rec["ours"]["url"].endswith("/28283")


def test_post_is_never_compared_with_itself(tmp_path):
    p, _sent = news(tmp_path)
    text = "На Рівненщині енергетики зняли з високовольтних ліній хом'яка, який опинився там з невідомих причин, повідомили в обленерго."
    p.desk.add_ours("Наш Tumblr", "https://other.example/x/1", "Хом'як", text)
    assert p.echo.check(text, "Хтось", "https://other.example/x/1") is None


def test_forward_score_is_real_and_original_exact(tmp_path):
    """Пересилання — не автоматичні «100 %», а оригінал — конкретний допис, не випадковий схожий."""
    p, _sent = news(tmp_path)
    wwf = "WWF-Україна вивчає вплив доріг на дику природу Полісся: дослідники рахують загиблих тварин і шукають місця для переходів."
    owl = "Сова збила московитський Mavic 3t. Подібний випадок не єдиний — в січні інша сова теж збила дрон на Донеччині."
    p.desk.add_ours("GreenPost", "https://t.me/greenpostua/28276", "WWF", wwf)
    p.desk.add_ours("GreenPost", "https://t.me/greenpostua/28295", "Сова", owl)
    rec = p.echo.check(owl, "Чужий канал", "https://t.me/other/9", fwd="greenpostua/28295")
    assert rec["kind"] == "repost" and rec["ours"]["url"].endswith("/28295") and rec["score"] >= 0.9
    other = "Зовсім інший допис про погоду на вихідні в Карпатах: сніг, вітер і ожеледиця на дорогах області."
    rec = p.echo.check(other, "Чужий канал", "https://t.me/other/10", fwd="greenpostua")
    assert rec["kind"] == "repost" and rec["ours"] is None and rec["score"] == 0.0


def test_own_channel_in_other_list_is_still_ours(tmp_path):
    """GreenPost у списку підписок акаунта (не «🏠 наші») — однаково наш: лише в базу, без сповіщень."""
    p, sent = news(tmp_path)
    text = "Рашисти влаштували чергову катастрофу на ядерному об'єкті: увечері 3 грудня в Сарові сталася аварія на виробничому майданчику."
    p.desk.add_ours("GreenPost", "https://t.me/greenpostua/28299", "Саров", text)
    lid = p.lists.create_list("Підписки")
    p.lists.add_entries(lid, parse_text("@greenpostua")[0][0][1])
    found = p.lists.entries_by_ref(["greenpostua"])
    taken = asyncio.run(p._take_source(found, 28299, text, "", "https://t.me/greenpostua/28299", "GreenPost", via="mtproto"))
    assert taken is False and not p.echo.items() and not any("Репост" in t for _c, t, _r in sent)


def test_web_reply_quote_is_not_post_text():
    from plugins.newsroom.collectors import parse_preview as parse_page
    page = ('<meta property="og:title" content="GreenPost"><div data-post="greenpostua/30">'
            '<a class="tgme_widget_message_reply" href="https://t.me/greenpostua/12"><div class="tgme_widget_message_text js-message_reply_text">СТАРА НОВИНА</div></a>'
            '<div class="tgme_widget_message_text js-message_text">Нова новина про продовження теми</div></div>')
    _t, posts = parse_page(page)
    assert posts[0]["text"] == "Нова новина про продовження теми" and posts[0]["reply_to"] == 12


def test_draft_body_has_no_markdown_source_tags():
    from plugins.newsroom.engine import clean
    body = ("Потужний землетрус стався у Мексиці [🌱 GreenPost · 🏠 Наші канали й чати](t.me). "
            "Як пише [Reuters](https://reuters.com/x), руйнувань немає.")
    out = clean({"headline": "Землетрус", "body": body})["body"]
    assert "](" not in out and "Наші канали" not in out and "Як пише Reuters, руйнувань немає." in out
