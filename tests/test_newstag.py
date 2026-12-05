"""Тема репосту: причина важливіша за наслідок; «ок» з темою, географією, часом і номером."""
import topicsort as TS
import newstag as NT


def test_cause_beats_consequence():
    assert TS.main_and_mixed("Через обстріл п'ятьох людей госпіталізували, лікарі борються за життя")[0] == "war"
    assert TS.main_and_mixed("Енергетика травмувало, його доставили до лікарні")[0] == "energy"
    assert TS.main_and_mixed("Через негоду та сніг без світла 200 сіл")[0] == "energy"
    assert TS.main_and_mixed("Жінка захворіла через мороз і сніг")[0] == "health"
    assert TS.main_and_mixed("Чоловіка покусала хвора худоба, його госпіталізували")[0] == "eco"
    assert TS.main_and_mixed("У фермера втекла худоба, шукали всім селом")[0] == "agro"
    assert TS.main_and_mixed("Жінка доглядає худобу попри обстріли поблизу ферми")[0] in ("agro", "war")
    assert TS.main_and_mixed("Через обстріл п'ятьох людей госпіталізували")[1] == []  # не «змішана» новина


def test_ack_line():
    line = NT.ack_line("Вночі на Харківщині обстріл: поранено двох людей", 3)
    assert line.startswith("ок · ⚔️") and "Харківщина" in line and "вночі" in line and line.endswith("№3")
    assert NT.ack_line("Щось без теми", 1) == "ок · 📰 новина · №1"
