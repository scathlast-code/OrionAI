"""🩺 Сторож циклу подій: якщо бот «завис» (щось важке виконується просто в головному циклі й кнопки не відповідають),
записує в журнал, скільки секунд і ЩО саме його тримало. Поки бот висить, кожні пів секунди знімаємо стек головного потоку;
коли відпустило — пишемо справжню тривалість, а в ПЕРШОМУ рядку — наше місце в коді, яке трапилось найчастіше
(журнал помилок показує лише перший рядок, тож причина має бути там, а не в хвості)."""
from __future__ import annotations

import asyncio
import collections
import logging
import os
import sys
import threading
import time
import traceback

log = logging.getLogger("orion.loopwatch")
STATE = {"beat": time.monotonic(), "worst": 0.0, "stalls": 0, "last": ""}
ROOT = os.path.dirname(os.path.abspath(__file__))
SKIP = ("loopwatch.py",)


async def heartbeat(period=0.25):
    while True:
        STATE["beat"] = time.monotonic()
        await asyncio.sleep(period)


def culprit(frame):
    """→ («bot.py:123 diag_collect ← bot.py:99 scr_diag», повний стек). Беремо найглибші кадри нашого коду, а не бібліотек."""
    if frame is None:
        return "невідомо", "?"
    st = traceback.extract_stack(frame, limit=40)
    ours = [f for f in st if f.filename.startswith(ROOT) and "site-packages" not in f.filename
            and not f.filename.endswith(SKIP)]
    lib = st[-1] if st else None
    where = " ← ".join(f"{os.path.relpath(f.filename, ROOT)}:{f.lineno} {f.name}" for f in reversed(ours[-2:])) or "невідомо"
    if lib is not None and (not ours or lib is not ours[-1]):
        where += f" (усередині {os.path.basename(lib.filename)}:{lib.name})"
    return where, "".join(traceback.format_list(st[-12:]))


def _watch(main_ident, limit, hard=30.0):
    samples, stacks, start = collections.Counter(), {}, None
    while True:
        time.sleep(0.5)
        lag = time.monotonic() - STATE["beat"]
        STATE["worst"] = max(STATE["worst"], lag)
        if lag > limit:
            if start is None:
                start = STATE["beat"]
                samples.clear()
                stacks.clear()
            where, stack = culprit(sys._current_frames().get(main_ident))
            samples[where] += 1
            stacks.setdefault(where, stack)
            if lag < hard:
                continue
        if start is not None and samples:
            dur = (time.monotonic() if lag > limit else STATE["beat"]) - start
            where, _n = samples.most_common(1)[0]
            STATE["stalls"] += 1
            STATE["last"] = where
            log.warning("🐢 бот завис на %.1f с (кнопки не відповідали) — тримало: %s\n%s", dur, where, stacks[where])
            start = None
            samples.clear()


def start(limit=2.0):
    """Викликати зсередини циклу подій."""
    asyncio.get_running_loop().create_task(heartbeat())
    t = threading.Thread(target=_watch, args=(threading.get_ident(), limit), name="loopwatch", daemon=True)
    t.start()
    return t
