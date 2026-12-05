"""🛰 Системні сповіщення: вебхук GitHub/Railway/довільний, важливість, прочитано, «нагадати пізніше», рядок у привітанні."""
import time

import sysnotices as S


def mk():
    kv = {}
    return S.Notices(lambda k: kv.get(k), lambda k, v: kv.__setitem__(k, v))


def test_webhooks_and_greeting():
    n = mk()
    assert n.from_webhook({"action": "created", "alert": {"summary": "New sign-in to your account", "html_url": "https://github.com/x"},
                           "repository": {"full_name": "a/b"}}, {"X-GitHub-Event": "security_advisory", "X-GitHub-Delivery": "d1"})
    assert not n.from_webhook({"action": "created"}, {"X-GitHub-Event": "security_advisory", "X-GitHub-Delivery": "d1"})  # повтор
    assert n.from_webhook({"type": "DEPLOY", "status": "FAILED", "service": {"name": "orion"}, "id": "r1"})
    assert n.from_webhook({"source": "billing", "title": "Оплатіть акаунт", "text": "картка відхилена"})
    assert len(n.unread()) == 3 and all(x["imp"] for x in n.unread())
    line = n.greet_line()
    assert "3" in line and "GitHub" in line and "Railway" in line and "важливих: 3" in line


def test_read_and_snooze():
    n = mk()
    n.add("github", "A")
    n.add("github", "B")
    a, b = n.all()
    n.mark_read(a["id"])
    assert [x["title"] for x in n.unread()] == ["B"]
    n.snooze(b["id"], 3600)
    assert n.unread() == [] and len(n.snoozed()) == 1 and n.greet_line() == ""
    items = n.all()
    items[1]["snooze"] = time.time() - 1
    n._save(items)
    due = n.due_reminders()
    assert [x["title"] for x in due] == ["B"] and n.due_reminders() == [] and len(n.unread()) == 1
