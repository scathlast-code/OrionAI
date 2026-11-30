"""👥 Одна людина — кілька імен. Це НЕ загальне правило для всіх Саш чи Лар: це прив'язки КОНКРЕТНИХ людей редакції,
які вказав власник (30.11.2026). Зберігаються в базі (kv «name_aliases»), їх можна змінити; нові люди з такими самими
іменами автоматично не зливаються — лише якщо власник додасть їх сюди.
Регістр не має значення. canon() повертає одне ім'я (як у контент-плані)."""
from __future__ import annotations

ALIASES = {
    "ЛЮДА": ["ЛЮДМИЛА", "ЛЮДА", "ЛЮДОЧКА", "РАДЧЕНКО ЛЮДМИЛА", "RADCHENKO_LYUDMYLA"],
    "ОЛЕКСАНДР": ["САША", "ОЛЕКСАНДР", "АЛЕКСАНДР", "ВАСИЛІСК", "ITESCVH"],
    "ЛАРИСА": ["ЛАРА", "ЛАРИСА", "LARANIKOS"],
    "КАТЕРИНА": ["КАТЯ", "КАТЕРИНА", "КАТРУСЯ", "ЕКАТЕРИНА"],
    "ВАЛЕНТИН": ["ВАЛЕНТИН", "VALENTINBEZPEKA"],
    "АЛЬОНА": ["АЛЬОНА", "АЛЕНА", "АЛЁНА"],
}
_MAP = {a.upper(): k for k, v in ALIASES.items() for a in v}


def load(groups):
    """Прив'язки з бази: {ім'я: [інші імена]} — замінюють типові."""
    global ALIASES, _MAP
    if isinstance(groups, dict) and groups:
        ALIASES = {k.upper(): [x.upper() for x in v] for k, v in groups.items()}
        _MAP = {a: k for k, v in ALIASES.items() for a in v + [k]}


def canon(name):
    """Ім'я → одне ім'я людини (великими літерами); незнайоме — просто великими літерами."""
    n = " ".join(str(name or "").replace("@", "").split()).upper()
    return _MAP.get(n, n)


def same(a, b):
    return bool(a) and bool(b) and canon(a) == canon(b)


def all_names(name):
    """Усі відомі імена людини (для пошуку в текстах)."""
    c = canon(name)
    return sorted(set(ALIASES.get(c, [c])) | {c})


SAVE = None  # бот підставляє функцію, що зберігає прив'язки в базу


def merge(target, other):
    """Поєднати людей: other (і всі його імена) стає ще одним іменем target. -> канонічне ім'я target."""
    global _MAP
    t, o = canon(target), canon(other)
    if t == o:
        return t
    group = set(ALIASES.get(t, [t])) | set(ALIASES.get(o, [o])) | {t, o}
    ALIASES.pop(o, None)
    ALIASES[t] = sorted(group)
    _MAP = {a: k for k, v in ALIASES.items() for a in v + [k]}
    if SAVE:
        SAVE(ALIASES)
    return t


def split(name):
    """Роз'єднати: ім'я знову окрема людина."""
    global _MAP
    n = " ".join(str(name or "").split()).upper()
    c = canon(n)
    if c == n:
        return
    ALIASES[c] = [x for x in ALIASES.get(c, []) if x != n]
    _MAP = {a: k for k, v in ALIASES.items() for a in v + [k]}
    if SAVE:
        SAVE(ALIASES)
