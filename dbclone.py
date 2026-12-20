"""🔁 Кілька хостингів по черзі (Railway, Render…): бази переходять разом із ботом.

Спільне сховище — закріплена «🛟 рятувальна копія» в чаті власника з ботом (Telegram, безкоштовно, без нових ключів:
її бачить будь-яка копія бота з тим самим TELEGRAM_TOKEN). Працює лише одна копія за раз.

- Під час запуску: база порожня (Render без диска) — відновлюємося з копії; база є, але закріплена копія новіша
  й зроблена іншою копією бота — теж відновлюємося (попередня база лишається поруч як *.pre-restore-…).
- Після запуску й під час зупинки (SIGTERM): якщо дані змінились від останньої копії або закріплена — не наша,
  вивантажуємо свіжу копію. Наступний хостинг при старті підхопить саме її.

Тут — лише рішення (чисті функції), щоб їх легко перевірити тестами; надсилання й відновлення — у bot.py.
"""
from __future__ import annotations

import os

TG_DOWNLOAD_LIMIT = 20 * 1024 * 1024  # більший файл бот не може скачати з Telegram — автовідновлення неможливе
SAFE_SIZE = 19 * 1024 * 1024
SLACK = 60  # с: різниця годинників і час надсилання


def enabled() -> bool:
    return os.environ.get("DB_CLONE", "1").strip().lower() not in ("0", "no", "off", "false", "ні")


def should_restore(local_empty: bool, pinned_id, pinned_ts, local_msg_id, local_ts) -> bool:
    """Чи брати закріплену копію замість локальної бази."""
    if not pinned_id:
        return False
    if local_empty:
        return True
    if str(pinned_id) == str(local_msg_id or ""):
        return False  # це наша власна остання копія — локальна база не старша за неї
    try:
        return float(pinned_ts or 0) > float(local_ts or 0) + SLACK
    except (TypeError, ValueError):
        return False


def should_upload(fingerprint: str, last_hash, pinned_id, local_msg_id, pinned_size=0) -> bool:
    """Чи вивантажити свіжу копію: дані змінились, закріплена копія — не наша (чи її немає),
    або вона завелика, щоб інший хостинг міг її скачати."""
    if fingerprint != (last_hash or ""):
        return True
    if (pinned_size or 0) > TG_DOWNLOAD_LIMIT:
        return True
    return not pinned_id or str(pinned_id) != str(local_msg_id or "")

