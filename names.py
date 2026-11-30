"""👥 Одна людина — кілька імен. Це НЕ загальне правило для всіх Саш чи Лар: це прив'язки КОНКРЕТНИХ людей редакції,
які вказав власник (30.11.2026). Зберігаються в базі (kv «name_aliases»), їх можна змінити; нові люди з такими самими
іменами автоматично не зливаються — лише якщо власник додасть їх сюди.
Регістр не має значення. canon() повертає одне ім'я (як у контент-плані)."""
from __future__ import annotations

ALIASES = {
    "ЛЮДА": ["ЛЮДМИЛА", "ЛЮДА"],
    "ОЛЕКСАНДР": ["САША", "ОЛЕКСАНДР", "ВАСИЛІСК", "СММ", "SMM", "ITESCVH"],
    "ЛАРИСА": ["ЛАРА", "ЛАРИСА", "LARANIKOS"],
    "КАТЕРИНА": ["КАТЯ", "КАТЕРИНА", "ЕКАТЕРИНА"],
    "ВАЛЕНТИН": ["ВАЛЕНТИН", "VALENTINBEZPEKA"],
    "АЛЬОНА": ["АЛЬОНА", "АЛЕНА", "АЛЁНА"],
}
_MAP = {a.upper(): k for k, v in ALIASES.items() for a in v}
DROP = {"КАТРУСЯ", "РАДЧЕНКО ЛЮДМИЛА", "RADCHENKO_LYUDMYLA", "ЛЮДОЧКА", "АЛЕКСАНДР"}  # власник прибрав ці варіанти (30.11)


def drop_forms(forms=DROP):
    """Прибрати варіанти імен з усіх людей (і з бази)."""
    global _MAP
    for k in list(ALIASES):
        ALIASES[k] = [x for x in ALIASES[k] if x not in forms]
    _MAP = {a: k for k, v in ALIASES.items() for a in v + [k]}
    if SAVE:
        SAVE(ALIASES)


# Інші люди з таким самим іменем, яких бот НЕ вважає «нашими»: не вітає, не позначає в контент-плані й серед авторів.
# У головному чаті два Олександри: «Олександр сисадмін» — зовсім інша людина, ніж Олександр (Саша, Василіск, SMM).
EXCLUDE = {"ОЛЕКСАНДР СИСАДМІН", "САША СИСАДМІН", "СИСАДМІН"}
SAVE_EXCL = None


def excluded(name):
    n = " ".join(str(name or "").replace("@", "").split()).upper()
    return n in EXCLUDE


def load_excluded(lst):
    global EXCLUDE
    if isinstance(lst, list) and lst:
        EXCLUDE = {" ".join(str(x).split()).upper() for x in lst}


def label(name):
    """«САША · ОЛЕКСАНДР · ВАСИЛІСК» — імена людини (без нікнеймів латиницею з «_»)."""
    c = canon(name)
    cyr = lambda x: any("А" <= ch <= "ЯЄІЇҐ" or ch in "ЄІЇҐЁ" for ch in x)
    rest = [x for x in ALIASES.get(c, []) if x != c and (cyr(x) or len(x) <= 4)]
    return " · ".join([c] + rest[:4])


def set_names(name, new, keep=()):
    """Записати людині імена одним махом: «Саша, Олександр, Василіск, SMM». Нікнейми (з «_»/латиницею з акаунтів) лишаються."""
    global _MAP
    c = canon(name)
    vals = [" ".join(x.split()).upper() for x in new if x and x.strip()]
    vals = [v for v in vals if not excluded(v)]
    keep = [x for x in ALIASES.get(c, []) if "_" in x or x in {k.upper() for k in keep}]
    for v in vals:  # ім'я, що було в іншої людини, переходить сюди
        o = _MAP.get(v)
        if o and o != c:
            ALIASES[o] = [x for x in ALIASES.get(o, []) if x != v]
    ALIASES[c] = sorted(set(vals) | set(keep) | {c})
    _MAP = {a: k for k, v in ALIASES.items() for a in v + [k]}
    if SAVE:
        SAVE(ALIASES)
    return c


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
