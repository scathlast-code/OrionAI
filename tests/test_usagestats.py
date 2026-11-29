import time

import usagestats as U


def test_user_and_all_stats():
    now = time.time()
    recs = [{"t": now - 60, "u": 5, "k": "кнопка", "w": "m:pl:med:x"}, {"t": now - 2 * 86400, "u": 5, "k": "текст", "w": "текст"},
            {"t": now - 40 * 86400, "u": 5, "k": "файл", "w": "photo"}, {"t": now - 10, "u": 7, "k": "кнопка", "w": "m:nt"}]
    labels = {"m:pl:med": "⬇️ Завантажити", "m:nt": "📝 Нотатки"}
    s = U.user_stats(recs, 5, labels, ai_msgs=3, ai_dialogs=1, now=now)
    assert (s["total"], s["d7"], s["d30"], s["files"]) == (3, 2, 2, 1) and s["top"] == [("⬇️ Завантажити", 1)]
    assert "Питань до ШІ: 3" in U.user_text("X", s)
    t = U.all_text([(5, "A", s), (7, "B", U.user_stats(recs, 7, labels, now=now))], recs, labels, now=now)
    assert "Учасників: <b>2</b>" in t and "1. A" in t
