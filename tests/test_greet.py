import datetime as dt

from plugins.editorial.greet import easter, holidays_on


def test_easter_and_holidays():
    assert easter(2026) == dt.date(2026, 4, 12) and easter(2027) == dt.date(2027, 5, 2)
    assert holidays_on(dt.date(2026, 12, 25))[0][1] == "Різдво Христове"
    assert holidays_on(dt.date(2026, 4, 12)) == [("easter", "Великдень")]
    assert "Новий рік" in holidays_on(dt.date(2027, 1, 1))[0][1]
