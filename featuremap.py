"""🧭 «Просто напишіть, що хочете»: побажання довільними словами → розділ чи дія бота.

Каталог береться з самого бота: розділи й частини (HUBS), довідка «❔ Що це» (explain.E) і підказки кнопок
(button_hints.H). Нова функція з підказкою потрапляє сюди сама.

- Точне й категоричне побажання («відкрий нотатки», «покажи погоду») → бот одразу відкриває потрібне.
- Побажання чи питання «як / де / хочу / можна» → 1–3 варіанти кнопками (і ШІ відповідає як завжди).
- Нейромережа може й сама запропонувати розділ через інструмент bot_open (кнопка під відповіддю).
Небезпечні дії (видалення, скидання, вихід) сюди не потрапляють — лише відкриття екранів.
"""
from __future__ import annotations

import re

STOP = {"та", "і", "й", "в", "у", "на", "з", "із", "до", "що", "як", "за", "про", "для", "по", "від", "це", "не", "а", "але",
        "мені", "мене", "мій", "моя", "мої", "моє", "будь", "ласка", "можна", "треба", "хочу", "хотів", "хотіла", "би", "б",
        "де", "там", "тут", "щоб", "цей", "ця", "ці", "все", "всі", "усі", "які", "який", "яка", "бот", "бота", "боті", "мініапп",
        "застосунку", "застосунок", "открой", "открыть", "где", "мои", "мой", "как", "мне", "нужно", "надо", "сделай", "найди",
        "включи", "выключи", "пожалуйста", "show", "open", "how", "you", "the", "where", "want", "need", "please", "can", "and", "for",
        "enable", "disable", "turn", "find", "відкрии", "видкрий", "зроби", "покажи", "відкрий", "відкрити", "перейди", "запусти", "знайди", "налаштуй",
        "увімкни", "вимкни", "дай", "маю", "його", "її", "їх", "то", "так", "ще", "вже", "чи", "або", "коли", "сюди"}
DANGER = re.compile(r"(del|purge|wipe|reset|leave|logout|restore|bkrs|empty|trash:all|kill|drop|ban|:x$|rm$|clr|stop)", re.I)
EXEC_RE = re.compile(r"^\s*(відкрий|відкрити|відкрии|видкрий|покажи|показати|перейди|перейти|запусти|запустити|увімкни|ввімкни|відкривай|го до|давай|"
                     r"открой|открыть|покажи|перейди|запусти|включи|"  # російською
                     r"open|show|go to|launch|start|enable|turn on|"  # англійською
                     r"vidkryi|vidkryj|vidkrij|pokazhy|pokazhi|zapusty|uvimkny|otkroi|otkroj|pokaji)\b", re.I)
WISH_RE = re.compile(r"(?i)\b(хочу|хотів би|хотіла б|як (мені )?(зробити|налаштувати|додати|знайти|скачати|завантажити|увімкнути|вимкнути|змінити|поставити)|"
                     r"де (знайти|можна|тут|у вас|в боті|мо\w+)|можна (якось|мені)?|мені треба|мені потрібно|потрібно|допоможи|налаштуй|увімкни|вимкни|"
                     r"покажи|відкрий|перейди|запусти|зроби|знайди|"
                     r"как (мне )?(сделать|настроить|добавить|найти|скачать|включить|выключить|изменить)|где (найти|можно|мои|мой)|мне нужно|нужно|надо|"
                     r"открой|включи|выключи|сделай|найди|скачать|"  # російською
                     r"i want|i need|how (do i|to|can i)|where (is|are|can)|open|show|enable|disable|turn (on|off)|download|settings|"  # англ.
                     r"khochu|hochu|yak zrobyty|yak zrobiti|de znajty|vidkryj|vidkryi|pokazhy|skachaty|skachati|nalashtuvannia|nalashtuvannya)\b")
# латинка → кирилиця (для «vidkryj notatky», «nalashtuvannia»), і навпаки англійські слова кирилицею
_LAT = [("shch", "щ"), ("zh", "ж"), ("kh", "х"), ("ts", "ц"), ("ch", "ч"), ("sh", "ш"), ("yu", "ю"), ("ya", "я"), ("ye", "є"), ("yi", "ї"),
        ("ia", "я"), ("iu", "ю"), ("ie", "є"), ("a", "а"), ("b", "б"), ("v", "в"), ("h", "г"), ("g", "г"), ("d", "д"), ("e", "е"),
        ("z", "з"), ("y", "и"), ("i", "і"), ("j", "й"), ("k", "к"), ("l", "л"), ("m", "м"), ("n", "н"), ("o", "о"), ("p", "п"),
        ("r", "р"), ("s", "с"), ("t", "т"), ("u", "у"), ("f", "ф"), ("c", "к"), ("w", "в"), ("x", "кс"), ("q", "к")]
