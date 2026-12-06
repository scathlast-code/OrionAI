"""📭 06.12: надіслане, поки бот був вимкнений, — бачимо й зберігаємо, але не реагуємо; свіже (сон, звичайне оновлення) — як завжди."""
import datetime as dt
import json
import time

from telegram import Chat, Message, Update, User

import missed


def _u(uid, ago, text="привіт", kind="private"):
    return Update(uid, message=Message(uid, dt.datetime.fromtimestamp(time.time() - ago, dt.timezone.utc), Chat(7, kind),
                                       from_user=User(7, "A", False), text=text))


def test_old_private_is_missed_fresh_is_not():
    missed.START = time.time()
    assert missed.is_missed(_u(1, 3600))
    assert not missed.is_missed(_u(2, 30))  # розбудило сплячого чи звичайне оновлення — відповідаємо як завжди
    assert not missed.is_missed(_u(3, 3600, kind="group"))  # групи й канали — як раніше (моніторинг)


def test_store_roundtrip_and_summary():
    kv = {}
    for i, t in enumerate(("перше", "друге")):
        missed.store(kv.get, kv.__setitem__, 7, json.loads(json.dumps(_u(10 + i, 3600 - i * 120, t).to_dict(), default=str)))
    items = missed.load(kv.get, 7)
    assert [Update.de_json(x, None).message.text for x in items] == ["перше", "друге"]
    s = missed.summary(items, dt.timezone(dt.timedelta(hours=2)))
    assert "2 повідомл." in s and "• перше" in s and "з " in s
    missed.clear(kv.__setitem__, 7)
    assert missed.load(kv.get, 7) == []
