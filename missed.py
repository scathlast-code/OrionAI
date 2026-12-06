"""📭 Повідомлення, надіслані, поки бот був ВИМКНЕНИЙ (не сон, а зупинений сервер): бот їх бачить і зберігає,
але сам не реагує — лише коротко каже людині, що їх отримав, і відповідає на них, тільки якщо людина попросить.

Як відрізняємо від сну: розбудити сплячий бот може саме повідомлення — воно свіже (секунди). Повідомлення,
старші за запуск сервера більш ніж на SKEW секунд, писались, коли бот не працював зовсім."""
from __future__ import annotations

import asyncio
import json
import logging
import time

log = logging.getLogger("orion.missed")

START = time.time()
SKEW = 180  # звичайне оновлення бота триває секунди — такі повідомлення обробляємо як завжди
_pending: dict[int, list] = {}  # чат -> [Update.to_dict()]
_timers: dict[int, asyncio.Task] = {}


def is_missed(update) -> bool:
    m = getattr(update, "message", None) or getattr(update, "edited_message", None)
    if not m or getattr(m.chat, "type", "") != "private" or not m.date:
        return False
    return m.date.timestamp() < START - SKEW


def store(kv_get, kv_set, chat, upd_dict):
    lst = json.loads(kv_get(f"missed:{chat}") or "[]")
    lst.append(upd_dict)
    kv_set(f"missed:{chat}", json.dumps(lst[-200:], ensure_ascii=False, default=str))


def load(kv_get, chat):
    try:
        return json.loads(kv_get(f"missed:{chat}") or "[]")
    except ValueError:
        return []


def clear(kv_set, chat):
    kv_set(f"missed:{chat}", "[]")


def summary(items, tz):
    """Текст для людини: скільки, з котрої до котрої, перші рядки."""
    from datetime import datetime
    ds = sorted(int(((u.get("message") or {}).get("date")) or 0) for u in items)
    when = ""
    if ds and ds[0]:
        a, b = datetime.fromtimestamp(ds[0], tz), datetime.fromtimestamp(ds[-1], tz)
        when = (f" (о {a.strftime('%d.%m %H:%M')})" if a.strftime("%d%H%M") == b.strftime("%d%H%M") else
                f" (з {a.strftime('%d.%m %H:%M')} до {b.strftime('%H:%M' if a.date() == b.date() else '%d.%m %H:%M')})")
    lines = [f"📭 Поки бот був вимкнений{when}, ви надіслали {len(items)} повідомл. Я їх отримав і бачу, але не відповідав.",
             "Відповісти на них зараз?"]
    for u in items[:5]:
        m = u.get("message") or {}
        t = (m.get("text") or m.get("caption") or ("📎 файл" if any(k in m for k in ("document", "photo", "video", "voice", "audio")) else "…"))
        lines.append("• " + " ".join(str(t).split())[:80])
    if len(items) > 5:
        lines.append(f"… і ще {len(items) - 5}")
    return "\n".join(lines)
