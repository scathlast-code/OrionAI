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
