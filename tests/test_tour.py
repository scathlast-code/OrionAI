import tour


def test_tour_cards_and_navigation():
    n = len(tour.STEPS)
    t, rows = tour.screen(0)
    assert "OrionAI" in t and f"1/{n}" in t
    flat = [d for r in rows for _t, d in r]
    assert "m:tour:1" in flat and "m:home" in flat and not any(d == "m:tour:-1" for d in flat)
    t, rows = tour.screen(n - 1)
    flat = [(x, d) for r in rows for x, d in r]
    assert ("✅ Почати", "m:home") in flat and f"{n}/{n}" in t
    acts = [s[2][1] for s in tour.STEPS if s[2]]
    assert {"m:pl:news", "m:pl:med", "m:pl:red", "m:st"} <= set(acts)
