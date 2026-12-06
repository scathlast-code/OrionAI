"""😴 Ворота сну: у режимах сну фонові цикли (моніторинг, контент-план, погода, звіти…) працюють лише кілька хвилин
після пробудження чи вашої дії, а далі чекають. Тоді бот 10 хв нічого не надсилає в мережу — і Railway його присипляє
(сплячий сервіс не коштує нічого). У режимі «завжди активний» ворота завжди відчинені — усе як раніше."""
from __future__ import annotations

import asyncio
import os
import time

WINDOW = int(os.environ.get("SLEEP_WINDOW", "360"))  # скільки секунд після пробудження чи дії бот працює у фоні (6 хв)
_state = {"t": time.time()}  # запуск сервера — теж пробудження (сплячий сервіс Railway запускається заново)
_mode = {"fn": lambda: "always"}


def set_mode(fn):
    """fn() -> «always» | інший режим (сон). Задає ядро бота."""
    _mode["fn"] = fn


def sleepy():
    try:
        return _mode["fn"]() != "always"
    except Exception:  # noqa: BLE001
        return False


def touch():
    """Пробудження, повідомлення, натискання, запит застосунку — відчиняємо ворота на WINDOW секунд."""
    _state["t"] = time.time()


def awake():
    return not sleepy() or time.time() - _state["t"] < WINDOW


def left():
    """Скільки секунд ще відчинено (для «Режиму роботи»)."""
    return max(0, int(WINDOW - (time.time() - _state["t"]))) if sleepy() else None


async def wait():
    """На початку кожного кола фонового циклу: у режимі сну, коли ворота зачинено, — чекаємо наступного пробудження.
    Перевірка лише в пам'яті, без мережі — тож не заважає засинати."""
    while not awake():
        await asyncio.sleep(15)


def before(hm, minutes):
    """«07:30», 3 -> «07:27»: пробудження трохи раніше, щоб устигнути."""
    h, m = (int(x) for x in str(hm).split(":"))
    t = (h * 60 + m - minutes) % 1440
    return f"{t // 60:02d}:{t % 60:02d}"


_idle = []


def on_idle(fn):
    """async fn() — виконати, коли ворота зачиняються (напр. роз'єднати постійні з'єднання, що не дають заснути)."""
    _idle.append(fn)
    return fn


async def watch():
    """Фоново (лише в пам'яті): щойно ворота зачинились — один раз роз'єднуємо постійні з'єднання."""
    closed = False
    while True:
        await asyncio.sleep(15)
        if awake():
            closed = False
            continue
        if closed:
            continue
        closed = True
        for fn in list(_idle):
            try:
                await fn()
            except Exception:  # noqa: BLE001
                pass
