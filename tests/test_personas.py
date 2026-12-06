import personas as PS


def test_parse_new_and_find():
    p = PS.parse_new("Лісничий\nТи — досвідчений лісничий, пояснюєш просто.")
    assert p["name"].endswith("Лісничий") and "лісничий" in p["prompt"]
    assert PS.find(p["id"], [p]) == PS.own([p])[0]
    assert PS.find("p_editor", None)["name"].startswith("📰")
    assert PS.find("0", [p]) is None


def test_prompt_for_empty():
    assert PS.prompt_for(None) == ""
    assert "Коректор" in PS.prompt_for(PS.find("p_proof", []))


def test_parse_rejects_empty():
    assert PS.parse_new("  ") is None