EN = {"notes": "нотатк", "note": "нотатк", "tasks": "завданн", "task": "завданн", "todo": "завданн", "weather": "погод", "news": "новин",
      "video": "відео", "download": "завантаж", "music": "музик", "sticker": "наліпк", "stickers": "наліпк", "settings": "налашт",
      "menu": "меню", "voice": "голос", "model": "модел", "backup": "копі", "trash": "кошик", "archive": "архів", "today": "сьогодн",
      "calendar": "день", "reminder": "завданн", "translate": "переклад", "logo": "лого", "template": "шаблон",
      # російські слова → українські основи
      "заметк": "нотатк", "задач": "завданн", "погод": "погод", "новост": "новин", "скача": "завантаж", "настройк": "налашт",
      "напомина": "завданн", "корзин": "кошик", "голосов": "голос", "календар": "день", "стикер": "наліпк", "видео": "відео",
      "сегодня": "сьогодн", "праздник": "свят", "музык": "музик", "перевод": "переклад",
      # англійські слова кирилицею
      "ноутс": "нотатк", "таск": "завданн", "сеттінг": "налашт", "сеттинг": "налашт", "даунлоуд": "завантаж", "вéзер": "погод",
      "везер": "погод", "ньюс": "новин", "стікер": "наліпк", "бекап": "копі", "тудушк": "завданн"}


def translit(w):
    if not re.search(r"[a-z]", w):
        return w
    out, i = "", 0
    while i < len(w):
        for a, b in _LAT:
            if w.startswith(a, i):
                out += b
                i += len(a)
                break
        else:
            out += w[i]
            i += 1
    return out
# розмовне → слово з довідки
SYN = {"відос": "відео", "відео": "відео", "ютуб": "youtube", "тікток": "tiktok", "інста": "instagram", "інстаграм": "instagram",
       "музик": "музик", "пісн": "музик", "наліпк": "наліпк", "стікер": "наліпк", "нагада": "завданн", "нагадуванн": "завданн",
       "справ": "завданн", "туду": "завданн", "запис": "нотатк", "заміт": "нотатк", "погод": "погод", "дощ": "погод",
       "свят": "день", "календар": "день", "новин": "новин", "зведенн": "зведенн", "мітк": "utm", "лінк": "посиланн",
       "голос": "голос", "озвуч": "голос", "модел": "модел", "нейромереж": "модел", "шi": "модел", "копі": "копі",
       "бекап": "копі", "резервн": "копі", "помилк": "помилк", "баг": "помилк", "кошик": "кошик", "архів": "архів",
       "мов": "мов", "переклад": "переклад", "картк": "картк", "лого": "лого", "шаблон": "шаблон", "кадр": "кадр"}


EXTRA = [  # важливе, чого немає в підказках кнопок
    ("m:pl:news:gps", "🔎 Перевірити в архіві GreenPost", "чи писали ми вже про це на каналі, пошук в архіві дописів, база даних GreenPost, теми що були"),
    ("m:pl:news:gpp", "📥 Промт GreenPost", "скачати промт стилю GreenPost для соцмереж, тон, наративи"),
    ("m:pl:news:dg", "🧾 Зведення", "зробити зведення новин: війна, енергетика, погода, агро, здоров'я"),
    ("m:pl:med", "⬇️ Завантажити", "скачати відео чи музику з YouTube, TikTok, Instagram, Threads, Facebook за посиланням"),
    ("m:backup", "🛟 Рятувальна копія", "резервна копія даних бота, бекап, відновлення"),
]


def stems(text):
    out = set()
    for w in re.findall(r"[\w'’ʼ]{3,}", (text or "").lower()):
        if w in STOP or w.isdigit() or translit(w) in STOP:
            continue
        for k, v in EN.items():
            if w.startswith(k):
                out.add(v[:5])
        if re.search(r"[a-z]", w):
            w = translit(w)
        for k, v in SYN.items():
            if w.startswith(k):
                out.add(v[:5])
        out.add(w[:5])
    return out


def fuzzy_common(mine, theirs):
    """Збіги з урахуванням помилок: основи, що відрізняються однією-двома літерами («нотатки» / «нотадки»)."""
    import difflib
    common = mine & theirs
    for a in mine - common:
        if len(a) >= 4 and any(difflib.SequenceMatcher(None, a, b).ratio() >= 0.8 for b in theirs if abs(len(a) - len(b)) <= 1):
            common = common | {a}
    return common


def _plain(s):
    return re.sub(r"<[^>]+>", "", str(s or "")).strip()


