import asyncio

import langguard as L


def test_russian_detection_and_quotes():
    reply = "🎵 …кабы не было зимы в городах и сёлах\n\nЗимняя классика из Простоквашино. Продолжим о зиме или обсудим что-то ещё?"
    assert L.russian(reply) is True
    ok = "🎵 …кабы не было зимы в городах и сёлах\n\nЗимова класика з «Простоквашино». Продовжимо про зиму чи повернемося до задач?"
    assert L.russian(ok) is not True
    assert not L.wants_other_lang("(Це розшифровка мого голосового — там може бути пісня чи чужа мова. Відповідай мені українською.)\nИ кружила бы малышня возле снежной бабы")
    assert L.wants_other_lang("Ответь по-русски, пожалуйста")


def test_to_ukrainian_uses_model():
    async def ask(prompt):
        return "🎵 …кабы не было зимы\n\nЗимова класика. Продовжимо про зиму чи повернемося до задач GreenPost?"
    out = asyncio.run(L.to_ukrainian("🎵 …кабы не было зимы\n\nЗимняя классика. Продолжим о зиме или вернёмся к задачам?", ask))
    assert out.startswith("🎵") and "Продовжимо" in out
