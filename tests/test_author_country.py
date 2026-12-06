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
