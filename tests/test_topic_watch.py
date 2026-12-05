"""🔔 Автоперевірка тем пульта: перемикач частоти, сповіщення лише про нове, повтор не надсилається."""
import asyncio

from test_plugins_lists import news


def test_topic_watch_cycle_and_notify_only_new(tmp_path):
    p, sent = news(tmp_path)
    t = p.desk.topics()[0]
    _toast, (text, rows) = asyncio.run(p.route(None, None, 7, ["Tpw", str(t["id"])]))
    assert p.topic_watch()[t["key"]]["iv"] == 3600 and "🔔 1 год" in str(rows)
    kw = t["keywords"].split(",")[0].strip()

    async def fake(queries, hours, per_query=10):
        return [{"title": f"Свіжа новина: {kw} у Києві", "url": "https://ex.ua/n1", "snippet": kw, "source": "ex.ua"}]
    p.web_candidates = fake
    n = asyncio.run(p.run_topic_watch(t["key"], p.topic_watch()[t["key"]]))
    assert n == 1 and any("🔔" in str(m) and "нового 1" in str(m) for m in sent)
    before = len(sent)
    assert asyncio.run(p.run_topic_watch(t["key"], p.topic_watch()[t["key"]])) == 0 and len(sent) == before

    async def fake2(queries, hours, per_query=10):  # нове + уже знайдене раніше — старе йде довідкою
        return [{"title": f"Свіжа новина: {kw} у Києві", "url": "https://ex.ua/n1", "snippet": kw, "source": "ex.ua"},
                {"title": f"Ще одна новина: {kw} у Львові", "url": "https://ex.ua/n2", "snippet": kw, "source": "ex.ua"}]
    p.web_candidates = fake2
    assert asyncio.run(p.run_topic_watch(t["key"], p.topic_watch()[t["key"]])) == 1
    assert "З історії моніторингу" in str(sent[-1]) and "ex.ua/n1" in str(sent[-1])
    for _ in range(4):  # 1 год → 3 год → 6 год → доба → вимк.
        asyncio.run(p.route(None, None, 7, ["Tpw", str(t["id"])]))
    assert t["key"] not in p.topic_watch()
