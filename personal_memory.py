"""👤 Пам'ять про людину: те, що всі моделі бота знають про користувача в кожній розмові.

Доповнює «🧠 Пам'ять розмови» (скільки останніх повідомлень пам'ятати) — не замінює її.
Розділи: ядро (завжди в промпті, коротко), поточний фокус, правила (до 5), факти.
Вмикається/вимикається одним перемикачем у «🎛 Поведінці»; вимкнено — бот поводиться як раніше.
Зберігається в налаштуваннях людини (prefs → "pmem"), тож потрапляє в резервні копії разом з ними.
"""
import re

MAX_RULES = 5
MAX_FACTS = 40
CORE_MAX = 400
FOCUS_MAX = 280
FACT_MAX = 200

EMPTY = {"on": True, "learn": True, "core": "", "focus": "", "rules": [], "facts": []}


def norm(raw):
    m = dict(EMPTY)
    if isinstance(raw, dict):
        m.update({k: raw[k] for k in EMPTY if k in raw})
    m["rules"] = [str(x)[:FACT_MAX] for x in (m.get("rules") or []) if str(x).strip()][:MAX_RULES]
    m["facts"] = [str(x)[:FACT_MAX] for x in (m.get("facts") or []) if str(x).strip()][-MAX_FACTS:]
    m["core"] = str(m.get("core") or "")[:CORE_MAX]
    m["focus"] = str(m.get("focus") or "")[:FOCUS_MAX]
    m["on"] = bool(m.get("on", True))
    m["learn"] = bool(m.get("learn", True))
    return m


def is_empty(m):
    return not (m["core"] or m["focus"] or m["rules"] or m["facts"])


def prompt_block(raw, query=""):
    """Текст для системного промпту. Факти — ті, що стосуються запиту, плюс останні (щоб не роздувати промпт)."""
    m = norm(raw)
    if not m["on"] or is_empty(m):
        return ""
    parts = ["👤 Що ти знаєш про цього користувача (він сам це сказав; використовуй лише коли доречно, не переказуй без потреби, не вигадуй більше):"]
    if m["core"]:
        parts.append("Головне: " + m["core"])
    if m["focus"]:
        parts.append("Зараз його цікавить: " + m["focus"])
    if m["rules"]:
        parts.append("Його правила для відповідей:\n" + "\n".join(f"• {r}" for r in m["rules"]))
    facts = pick_facts(m["facts"], query)
    if facts:
        parts.append("Факти:\n" + "\n".join(f"• {f}" for f in facts))
    return "\n".join(parts)


def _words(s):
    return {w[:5] for w in re.findall(r"\w{4,}", (s or "").lower())}


def pick_facts(facts, query, limit=12):
    if len(facts) <= limit:
        return facts
    q = _words(query)
    scored = sorted(range(len(facts)), key=lambda i: (len(q & _words(facts[i])), i), reverse=True)
    top = sorted(scored[:limit // 2])
    rest = [i for i in range(len(facts) - 1, -1, -1) if i not in top][: limit - len(top)]
    return [facts[i] for i in sorted(set(top) | set(rest))]


REMEMBER = re.compile(r"(?is)^\s*(?:будь\s+ласка,?\s*)?(?:запам['ʼ’]?ятай|запамʼятай|запомни|remember)\s*(?:,|:|—|-)?\s*(?:що\s+|что\s+|that\s+)?(.{3,})$")
FORGET = re.compile(r"(?is)^\s*(?:будь\s+ласка,?\s*)?(?:забудь|забудь\s+про|forget)\s*(?:,|:|—|-)?\s*(?:про\s+|що\s+|о\s+|about\s+)?(.{2,})$")
ABOUT_ME = re.compile(r"(?i)(?<![\w])(?:я|мене|мені|мною|мій|моя|моє|мої|мого|моєї|моїх|у мене|в мене|i|i'm|my|me)(?![\w])")
RULE = re.compile(r"(?is)^\s*(?:завжди|ніколи|надалі|відтепер|з\s+цього\s+моменту)\b.{6,}$")


def learn(raw, text):
    """Явні прохання людини: «запам'ятай …», «забудь …». Повертає (нова пам'ять, примітка) або (None, "")."""
    m = norm(raw)
    if not m["on"] or not m["learn"] or not isinstance(text, str) or len(text) > 600:
        return None, ""
    t = text.strip()
    f = FORGET.match(t)
    if f:
        key = _words(f.group(1))
        if not key:
            return None, ""
        before = len(m["facts"]) + len(m["rules"])
        m["facts"] = [x for x in m["facts"] if not (key & _words(x))]
        m["rules"] = [x for x in m["rules"] if not (key & _words(x))]
        if m["focus"] and key & _words(m["focus"]):
            m["focus"] = ""
        gone = before - len(m["facts"]) - len(m["rules"])
        return (m, f"👤 Забув: {gone} запис(и) з «Пам'яті про мене»") if gone else (None, "")
    r = REMEMBER.match(t)
    if r:
        fact = re.sub(r"\s+", " ", r.group(1)).strip(" .")[:FACT_MAX]
        if not (RULE.match(fact) or ABOUT_ME.search(fact)):
            return None, ""  # не про людину (номер, адреса, список) — це нотатка, її збереже модель у «📒 Записник»
        if RULE.match(fact) and len(m["rules"]) < MAX_RULES:
            if fact not in m["rules"]:
                m["rules"].append(fact)
            return m, "👤 Додав у правила «Пам'яті про мене»"
        if fact not in m["facts"]:
            m["facts"].append(fact)
            m["facts"] = m["facts"][-MAX_FACTS:]
        return m, "👤 Запам'ятав у «Пам'яті про мене»"
    return None, ""


def size_line(raw):
    m = norm(raw)
    n = len(prompt_block(dict(m, on=True)))
    return f"≈{n} симв. у промпті" if n else "порожньо"
