import os
import subprocess
import sys

CODE = r'''
import os, sys
sys.path.insert(0, os.getcwd())
os.environ.update(TELEGRAM_TOKEN="1:x", ALLOWED_USERS="111", DB_PATH="/tmp/tpack/bot.db", MCP_SECRET="s" * 20)
os.makedirs("/tmp/tpack", exist_ok=True)
import bot
rows = [[("📋 Контент-план", "m:a")], [("⚠️ Важливі", "m:b")], [("🔔 Попередження", "m:c")], [("— Розділ —", "m:noop")],
        [("📅 Сьогодні", "m:d")], [("📋 Контент-план", "m:a")], [("Дуже довга назва кнопки на весь ряд", "m:e")], [("« Назад", "m:f")]]
out = bot.pack_rows(bot._fit_button_rows(rows))
labels = [[t for t, _ in r] for r in out]
assert labels[0] == ["📋 Контент-план", "⚠️ Важливі", "🔔 Попередження"] or labels[0] == ["📋 Контент-план", "⚠️ Важливі"], labels
flat = [t for r in labels for t in r]
assert flat.count("📋 Контент-план") == 1, labels
assert ["— Розділ —"] in labels and ["« Назад"] in labels
print("OK pack")
'''


def test_pack_rows():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    r = subprocess.run([sys.executable, "-c", CODE], cwd=root, capture_output=True, text=True, timeout=120)
    assert "OK pack" in r.stdout, r.stdout[-800:] + r.stderr[-1500:]
