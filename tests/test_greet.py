import datetime as dt

from plugins.editorial.greet import easter, holidays_on


def test_easter_and_holidays():
    assert easter(2026) == dt.date(2026, 4, 12) and easter(2027) == dt.date(2027, 5, 2)
    assert holidays_on(dt.date(2026, 12, 25))[0][1] == "Різдво Христове"
    assert holidays_on(dt.date(2026, 4, 12))[0][:3] == ("easter", "Великдень", "09:00")
    ny = holidays_on(dt.date(2027, 1, 1))
    assert {(h[1], h[2]) for h in ny} == {("День Святого Василя Великого", "09:00"), ("Новий рік", "00:00")}
    assert holidays_on(dt.date(2026, 12, 24))[0][2] == "17:00" and holidays_on(dt.date(2026, 12, 31))[0][2] == "17:00"
    assert "засів" in holidays_on(dt.date(2027, 1, 1), "09:00")[0][3]
    from plugins.editorial.greet import slots_on
    assert slots_on(dt.date(2027, 1, 1), (), True) == ["00:00", "09:00"]
    assert slots_on(dt.date(2026, 12, 24)) == ["17:00"]


def test_names_many_and_namesake_excluded():
    import names as N
    old = dict(N.ALIASES)
    try:
        c = N.set_names("Катя", ["Катя", "Катерина"])
        assert c == "КАТЕРИНА" and N.canon("катя") == "КАТЕРИНА"
        assert N.canon("SMM") == "ОЛЕКСАНДР" and N.canon("Василіск") == "ОЛЕКСАНДР"
        assert N.canon("Олександр сисадмін") != "ОЛЕКСАНДР" and N.excluded("олександр  сисадмін")
        assert "ITESCVH" not in N.label("Саша") and "ВАСИЛІСК" in N.label("Саша")
    finally:
        N.load(old)


def test_official_names_and_queue(tmp_path):
    import asyncio
    from plugins import Host as H
    from plugins.editorial import Plugin
    from plugins.editorial.greet import has_name_forms, official
    assert official("ЛЮДА") == "Людмила" and official("ОЛЕКСАНДР") == "Олександр"
    assert has_name_forms("Вітаємо, Катю!") and has_name_forms("Сашко молодець") and not has_name_forms("Вітаємо зі святом!")
    sent = []

    async def notify(uid, text, rows=None):
        sent.append((text, rows))

    h = H(data_dir=str(tmp_path), admins=lambda: [1], is_admin=lambda u: True)
    h.notify = notify
    p = Plugin(h)
    p.host.notify_admins = lambda text, rows=None: notify(1, text, rows)

    async def present(chat, name):
        return [(100 + len(name), "")]
    p.present = present
    c = p.gcfg(); c["main_chat"] = -100; p.gsave(c)
    day = dt.date(2026, 11, 27)  # ДН Лариси
    import time as _t
    from plugins.editorial import greet as G
    now = dt.datetime(2026, 11, 26, 12).timestamp()  # «сьогодні» — напередодні, інакше черга старша за тиждень відсікається
    G.time = type("T", (), {"time": staticmethod(lambda: now), "sleep": _t.sleep, "monotonic": _t.monotonic})
    try:
        asyncio.run(p.greet_prepare(day))
    finally:
        G.time = _t
    q = p.gcfg()["queue"]
    assert len(q) == 1 and q[0]["st"] == "wait" and "Лариса" in p.compose(q[0]) and "Затвердити" in str(sent[-1][1])
    t, _ = asyncio.run(p.greet_action(1, "ok", q[0]["id"]))
    assert p.gcfg()["queue"][0]["st"] == "ok"
    t, _ = asyncio.run(p.greet_action(5, "ok", q[0]["id"]))
    assert "🔒" in t


def test_team_rules_apply_to_members():
    import json
    import roles
    store = {"roles": json.dumps({"team0": {"rules": {"m:pl:red": "deny"}, "cmds": ["utm"]}, "7": {"rules": {"m:pl:red:gr": "full"}}})}
    R = roles.Roles(lambda k: store.get(k), lambda k, v: store.__setitem__(k, v), lambda: [1], lambda: {}, teams=lambda u: ["team0"])
    assert R.perm(5, "m:pl:red:l") == "deny" and R.perm(7, "m:pl:red:gr") == "full" and R.perm(1, "m:pl:red") == "full"
    assert not R.cmd_allowed(5, "utm") and R.cmd_allowed(5, "start")


def test_air_stream_links():
    from plugins.newsroom import social as S
    assert S.parse("https://online.radio.ua:8000/live")[1].startswith("air:")
    assert S.parse("radio:https://example.com/live.m3u8") == ("social", "air:https://example.com/live.m3u8")
    assert S.parse("https://greenpost.ua/") is None