class FeatureMap:
    def __init__(self, B):
        self.B = B
        self._items = None

    def items(self):
        """[{data, label, path, text, st}] — усі екрани, які можна відкрити за побажанням."""
        if self._items is not None:
            return self._items
        B = self.B
        import button_hints
        import explain
        out, seen = [], set()

        def add(data, label, path, text, force=False):
            if not data or data in seen or DANGER.search(data) or re.search(r":\d", data) or re.fullmatch(r"m:\w", data):
                return
            isv = getattr(B, "is_view", None)
            if isv and not force and not data.startswith("m:hub:"):
                try:
                    if not isv(data):
                        return  # лише екрани, які можна відкрити (не дії, що щось змінюють, і не пункти без номера)
                except Exception:  # noqa: BLE001
                    return
            seen.add(data)
            out.append({"data": data, "label": _plain(label)[:40], "path": path, "text": text,
                        "st": stems(label + " " + text + " " + path)})
        for key, (title, intro, parts) in getattr(B, "HUBS", {}).items():
            add(f"m:hub:{key}", title, title, intro)
            for head, data, _n, _m in parts:
                k = data.removeprefix("m:pl:").removeprefix("m:").split(":")[0]
                e = explain.E.get(k) if isinstance(explain.E.get(k), dict) else {}
                hint = button_hints.H.get(data, "")
                add(data, head, f"{_plain(title)} → {_plain(head)}",
                    " ".join([hint, *(str(e.get(f) or "") for f in ("what", "how", "why"))]), force=True)
        for data, label, text in EXTRA:
            add(data, label, label, text, force=True)
        add("m:today", "🌅 Сьогодні", "🌅 Сьогодні", "зведення дня: теми дня, погода, прикмети, завдання на сьогодні, календар днів", force=True)
        for data, hint in button_hints.H.items():
            if data.startswith(("m:", "help:")):
                add(data, hint.split(":")[0][:40], hint[:60], hint)
        self._items = out
        return out

    def match(self, text, limit=3):
        """-> [(оцінка, пункт)] — найближчі розділи. Оцінка: частка слів побажання, знайдених в описі (0..1+)."""
        mine = stems(text)
        if not mine:
            return []
        scored = []
        for it in self.items():
            common = fuzzy_common(mine, it["st"])
            if not common:
                continue
            lab = stems(it["label"])
            score = len(common) / len(mine) + 0.35 * len(mine & lab) / max(1, len(lab))
            scored.append((round(score, 3), it))
        scored.sort(key=lambda x: (-x[0], len(x[1]["data"])))
        return scored[:limit]

    def decide(self, text):
        """-> ("open", пункт) | ("offer", [пункти]) | (None, None)."""
        t = (text or "").strip()
        if not t or len(t) > 300 or t.startswith("/") or "http" in t:
            return None, None
        words = re.findall(r"[\w'’ʼ-]+", t)
        hits = self.match(t)
        if not hits:
            return None, None
        top, best = hits[0]
        second = hits[1][0] if len(hits) > 1 else 0
        if EXEC_RE.match(t) and len(words) <= 7 and top >= 0.6 and top - second >= 0.15 and fuzzy_common(stems(t), stems(best["label"])):
            return "open", best
        if WISH_RE.search(t) and top >= 0.34:
            return "offer", [it for s, it in hits if s >= max(0.3, top * 0.6)]
        return None, None


AI_PROMPT = (
    "Ти — навігатор Telegram-бота OrionAI (і його мініапп). Людина написала побажання довільними словами. "
    "Побажання може бути будь-якою мовою (українською, російською, англійською…), з помилками, суржиком, "
    "англійськими словами кирилицею чи українськими латинкою — зрозумій суть. Обери з КАТАЛОГУ розділи, які виконують побажання. Відповідай ЛИШЕ JSON: "
    '{"action": "open" | "offer" | "none", "items": ["код", ...]}. '
    "open — побажання точне й категоричне і рівно один розділ його виконує (тоді items — один код); "
    "offer — кілька можливих варіантів (до 3 кодів, найкращий перший); "
    "none — це звичайне питання чи розмова, а не про функції бота. Коди — лише з каталогу, нічого не вигадуй."
)


def catalog_text(items, limit=260):
    return "\n".join(f"{it['data']} — {it['path']}: {it['text'][:110]}" for it in items[:limit])


def parse_ai(text, items):
    import json
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None, None
    try:
        d = json.loads(m.group(0))
    except ValueError:
        return None, None
    by = {it["data"]: it for it in items}
    picked = [by[c] for c in (d.get("items") or []) if isinstance(c, str) and c in by][:3]
    act = d.get("action")
    if act == "none":
        return "none", None
    if act == "open" and len(picked) >= 1:
        return "open", picked[0]
    if act in ("offer", "open") and picked:
        return "offer", picked
    return None, None
