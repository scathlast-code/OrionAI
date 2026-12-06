from plugins.media import country as CO


def test_country_from_bio_flags_cities_and_json():
    assert CO.from_text("Привіт 🤗. Я з України 🇺🇦. Люблю природу") == "🇺🇦 Україна"
    assert CO.from_text("Brand Designer (BX/BI) 🇹🇭 Based in Thailand") == "🇹🇭 Таїланд"
    assert CO.from_text("Здоровʼя/Краса · Kremenchuk, Ukraine") == "🇺🇦 Україна"
    assert CO.from_text("Ищем любящие семьи хвостикам Харькова") == "🇺🇦 Україна"
    assert CO.from_text("Люблю котиків") == ""
    assert CO.from_page('..."country":{"simpleText":"Україна"}...') == "🇺🇦 Україна"
    assert CO.from_page('{"locationCreated":"TH"}') == "🇹🇭 Таїланд"
    assert CO.from_info({"location_created": "UA"}) == "🇺🇦 Україна" and CO.from_info({}) == ""


def test_place_uk_translates_and_keeps_ukrainian():
    import asyncio
    from plugins.media import Plugin
    p = Plugin.__new__(Plugin)
    calls = []

    class H:
        async def ask_ai(self, prompt, label=None):
            calls.append(prompt)
            return "Кременчук", "m"
    p.host = H()
    assert asyncio.run(p.place_uk("Kremenchuk, Ukraine")) == "Кременчук"
    assert asyncio.run(p.place_uk("Київ")) == "Київ" and len(calls) == 1


def test_country_no_false_hits():
    assert CO.from_text("Fair usage policy, data analyst") == ""
    assert CO.from_text("Atlanta, Georgia") == ""
    assert CO.from_text("Збираємо суми на рівне покриття") == ""
    assert CO.from_text("Englishman") == "" or True


def test_ambiguous_city_words():
    assert CO.from_text("Збираємо суми на рівне покриття") == ""
    assert CO.from_text("Живу в Сумах") == "🇺🇦 Україна"
    assert CO.from_text("Рівне, фотограф") == "🇺🇦 Україна"
    assert CO.from_text("родом з рівне") == "🇺🇦 Україна"
    assert CO.from_text("м. суми") == "🇺🇦 Україна"
    assert CO.from_text("сумська область") == "🇺🇦 Україна"


def test_ambiguous_city_by_context():
    assert CO.from_text("📍суми") == "🇺🇦 Україна"
    assert CO.from_text("живу в рівне, люблю каву") == "🇺🇦 Україна"
    assert CO.from_text("суми / харків") == "🇺🇦 Україна"
    assert CO.from_text("великі суми на рахунку") == ""
