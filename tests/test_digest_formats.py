from plugins.newsroom import digestmode as D


def test_greenpost_formats_present_with_examples():
    ids = {s["id"] for s in D.DEFAULT_SCENARIOS}
    assert {"gp_war", "gp_energy"} <= ids
    war = next(s for s in D.DEFAULT_SCENARIOS if s["id"] == "gp_war")
    ex = D.scenario_example(war)
    assert "📍Чернігівщина" in ex and "🇵🇱 Польща" in ex and "GreenPost 🌎 Приєднатися" in ex
    p = D.digest_prompt([{"source": "ДСНС", "url": "", "text": "Удар по Сумах"}], {"length": 0, "ideas": ""}, war)
    assert "ЗРАЗОК ФОРМАТУ РЕДАКЦІЇ" in p and "😡" in p and "Удар по Сумах" in p
    en = next(s for s in D.DEFAULT_SCENARIOS if s["id"] == "gp_energy")
    assert "⚡️🔌" in D.scenario_example(en)


def test_auto_plan_energy_separate_when_big():
    war = [{"id": i, "text": "Обстріл Сум, дрон влучив у будинок, поранені"} for i in range(1, 4)]
    en_small = [{"id": 10, "text": "Через атаку знеструмлено підстанцію"}]
    plan = D.DigestMode.auto_plan(war + en_small)
    assert [p[0] for p in plan] == ["gp_war"] and 10 in plan[0][1]
    en_big = [{"id": 20 + i, "text": "Відключення світла, Укренерго, знеструмлено підстанції й тролейбуси"} for i in range(3)]
    plan = D.DigestMode.auto_plan(war + en_big)
    assert [p[0] for p in plan] == ["gp_war", "gp_energy"]
    shock = D.DigestMode.auto_plan([{"id": 99, "text": "Чоловіка уразило струмом на підстанції"}])
    assert shock[0][0] == "gp_energy"


def test_topic_rules_health_vs_war_energy():
    from plugins.newsroom.desk import WAR_RE, SHOCK_RE
    import re
    assert re.search(WAR_RE, "госпіталізовано після обстрілу")
    assert re.search(SHOCK_RE, "юнака уразило струмом")


def test_disaster_format_and_auto():
    ids = {s["id"] for s in D.DEFAULT_SCENARIOS}
    assert "gp_disaster" in ids
    plan = D.DigestMode.auto_plan([{"id": 5, "text": "Циклон Арнаб приніс повінь в Індії"}])
    assert plan[0][0] == "gp_disaster"


def test_day_format_style():
    st = D.format_style("gp_day")
    assert "ФОРМАТ РЕДАКЦІЇ" in st and "День дикої їжі" in st and "Диктант" in st


def test_agro_park_formats():
    ids = {s["id"] for s in D.DEFAULT_SCENARIOS}
    assert {"gp_agro", "gp_park", "gp_day"} <= ids
    assert D.DigestMode.auto_plan([{"id": 1, "text": "Національний природний парк «Черемоський» запрошує"}])[0][0] == "gp_park"
    assert D.DigestMode.auto_plan([{"id": 2, "text": "Як вдобрювати город і коли сіяти моркву, врожай"}])[0][0] == "gp_agro"


def test_links_formats_need_several_site_articles():
    assert D.site_articles([{"url": "https://greenpost.ua/news/a", "text": ""}, {"url": "https://x.com", "text": ""}]) == 1
    h = next(s for s in D.DEFAULT_SCENARIOS if s["id"] == "gp_health")
    assert h.get("links") and "ТУТ" in D.scenario_example(h)


def test_env_format():
    assert D.DigestMode.auto_plan([{"id": 3, "text": "На Одещині заборонять вилов раків, штраф за кожного рака"}])[0][0] == "gp_env"
