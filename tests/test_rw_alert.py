"""🚂 06.12: тариф Railway вичерпано (лишилось ≤ $0.01) — сповіщення: коли вимкнеться, до котрої, чому, що зробити."""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _fn():
    src = open(os.path.join(ROOT, "bot.py"), encoding="utf-8").read()
    i = src.index("def rw_alert_text(")
    j = src.index("\nasync def rw_alert(", i)
    from datetime import datetime, timezone, timedelta
    ns = {"datetime": datetime, "TZ": timezone(timedelta(hours=2))}
    exec(src[i:j], ns)  # noqa: S102 — лише чиста функція тексту
    return ns["rw_alert_text"]


def test_alert_text():
    t = _fn()(1.4, 1.0, "2027-01-05T00:00:00.000Z", "always")
    assert "до 05.01 о 02:00" in t and "перевищено на $0.40" in t and "$1.40" in t
    assert "Hobby" in t and "Сон + будильник" in t and "Рятувальна копія" in t
    t2 = _fn()(4.995, 5.0, "", "timer")
    assert "до початку нового періоду" in t2 and "рідше" in t2 and "перевищено" not in t2
    assert re.search(r"\$0\.01", t2)
    assert sys
