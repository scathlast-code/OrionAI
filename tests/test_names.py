from names import all_names, canon, same


def test_aliases():
    assert canon("лара") == canon("Лариса") == "ЛАРИСА"
    assert same("Саша", "олександр") and same("катя", "КАТЕРИНА") and same("Людмила", "люда")
    assert canon("Петро") == "ПЕТРО" and "ЛАРА" in all_names("лариса")
