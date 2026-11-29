"""📊 Статистика користування ботом: окремо кожного учасника й загальна по всіх.

Джерела — те, що бот і так записує: журнал дій (activity/*.jsonl: кнопки, команди, тексти, файли) і розмови з ШІ (messages).
Нічого нового про людей не збирається.
"""
from __future__ import annotations

import collections
import datetime as dt
import json
import os
import time

DAY = 86400


def journal(folder, since):
    """Записи журналу з часу since: [{t, u, k, w}]."""
    d = os.path.join(folder, "activity")
    if not os.path.isdir(d):
        return []
    out = []
    first = time.strftime("%Y-%m", time.localtime(since))
    for name in sorted(os.listdir(d)):
        if not name.endswith(".jsonl") or name[:7] < first:
            continue
        try:
            with open(os.path.join(d, name), encoding="utf-8") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if r.get("t", 0) >= since and r.get("u"):
                        out.append(r)
        except OSError:
            continue
    return out


def section_of(data, labels):
    """Кнопка → розділ (за найдовшим відомим префіксом)."""
    if not data:
        return ""
    parts = data.split(":")
    for n in range(min(4, len(parts)), 1, -1):
        key = ":".join(parts[:n])
        if key in labels:
            return labels[key]
    return labels.get(":".join(parts[:2]), "")


def user_stats(recs, uid, labels, ai_msgs=0, ai_dialogs=0, now=None):
    now = now or time.time()
    mine = [r for r in recs if r.get("u") == uid]
    kinds = collections.Counter(r.get("k") for r in mine)
    secs = collections.Counter(s for s in (section_of(r.get("w"), labels) for r in mine if r.get("k") == "кнопка") if s)
    days30 = {time.strftime("%Y-%m-%d", time.localtime(r["t"])) for r in mine if r["t"] >= now - 30 * DAY}
    hours = collections.Counter(time.localtime(r["t"]).tm_hour for r in mine)
    return {
        "total": len(mine),
        "d7": sum(1 for r in mine if r["t"] >= now - 7 * DAY),
        "d30": sum(1 for r in mine if r["t"] >= now - 30 * DAY),
        "days30": len(days30),
        "first": min((r["t"] for r in mine), default=0),
        "last": max((r["t"] for r in mine), default=0),
        "buttons": kinds.get("кнопка", 0), "texts": kinds.get("текст", 0) + kinds.get("команда", 0), "files": kinds.get("файл", 0),
        "top": secs.most_common(5), "hour": hours.most_common(1)[0][0] if hours else None,
        "ai_msgs": ai_msgs, "ai_dialogs": ai_dialogs,
    }


def fmt_day(t, tz=None):
    return dt.datetime.fromtimestamp(t, tz).strftime("%d.%m.%Y %H:%M") if t else "—"


def user_text(name, s, tz=None):
    L = [f"📊 <b>Статистика: {name}</b>", ""]
    if not s["total"] and not s["ai_msgs"]:
        return "\n".join(L + ["Поки жодної дії в боті."])
    L += [f"Уперше: {fmt_day(s['first'], tz)} · востаннє: {fmt_day(s['last'], tz)}",
          f"Дій: за 7 днів <b>{s['d7']}</b> · за 30 днів <b>{s['d30']}</b> · усього <b>{s['total']}</b>",
          f"Активних днів за місяць: <b>{s['days30']}</b>" + (f" · найчастіше о {s['hour']:02d}:00" if s["hour"] is not None else ""),
          f"Натискань кнопок: {s['buttons']} · повідомлень і команд: {s['texts']} · файлів: {s['files']}",
          f"Питань до ШІ: {s['ai_msgs']} у {s['ai_dialogs']} розмовах"]
    if s["top"]:
        L += ["", "<b>Найчастіше відкриває:</b>"] + [f"• {sec} — {n}" for sec, n in s["top"]]
    return "\n".join(L)


def all_text(rows, recs, labels, now=None, tz=None):
    """rows: [(uid, name, stats)] — загальна статистика й рейтинг учасників."""
    now = now or time.time()
    act7 = sum(1 for _u, _n, s in rows if s["d7"])
    act30 = sum(1 for _u, _n, s in rows if s["d30"])
    secs = collections.Counter(s for s in (section_of(r.get("w"), labels) for r in recs if r.get("k") == "кнопка") if s)
    L = ["📊 <b>Статистика користування · усі</b>", "",
         f"Учасників: <b>{len(rows)}</b> · активні за 7 днів: <b>{act7}</b> · за 30 днів: <b>{act30}</b>",
         f"Дій за 30 днів: <b>{sum(s['d30'] for _u, _n, s in rows)}</b> · питань до ШІ: <b>{sum(s['ai_msgs'] for _u, _n, s in rows)}</b>"]
    if secs:
        L += ["", "<b>Найпопулярніші розділи (30 днів):</b>"] + [f"• {sec} — {n}" for sec, n in secs.most_common(6)]
    L += ["", "<b>Хто найактивніший (30 днів):</b>"]
    for i, (_u, name, s) in enumerate(sorted(rows, key=lambda x: -x[2]["d30"])[:15], 1):
        L.append(f"{i}. {name} — {s['d30']} дій · {s['days30']} дн. · востаннє {fmt_day(s['last'], tz)[:5] if s['last'] else '—'}")
    return "\n".join(L)[:4000]
