"""🧾 Зведення: режим збору (бот лише відповідає «✅ Прийнято») і шаблонні кнопки «Готуй зведення»."""
from __future__ import annotations

import io
import json
import logging
import secrets
import time

from plugins import esc
from .engine import JSON_SPEC, clean, system_prompt

log = logging.getLogger("orion.plugins.newsroom.digest")

SCHEMA = """
CREATE TABLE IF NOT EXISTS collect (
    id INTEGER PRIMARY KEY AUTOINCREMENT, chat INTEGER NOT NULL, at REAL NOT NULL, kind TEXT NOT NULL DEFAULT 'text',
    text TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '', used INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS collect_chat ON collect(chat, used);
"""
DEFAULT_TEMPLATES = [
    {"id": "t1", "label": "🧾 Зведення 2200", "length": 2200, "dest": "review", "clear": True,
     "ideas": "Повне зведення новин за областями, Київ першим; загиблих і поранених не рахувати двічі; непідтверджене позначати."},
    {"id": "t2", "label": "🧾 Зведення 2000", "length": 2000, "dest": "review", "clear": True,
     "ideas": "Зведення новин за областями, Київ першим; загиблих і поранених не рахувати двічі; непідтверджене позначати."},
    {"id": "t3", "label": "🧾 Зведення 1000", "length": 1000, "dest": "review", "clear": True,
     "ideas": "Коротке зведення: лише головне, кожна подія — одне речення, найважливіше першим."},
]


DEFAULT_SCENARIOS = [
    {"id": "s1", "label": "📍 За областями", "prompt": "Структура за областями: кожна область — окремий абзац, що починається її назвою й двокрапкою; Київ і Київська область першими."},
    {"id": "s2", "label": "🔥 Головне зверху", "prompt": "Перший абзац — найважливіша подія з наслідками; далі за спаданням важливості; дрібне — одним реченням наприкінці."},
    {"id": "s3", "label": "⏱ Хронологія", "prompt": "Хронологічний порядок подій із часом там, де він відомий; без повторів; наприкінці — короткий підсумок."},
    {"id": "s4", "label": "📊 Цифри й факти", "prompt": "Наголос на цифрах, датах, сумах, кількостях; кожна цифра з джерелом; суперечливі цифри — поруч із поясненням."},
    {"id": "s5", "label": "🗣 Для соцмереж", "prompt": "Живо й коротко для соцмереж: чіпкий перший рядок, короткі абзаци, без канцеляриту, 2–3 хештеги в кінці."},
    {"id": "s6", "label": "🧾 Сухий звіт", "prompt": "Нейтральний інформаційний звіт: лише факти, без оцінок і прикметників, пунктами там, де можна."},
    # формати редакції GreenPost (29.11) — точна будова й зразок у plugins/newsroom/formats/
    {"id": "gp_war", "label": "😡 Обстріли (формат GreenPost)", "example": "war.txt war2.txt war3.txt war4.txt war5.txt war6.txt", "prompt": (
        "Формат зведення GreenPost про обстріли. Перший рядок: «😡 » (або «🔴» для трагедії дня, «⚡️» коли головне — блекаут) + підсумок — скільки загиблих і поранених разом (не рахувати двічі) "
        "і де найбільше жертв, напр. «😡 Внаслідок обстрілів 9 загиблих та 25 поранених. Найбільше жертв — у Ніжині», або найрезонансніша подія дня. "
        "Порожній рядок. Можна вступний абзац із датою й загальними цифрами (і приводом дня, якщо є). "
        "Далі кожна область окремим блоком: рядок «📍Область» (Чернігівщина, Київщина, Дніпропетровщина… або місто: Запоріжжя), "
        "під ним кожна подія — рядок «▪️» (населений пункт чи громада, що сталося, жертви з віком, руйнування); якщо подія в області одна — "
        "можна рядком без «▪️» або одразу в рядку області: «📍Харківщина. Текст…». ПОЗНАЧКИ (суворо): країна — прапором, коли в дописі йдеться не про одну країну (🇵🇱 Польща., 🇧🇬 Болгарія. — навіть якщо в зразку стоїть «📍 Болгарія»), регіон чи область — «📍», місто, село, громада — «▪️». Залізниця й затримки поїздів — рядками «🚆 …» / «• №…»; наслідки для енергетики — блоком «⚡️ Енергетика» (де найважче, аварійні відключення, у скількох областях знеструмлення). Енергетику й затримки поїздів включати сюди ЛИШЕ якщо все зведення разом із ними вкладається у 2200 знаків; не вкладається — їх тут НЕ робити: для них окреме зведення «⚡️ Енергетика» (окреме краще). Поранені, госпіталізовані й лікування через обстріли — частина цього зведення (не здоров'я). Між областями — порожній рядок. Області з жертвами — вище. Окупантів можна називати «орки», «рашисти», «росіяни», як у зразку. "
        "День жалоби — окремим абзацом «🕯 …». Кінець: джерела — «📹: …», «📸: …» або «📸📹: …», кілька — через « | », біля кожного його значок "
        "(🆘 ДСНС, 📩 Telegram-канали й ОВА, 🚓 поліція, 👀 Суспільне), або «📸📹: з соцмереж»; рядок хештегів «#війна #воєннізлочиниросіян» (+ #енергетика, якщо є), "
        "рядок «GreenPost 🌎 Приєднатися» і рядок «| Instagram | Facebook | Twitter | Threads | TikTok | Tumblr | Youtube».")},
    {"id": "gp_weather", "label": "🌡️ Погода (формат GreenPost)", "example": "weather.txt weather2.txt", "prompt": (
        "Формат допису GreenPost про погоду. Перший рядок: 2–3 тематичні емодзі (🥶🌡️❄️☀️🌧️🌬️ + тварина чи рослина, якщо є) і заголовок, "
        "що поєднує прогноз із природою, напр. «🥶🌡️🐦‍⬛ В Україну йдуть морози – першими до них готуються пташині зграї». Порожній рядок. "
        "Блок прогнозу: короткі абзаци, кожен із тематичного емодзі (🍂 ❄️ 🌧️ ☀️ 🌬️), з конкретними цифрами: «Уночі -5°...-11°С, вдень -1°...-5°С», "
        "дати; або вступне речення і прогноз за регіонами рядками «🍂 На заході: +4…+12°C, дощі та зливи.» (захід, північ, схід, центр, південь). "
        "Попередження — абзацом «⚠️…» (рівень небезпечності, де, пориви вітру м/с), туман — «🌫️…». "
        "Можна блок про природу, тварин чи рослини, пов'язаний із погодою (з емодзі на початку), 2–3 абзаци з фактами, просто й цікаво. "
        "Кінець: джерело — «📹: <автор відео> 🧵» (Threads) або «🌠: Укргідрометцентр», рядок хештегів «#екологія #погода #…» за темою (#негода, #шторм, #заморозки), "
        "рядок «GreenPost 🌎 Приєднатися» і рядок «| Instagram | Facebook | Twitter | Threads | TikTok | Tumblr | Youtube». "
        "Цифри прогнозу — лише з матеріалів чи надійних метеоджерел, нічого не вигадувати.")},
    {"id": "gp_disaster", "label": "🌪️ Стихійне лихо (формат GreenPost)", "example": "disaster.txt", "prompt": (
        "Формат допису GreenPost про стихійне лихо чи незвичне природне явище. Перший рядок: емодзі явища + прапор країни (якщо не Україна), "
        "одразу суть і де саме (країна, регіон, міста), можна яскраве порівняння. Порожній рядок. Пояснення: «З наукового погляду…» — "
        "рядки з тематичних емодзі (🌪️ циклон, 🌊 повінь, 🔥 пожежа, 🌋 вулкан, 💎/✨ фізика явища) і назви чинника з двокрапкою, "
        "далі просто й точно, що відбувається. Наслідки й жертви — лише з матеріалів. Кінець: джерело «📹: <автор> 👥» (кілька — через «|»), "
        "рядок хештегів «#екологія #негода #стихія» за темою, рядок «GreenPost 🌎 Приєднатися» і рядок "
        "«| Instagram | Facebook | Twitter | Threads | TikTok | Tumblr | Youtube». Наукові пояснення — лише перевірені, нічого не вигадувати.")},
    {"id": "gp_day", "label": "📅 Тема дня (формат GreenPost)", "example": "day.txt day2.txt", "prompt": (
        "Формат допису GreenPost до теми дня (свята, пам'ятного чи тематичного дня). Перший рядок: 1–2 тематичні емодзі й чіпкий заголовок — "
        "живий факт чи несподіваний поворот теми, а не просто назва дня (напр. «🌿🫐 Лопух — у рагу, кульбаба — у «капери», кропива — у песто!», "
        "«📝 Цьогоріч українці писали Диктант національної єдності навіть в поїздах»). Порожній рядок. Перший абзац: дата й назва дня та чому це цікаво. "
        "Далі 2–3 абзаци: корисні деталі, історія свята (коли й чому започаткували, перенесення дат — лише перевірені), зв'язок з екологією "
        "та тематикою GreenPost; переліки — рядками з емодзі (✍️ …). Можна завершити запитанням до читачів «🗯️ Розкажіть в коментарях…». "
        "Кінець: джерело «📹: <джерело> <значок>», якщо є, рядок хештегів за темою (#екологія + тематичні), рядок «GreenPost 🌎 Приєднатися» і рядок "
        "«| Instagram | Facebook | Twitter | Threads | TikTok | Tumblr | Youtube». Лише перевірені факти й дати — нічого не вигадувати.")},
    {"id": "gp_agro", "label": "🌱 Агросектор: добірка порад (формат GreenPost)", "example": "agro.txt agro2.txt", "links": True, "prompt": (
        "Формат добірки GreenPost для агросектору, саду й городу (часто до тематичного дня чи сезону). Перший рядок: емодзі й привід, напр. «🎋 Сьогодні Всесвітній "
        "день садівництва», або вступний абзац про сезон («Травень найбільше завантажений роботою в полі…»). Посівний календар і сприятливі дні — "
        "рядками зі знаками зодіаку (♉️ ♋️…). Далі рубрики окремими рядками без емодзі (Город, Плодові дерева, Кущі, Прикрасьте сад, Ваша безпека, Зелень удома — лише ті, "
        "для яких є матеріали); у кожній — рядки з тематичного емодзі (🌱 🍅 🥒 🍎 🍐 🫐 🌷 🦟 🕷 🪴…) і короткого корисного речення-приманки, що "
        "закінчується посиланням «ТУТ👈🏻» на матеріал GreenPost; короткі переліки — «🍅помідори ТУТ👈🏻,» по рядку. Посилання «ТУТ👈🏻» — ЛИШЕ на реальні "
        "матеріали з наданих (url у sources), кожне — гіперпосиланням на слово «ТУТ»; немає посилання — пункту не робити. Кінець: рядок хештегів "
        "(#сільське_господарство, #агросектор, #сад…), рядок «GreenPost 🌎 Приєднатися» і рядок соцмереж. " + "Підпис соцмереж — завжди повний актуальний: «| Instagram | Facebook | Twitter | Threads | TikTok | Tumblr | Youtube» (у старих зразках він коротший). ")},
    {"id": "gp_health", "label": "🩺 Здоров'я: добірка порад (формат GreenPost)", "example": "health.txt", "links": True, "prompt": (
        "Формат добірки GreenPost про здоров'я. Перший рядок: емодзі й тема, що об'єднує поради, напр. «🌙 Як оптимізувати свій час та харчування "
        "для того, щоб добре спати». Далі кожна порада — окремий абзац: тематичне емодзі (👀 👣 🍶 🤕 🍔 🔊 🌞 🥱…), коротка приманка й заклик "
        "«…читайте ТУТ👈🏻» / «дізнайтесь ТУТ👈🏻» — посилання на статтю GreenPost. Останній пункт — коли варто звернутися до лікаря. "
        "Посилання «ТУТ👈🏻» — ЛИШЕ на реальні статті з наданих матеріалів, кожне — гіперпосиланням на слово «ТУТ»; немає посилання — пункту не робити. "
        "Без медичних порад, яких немає в матеріалах. Кінець: рядок «#здоров'я …», рядок «GreenPost 🌎 Приєднатися» і рядок соцмереж. " + "Підпис соцмереж — завжди повний актуальний: «| Instagram | Facebook | Twitter | Threads | TikTok | Tumblr | Youtube» (у старих зразках він коротший). ")},
    {"id": "gp_env", "label": "🌿 Охорона довкілля (формат GreenPost)", "example": "env.txt", "prompt": (
        "Формат допису GreenPost про охорону довкілля (заборони, браконьєрство, забруднення, штрафи, рішення влади). Перший рядок: тематичне емодзі "
        "(🦞 🐟 🌲 🏭 ♻️…) і суть, напр. «🦞На Одещині на сім місяців заборонять ловити раків». Порожній рядок. Перший абзац: з якої й до якої дати, "
        "де, що саме. Далі пункти окремими абзацами з емодзі: «⛔» — чому (причина, біологія), «♒️»/«📍» — де саме (річки, озера, території), "
        "«💰» — відповідальність і штрафи (точні суми), «🗓» — пов'язані строки й інші обмеження; у кінці — хто повідомив («Про це повідомили у …»). "
        "Кінець: рядок хештегів «#екологія #довкілля …» за темою, рядок «GreenPost 🌎 Приєднатися» і рядок соцмереж. " + "Підпис соцмереж — завжди повний актуальний: «| Instagram | Facebook | Twitter | Threads | TikTok | Tumblr | Youtube» (у старих зразках він коротший). ")},
    {"id": "gp_park", "label": "🏞 Нацпарки й заповідники (формат GreenPost)", "example": "park.txt", "prompt": (
        "Формат допису GreenPost про національний парк, заповідник чи природне місце. Перший рядок: 1–2 емодзі (🌲🦋💐🏔️🦌…) і назва місця з "
        "головною рисою, напр. «💐🦋 Національний природний парк «Черемоський» є одним з найнедоторканіших куточків природи». Порожній рядок. "
        "2–3 теплі абзаци: що там зараз (сезон), стежки, краєвиди, клімат, унікальні рослини й тварини (лише перевірені), запрошення відвідати й "
        "відпочити від стресу війни; правила відвідування — якщо є в матеріалах. Кінець: «📸: <джерело>» (напр. Міндовкілля), рядок хештегів «#екологія …», "
        "рядок «GreenPost 🌎 Приєднатися» і рядок соцмереж. " + "Підпис соцмереж — завжди повний актуальний: «| Instagram | Facebook | Twitter | Threads | TikTok | Tumblr | Youtube» (у старих зразках він коротший). ")},
    {"id": "gp_energy", "label": "⚡️ Енергетика (формат GreenPost)", "example": "energy.txt energy2.txt", "prompt": (
        "Формат зведення GreenPost про енергетику й наслідки атак. Перший рядок: тематичні емодзі (⚡️🔌, ☢️ — АЕС, 💧 — вода, ♨️ — тепло) + головне, напр. «⚡️🔌 Через масовану ракетно-дронову атаку "
        "українські АЕС вимушено знизили потужність генерації». Порожній рядок. Вступний абзац: дата й що сталося загалом (удари, аварії, негода). "
        "Порада людям — окремим рядком «⚠️ …» (напр. не вмикати прилади без стабілізатора). Вода, тепло й транспорт — теж сюди. Далі області: «📍Область.» і текст одним абзацом, або «📍Область.» і під нею рядки «▪️» з тематичними значками: 🔌 світло, ♨️ газ, "
        "(ПОЗНАЧКИ суворо: країна — прапором, коли країн більше однієї; регіон — «📍»; місто, село, громада — «▪️») "
        "🚎 тролейбуси й трамваї, 🚆 залізниця; розклад і затримки — рядками «• №… маршрут: час». Окремі загальні рядки: «⚠️ Екстрені відключення …», "
        "«🚆 «Укрзалізниця» …». Ураження струмом і електротравми — теж сюди (це енергетика, не здоров'я). Між блоками — порожній рядок. Кінець: «📸: фото з соцмереж» (або джерело), рядок хештегів "
        "«#енергетика #війна #знеструмлення», рядок «GreenPost 🌎 Приєднатися» і рядок «| Instagram | Facebook | Twitter | Threads | TikTok | Tumblr | Youtube».")},
]


SITE_RE = r"greenpost\.ua"


def site_articles(items):
    """Скільки серед матеріалів статей сайту GreenPost — на них ведуть кнопки «ТУТ👈🏻»."""
    import re as _re
    return sum(1 for it in items if _re.search(SITE_RE, (it.get("url") or "") + " " + (it.get("text") or "")[:400], _re.I))


NO_LINKS = ("УВАГА: статей сайту GreenPost серед матеріалів менше двох, тож формат-добірку з кнопками «ТУТ👈🏻» НЕ використовуй — "
            "напиши звичайний допис на цю тему (заголовок з емодзі, 2–3 абзаци, хештеги, «GreenPost 🌎 Приєднатися» і рядок соцмереж), без «ТУТ».")


def format_style(sid):
    """Повний опис формату редакції + зразки — для будь-якого допису цього типу (напр. тема дня)."""
    sc = next((x for x in DEFAULT_SCENARIOS if x["id"] == sid), None)
    if not sc:
        return ""
    ex = scenario_example(sc)
    return (f"ФОРМАТ РЕДАКЦІЇ GreenPost (суворо): {sc['prompt']}\n"
            + (f"ЗРАЗОК (повтори будову, значки й підпис; факти — лише з матеріалів):\n<<<\n{ex}\n>>>" if ex else ""))


def scenario_example(sc):
    """Зразок редакції для формату (файл у plugins/newsroom/formats/) — щоб ШІ повторив будову, значки й підпис."""
    from pathlib import Path
    name = (sc or {}).get("example") if isinstance(sc, dict) else ""
    if not name:
        return ""
    out = []
    for nm in name.split():
        try:
            out.append((Path(__file__).resolve().parent / "formats" / nm).read_text("utf-8")[:3500])
        except OSError:
            pass
    return "\n>>>\n<<< інший зразок того ж формату:\n".join(out)[:9000]


def digest_prompt(items, tpl, scenario=""):
    lines = []
    for n, it in enumerate(items, 1):
        head = f"[{n}]" + (f" {it['source']}" if it["source"] else "") + (f" {it['url']}" if it["url"] else "")
        lines.append(head + "\n" + (it["text"] or "")[:3000])
    ln = int(tpl.get("length") or 0)
    return ("Склади ОДНУ статтю-зведення з усіх матеріалів нижче. Кожен факт — лише з матеріалів, з атрибуцією; повтори об'єднуй, "
            "суперечності називай; у sources — джерела й посилання матеріалів; у unconfirmed — непідтверджене; у notes — чого бракує.\n"
            f"Ідеї й вказівки редактора: {tpl.get('ideas') or '—'}\n"
            + (f"Сценарій (пріоритетний): {scenario if isinstance(scenario, str) else scenario.get('prompt', '')}\n" if scenario else "")
            + (f"ЗРАЗОК ФОРМАТУ РЕДАКЦІЇ (повтори будову, значки, порядок і підпис; факти — лише з матеріалів, НЕ з зразка):\n"
               f"<<<\n{scenario_example(scenario)}\n>>>\n" if scenario_example(scenario) else "")
            + (f"Довжина body — РІВНО {ln} символів разом із пробілами й переносами.\n" if ln else "")
            + "\nМАТЕРІАЛИ:\n" + "\n\n".join(lines)[:22000] + "\n\n" + JSON_SPEC)


class DigestMode:
    def _dinit(self):
        if getattr(self, "_digest_ready", False):
            return
        with self.store.db() as con:
            con.executescript(SCHEMA)
        self._digest_ready = True

    # ----- стан
    def collecting(self, chat):
        return chat in (self.store.get("collecting") or [])

    def set_collecting(self, chat, on):
        lst = [c for c in (self.store.get("collecting") or []) if c != chat] + ([chat] if on else [])
        self.store.set("collecting", lst)

    def collected(self, chat):
        self._dinit()
        with self.store.db() as con:
            con.row_factory = __import__("sqlite3").Row
            return [dict(r) for r in con.execute("SELECT * FROM collect WHERE chat=? AND used=0 ORDER BY id", (chat,))]

    def add_collected(self, chat, kind, text, source="", url=""):
        self._dinit()
        with self.store.db() as con:
            con.execute("INSERT INTO collect(chat,at,kind,text,source,url) VALUES(?,?,?,?,?,?)", (chat, time.time(), kind, text[:20000], source[:200], url[:500]))
            return con.execute("SELECT COUNT(*) FROM collect WHERE chat=? AND used=0", (chat,)).fetchone()[0]

    def clear_collected(self, chat, used_only=False):
        self._dinit()
        with self.store.db() as con:
            con.execute("DELETE FROM collect WHERE chat=?" + (" AND used=1" if used_only else ""), (chat,))

    def scenarios(self):
        s = self.store.get("digest_scenarios")
        if not (isinstance(s, list) and s):
            return [dict(x) for x in DEFAULT_SCENARIOS]
        have = {x.get("id") for x in s}  # нові формати редакції з'являються й у вже змінених списках
        return s + [dict(x) for x in DEFAULT_SCENARIOS if x["id"].startswith("gp_") and x["id"] not in have]

    def scenario_pick_screen(self, tid):
        t = next((x for x in self.templates() if x["id"] == tid), None)
        n = len(self.collected((self.host.admins() or [0])[0]))
        rows = [[(sc["label"][:30], self.cb("csg", tid, sc["id"]))] for sc in self.scenarios()]
        rows = [sum(rows[i:i + 2], []) for i in range(0, len(rows), 2)]
        rows.insert(0, [("🤖 Нехай бот обере сам", self.cb("csa", tid))])
        rows.append([("✍️ Свій промт", self.cb("csp", tid)), ("▶️ Без сценарію", self.cb("csg", tid, "-"))])
        rows.append([("🎭 Редагувати сценарії", self.cb("csl")), ("« Зведення", self.cb("dg"))])
        return (f"🎭 <b>{esc(t['label'] if t else 'Зведення')}</b> · матеріалів {n}\n\nОберіть сценарій — він підкаже ШІ, як скласти статтю "
                "(доповнює ідеї шаблону). «🤖 Нехай бот обере сам» — бот подивиться на матеріали: війна, енергетика чи погода; "
                "якщо про енергетику багато — зробить ДВА зведення (війна окремо, енергетика окремо), бо окреме краще:\n\n" + "\n".join(f"{sc['label']} — <i>{esc(sc['prompt'][:90])}</i>" for sc in self.scenarios())), rows

    def scenarios_screen(self):
        lines = ["🎭 <b>Сценарії зведень</b>", "", "Готові промти, які бот пропонує обрати перед кожним «Готуй: …»."]
        rows = []
        for sc in self.scenarios():
            lines.append(f"\n<b>{esc(sc['label'])}</b>\n<i>{esc(sc['prompt'][:220])}</i>")
            rows.append([(f"✏️ {sc['label'][:24]}", self.cb("cse", sc["id"])), ("🗑", self.cb("csd", sc["id"]))])
        rows.append([("➕ Новий сценарій", self.cb("csn")), ("« Шаблони зведень", self.cb("ctp"))])
        return "\n".join(lines)[:4000], rows

    def templates(self):
        t = self.store.get("digest_templates")
        return t if isinstance(t, list) and t else [dict(x) for x in DEFAULT_TEMPLATES]

    # ----- прийом у режимі збору
    async def collect_message(self, msg):
        chat = msg.chat_id
        origin, name, url = self._origin(msg)
        text = msg.text or msg.caption or ""
        links = self._links(msg)
        if links:
            text += "\nПосилання: " + " ".join(links)
        kind = "photo" if msg.photo else ("forward" if origin == "forward" else "text")
        if msg.photo and not text:
            text = "[фото без підпису]"
        n = self.add_collected(chat, kind, text, name, url)
        await msg.reply_text(f"✅ Прийнято · {n}")

    async def collect_document(self, msg):
        doc = msg.document
        chat = msg.chat_id
        name = doc.file_name or "файл"
        text = ""
        if (doc.file_size or 0) <= 2 * 1024 * 1024 and name.lower().endswith((".txt", ".md", ".csv")):
            raw = bytes(await (await doc.get_file()).download_as_bytearray())
            for enc in ("utf-8-sig", "cp1251"):
                try:
                    text = raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
        n = self.add_collected(chat, "file", (msg.caption or "") + ("\n" if msg.caption else "") + (text or f"[файл {name} — текст не витягнуто]"), name)
        await msg.reply_text(f"✅ Прийнято · {n}")

    # ----- екрани
    def digest_screen(self, chat=None):
        chat = chat or (self.host.admins() or [0])[0]
        items = self.collected(chat)
        on = self.collecting(chat)
        text = ("🧾 <b>Зведення</b>\n\n"
                + ("🟢 <b>Збір увімкнено</b> — усе, що надсилаєте, складається сюди без обробки; бот відповідає лише «✅ Прийнято».\n"
                   if on else "Увімкніть збір і закидайте новини й тексти — потім одна шаблонна кнопка напише статтю.\n")
                + f"\nЗібрано: <b>{len(items)}</b>"
                + (f" · останнє {time.strftime('%H:%M', time.localtime(items[-1]['at']))}" if items else ""))
        rows = [[(("⏹ Зупинити збір" if on else "▶️ Почати збір"), self.cb("cgo")), ("📋 Що зібрано", self.cb("cls"))]]
        if items:  # три варіанти зведення: 1) щільний список посилань, 2) усе одним текстом без повторів, 3) готовий допис (шаблони)
            rows.append([("🔗 1. Список посилань", self.cb("cvl")), ("📄 2. Усе одним текстом", self.cb("cvt"))])
        tb = [(f"3. Готуй: {t['label']}"[:40], self.cb("cmk", t["id"])) for t in self.templates()]
        rows += [tb[i:i + 2] for i in range(0, len(tb), 2)]
        rows.append([("➕ Новини новинарні за добу на тему…", self.cb("cday")), ("🗑 Очистити зібране", self.cb("cclr"))])
        rows.append([("⚙️ Шаблони зведень", self.cb("ctp")), ("« Знайти й написати", self.cb("D"))])
        return text, rows

    def collected_screen(self, chat):
        items = self.collected(chat)
        icon = {"text": "💬", "forward": "↪️", "photo": "🖼", "file": "📎"}
        lines = [f"📋 <b>Зібрано: {len(items)}</b>", ""]
        for n, it in enumerate(items[-25:], max(1, len(items) - 24)):
            lines.append(f"{n}. {icon.get(it['kind'], '•')} " + (f"<i>{esc(it['source'][:30])}</i> — " if it["source"] else "") + esc(it["text"][:90].replace("\n", " ")))
        if not items:
            lines.append("Порожньо.")
        rows = [[("🗑 Прибрати останнє", self.cb("cpop")), ("« Зведення", self.cb("dg"))]]
        return "\n".join(lines)[:4000], rows

    def templates_screen_d(self):
        lines = ["⚙️ <b>Шаблони зведень</b>", "", "Кожен шаблон — кнопка «Готуй: …» з вашими ідеями, обсягом і адресатом."]
        rows = []
        for t in self.templates():
            dest = self.dest_name(t)
            lines.append(f"\n<b>{esc(t['label'])}</b> · {t.get('length') or 'вільна'} симв. · → {esc(dest)}"
                         + (" · очищати після" if t.get("clear") else "") + f"\n<i>{esc(t.get('ideas', '')[:200])}</i>")
            rows.append([(f"✏️ {t['label'][:26]}", self.cb("cte", t["id"])), ("🗑", self.cb("ctd", t["id"]))])
        rows.append([("➕ Новий шаблон", self.cb("ctn")), ("🎭 Сценарії", self.cb("csl"))])
        rows.append([("« Зведення", self.cb("dg"))])
        return "\n".join(lines)[:4000], rows

    def dest_name(self, t):
        d = t.get("dest") or "review"
        if d == "review":
            return "мені на перегляд"
        if d == "channel":
            return "одразу в канал " + (self.store.get("publish_title") or "(не підключено)")
        if d.startswith("bot:"):
            M = self.hub()
            b = M.bot_get(int(d[4:])) if M else None
            return f"дочірньому боту «{b['name']}»" if b else "бот видалений"
        return d

    def template_edit_screen(self, tid):
        t = next((x for x in self.templates() if x["id"] == tid), None)
        if not t:
            return "Шаблон не знайдено.", [[("« Шаблони", self.cb("ctp"))]]
        rows = [[("✏️ Назва", self.cb("ctl", tid)), ("💡 Ідеї й вказівки", self.cb("cti", tid))],
                [(f"📏 Обсяг: {t.get('length') or 'вільна'}", self.cb("ctz", tid)), (("🧹 Очищати: так" if t.get("clear") else "🧹 Очищати: ні"), self.cb("ctc", tid))],
                [(("● " if t.get("dest", "review") == "review" else "") + "👀 Мені на перегляд", self.cb("ctx", tid, "review"))],
                [(("● " if t.get("dest") == "channel" else "") + "📤 Одразу в канал", self.cb("ctx", tid, "channel"))]]
        for b in self.child_bots()[:8]:
            rows.append([(("● " if t.get("dest") == f"bot:{b['id']}" else "") + f"🤖 {b['name'][:26]}", self.cb("ctx", tid, f"bot:{b['id']}"))])
        rows.append([("« Шаблони", self.cb("ctp"))])
        return (f"✏️ <b>{esc(t['label'])}</b>\nАдресат: {esc(self.dest_name(t))}\n\n💡 {esc(t.get('ideas', ''))}"), rows

    def _save_tpl(self, tid, **kw):
        ts = self.templates()
        for t in ts:
            if t["id"] == tid:
                t.update(kw)
        self.store.set("digest_templates", ts)

    # ----- написання
    def links_ask_screen(self, mode, tid, sid):
        """Перед добіркою з «ТУТ👈🏻» (агросектор, здоров'я): чи є кілька статей сайту на цю тему."""
        d = f"{tid}|{sid}"
        n = site_articles(self.collected((self.host.admins() or [0])[0]))
        txt = ("🔗 <b>Чи є кілька статей сайту на цю тему?</b>\n\nКнопки «ТУТ👈🏻» у добірці ведуть на статті GreenPost — такий формат має сенс, "
               "лише коли статей кілька. Якщо їх немає чи одна — бот напише звичайний допис на тему.\n"
               + (f"\nСеред зібраного вже є посилань на greenpost.ua: <b>{n}</b>." if n else ""))
        rows = [[("🔗 Так — надішлю посилання", self.cb("cll", mode, d))],
                [("✅ Так, вони вже серед зібраного", self.cb("cly", mode, d))],
                [("➖ Ні — звичайний допис", self.cb("cln", mode, d))], [("« Зведення", self.cb("dg"))]]
        return txt, rows

    def _links_go(self, chat, mode, tid, sid, has):
        if mode == "auto":
            self.__dict__.setdefault("_links_ok", {})[chat] = True
            self.__dict__.setdefault("_links_has", {})[chat] = has
            plan = self.auto_plan(self.collected(chat))
            for psid, ids in plan:
                sc = next((s_ for s_ in self.scenarios() if s_["id"] == psid), None)
                if sc and sc.get("links") and not has:
                    sc = {**sc, "force_plain": True}
                self._bg(self.make_from_collected(chat, tid, sc or "", only_ids=ids))
            self.__dict__["_links_ok"].pop(chat, None)
            names = " + ".join(next((s_["label"] for s_ in self.scenarios() if s_["id"] == p_), "без сценарію") for p_, _i in plan)
            return "🧾 Готую…", (f"🤖 <b>Бот обрав:</b> {esc(names)}\nСтатті й матеріали прийдуть окремо.", [[("🧾 Зведення", self.cb("dg"))]])
        sc = next((s_ for s_ in self.scenarios() if s_["id"] == sid), None)
        if sc and not has:
            sc = {**sc, "force_plain": True}
        self._bg(self.make_from_collected(chat, tid, sc or ""))
        return "🧾 Готую…", ("🧾 <b>Готую зведення</b>" + (f" · {esc(sc['label'])}" if sc else "")
                            + (" — звичайним дописом, без «ТУТ»" if sc and sc.get("force_plain") else "") + ".", [[("🧾 Зведення", self.cb("dg"))]])

    async def links_text(self, chat, data, text):
        """Посилання на статті сайту для добірки: кожне — у зібране, далі готуємо добірку з «ТУТ👈🏻»."""
        import re as _re
        mode, tid, sid = (str(data).split("|") + ["", "", ""])[:3]
        urls = _re.findall(r"https?://\S+", text or "")
        for ln in (text or "").splitlines():
            m = _re.search(r"https?://\S+", ln)
            if m:
                title = ln.replace(m.group(0), "").strip(" -—:·|")
                self.add_collected(chat, "link", title or "Стаття GreenPost", "сайт GreenPost", m.group(0))
        if not urls:
            return "Посилань не знайшов", self.links_ask_screen(mode, tid, sid)
        return self._links_go(chat, mode, tid, sid, has=True)

    @staticmethod
    def auto_plan(items):
        """🤖 Який формат обрати: [(id сценарію, [id матеріалів] | None)]. Енергетики багато — окремим зведенням (так краще)."""
        import re as _re
        war_re = _re.compile(r"обстріл|удар|атак|ракет|дрон|шахед|бпла|каб|окупант|рашист|орк|загибл|поранен|вибух|московит", _re.I)
        en_re = _re.compile(r"енерг|світл|знеструм|відключен|підстанці|лЕП|укренерго|ДТЕК|газопостач|тролейбус|трамва|укрзалізниц|струм", _re.I)
        wx_re = _re.compile(r"погод|температур|мороз|опади|снігопад|синоптик|°", _re.I)
        ev_re = _re.compile(r"заборон\w* (вилов|полюван|рубк)|вилов|браконьєр|забрудн|вирубк|сміттєзвалищ|штраф\w* за|екоінспекц|довкілл|збитк\w* довкіл", _re.I)
        ag_re = _re.compile(r"город|сад[уі]?\b|врожа|посів|сіяти|добрив|агро|фермер|дерев[ао] плодов|кущ", _re.I)
        pk_re = _re.compile(r"нацпарк|національн\w* (природн\w* )?парк|заповідн|заказник|біосферн", _re.I)
        ds_re = _re.compile(r"стихі|циклон|ураган|тайфун|торнадо|землетрус|повін|паводок|цунамі|виверж|вулкан|лісов\w* пожеж|смерч|зсув", _re.I)
        war, en, wx, ds, ag, pk, ev = [], [], [], [], [], [], []
        unknown = []
        for it in items:
            t = it.get("text") or ""
            w, e, x, z = len(war_re.findall(t)), len(en_re.findall(t)), len(wx_re.findall(t)), len(ds_re.findall(t))
            a_, p_, v_ = len(ag_re.findall(t)), len(pk_re.findall(t)), len(ev_re.findall(t))
            if v_ and v_ >= max(w, e):
                ev.append(it)
                continue
            if p_ and p_ >= max(w, e):
                pk.append(it)
                continue
            if a_ >= 2 and a_ > max(w, e):
                ag.append(it)
                continue
            if z and z >= max(w, e):
                ds.append(it)
            elif x > max(w, e):
                wx.append(it)
            elif e > w:
                en.append(it)
            elif w:
                war.append(it)
            elif e or x:
                (en if e else wx).append(it)
            else:
                unknown.append(it)  # без ключових слів (напр. посилання на статті) — до найбільшої групи
        if unknown:
            hl = [hp for hp in (ag, war, en, wx, ds, pk, ev) if hp]
            (max(hl, key=len) if hl else war).extend(unknown)
        en_chars = sum(len(it.get("text") or "") for it in en)
        plan = []
        war_chars = sum(len(it.get("text") or "") for it in war)
        # енергетики багато або разом не влізе у 2200 знаків — окреме зведення (так краще)
        if war and en and (len(en) >= 3 or en_chars >= 700 or war_chars + en_chars > 4400):
            plan += [("gp_war", [it["id"] for it in war]), ("gp_energy", [it["id"] for it in en])]
        elif war:
            plan.append(("gp_war", [it["id"] for it in war + en]))
        elif en:
            plan.append(("gp_energy", [it["id"] for it in en]))
        if wx:
            plan.append(("gp_weather", [it["id"] for it in wx]))
        if ds:
            plan.append(("gp_disaster", [it["id"] for it in ds]))
        if ag:
            plan.append(("gp_agro", [it["id"] for it in ag]))  # з кнопками «ТУТ» — лише якщо статей сайту кілька (див. make_from_collected)
        if pk:
            plan.append(("gp_park", [it["id"] for it in pk]))
        if ev:
            plan.append(("gp_env", [it["id"] for it in ev]))
        return plan or [("gp_war", None)]

    async def make_from_collected(self, chat, tid, scenario="", only_ids=None):
        t = next((x for x in self.templates() if x["id"] == tid), None)
        items = self.collected(chat)
        if only_ids is not None:
            items = [it for it in items if it["id"] in set(only_ids)]
        if isinstance(scenario, dict) and scenario.get("links") and (scenario.get("force_plain") or site_articles(items) < 2):
            # кнопки «ТУТ👈🏻» ведуть на статті сайту — лише коли їх кілька; інакше звичайний допис
            scenario = {**scenario, "prompt": NO_LINKS + " Тема й тон — як у форматі: " + scenario["prompt"][:300], "example": ""}
        if not t:
            return await self.host.notify(chat, "Шаблон не знайдено.")
        if not items:
            return await self.host.notify(chat, "🧾 Нічого не зібрано. Увімкніть збір і надішліть новини.", [[("🧾 Зведення", self.cb("dg"))]])
        try:
            data, model = await self.engine._json(digest_prompt(items, t, scenario), system_prompt(self.store.get("rules") or ""), "🧾 Зведення")
            data = clean(data)
            ok = True
            if t.get("length"):
                data, ok, _ = await self.engine.fit_length(data, int(t["length"]), system_prompt(self.store.get("rules") or ""), "🧾 Зведення")
        except Exception as exc:  # noqa: BLE001
            return await self.host.notify(chat, f"⚠️ Зведення не вдалося: {esc(exc)[:300]}")
        for it in items:
            if it["url"] and it["url"] not in data["sources"]:
                data["sources"].append(it["url"])
        data["notes"] = (f"🧾 {t['label']} · з {len(items)} матеріалів. " + data.get("notes", "")).strip()
        did = self.store.add_draft(None, data, kind="digest", model=model, target=int(t.get("length") or 0),
                                   status="draft" if ok else "length_mismatch")
        self._autocheck(did)  # 🔎 кожна чернетка перевіряється одразу: факти й мова
        bundle = self.bundle_text(items)
        dest = t.get("dest") or "review"
        if dest.startswith("bot:"):
            msg = await self.send_bundle_to_bot(did, int(dest[4:]), bundle)
            await self.host.notify(chat, f"🧾 <b>{esc(t['label'])}</b> готове й відправлене: {esc(msg)}", [[("👀 Переглянути", self.cb("d", did))]])
        elif dest == "channel" and ok:
            self.store.update_draft(did, keep_version=True, status="approved", decided_by=chat)
            _ok, msg = await self.publish(did)
            await self.host.notify(chat, f"🧾 <b>{esc(t['label'])}</b>: {esc(msg)}", [[("👀 Переглянути", self.cb("d", did))]])
        else:
            await self.host.notify(chat, *self.card(did))
            bot = self.host.bot()
            if bot:
                from telegram import InputFile
                await bot.send_document(chat, InputFile(io.BytesIO(bundle.encode("utf-8")), filename=f"zibrani_materialy_{did}.txt"),
                                        caption=f"📎 Зібрані матеріали для «{t['label']}» · {len(items)}")
        self._mark_used(chat, [it["id"] for it in items])
        if t.get("clear"):
            self.clear_collected(chat, used_only=True)

    @staticmethod
    def link_of(it):
        u = (it.get("url") or "").strip()
        if u:
            return u
        m = __import__("re").search(r"https?://\S+", it.get("text") or "")
        return m.group(0) if m else ""

    def links_list(self, items):
        """Варіант 1: щільний список посилань на всі зібрані повідомлення (повтори посилань — один раз)."""
        seen, lines = set(), []
        for it in items:
            u = self.link_of(it)
            if u and u in seen:
                continue
            seen.add(u)
            head = " ".join((it.get("text") or "").split())[:70] or "без тексту"
            src = f"{esc(it['source'][:25])}: " if it.get("source") else ""
            lines.append(f"• {src}<a href=\"{esc(u)}\">{esc(head)}</a>" if u else f"• {src}{esc(head)}")
        return lines

    @staticmethod
    def merged_text(items):
        """Варіант 2: увесь отриманий текст одним, без жодних вилучень, окрім повторів (однакових абзаців)."""
        seen, parts = set(), []
        for it in items:
            for para in (it.get("text") or "").split("\n"):
                key = " ".join(para.lower().split())
                if not key:
                    if parts and parts[-1] != "":
                        parts.append("")
                    continue
                if key in seen:
                    continue
                seen.add(key)
                parts.append(para.strip())
            if parts and parts[-1] != "":
                parts.append("")
        return "\n".join(parts).strip()

    async def send_variant(self, chat, kind):
        import io as _io
        items = self.collected(chat)
        bot = self.host.bot()
        if kind == "cvl":
            lines = self.links_list(items)
            body = f"🔗 <b>Зібрано: {len(items)}</b> · посилань {sum(1 for x in lines if 'href' in x)}\n\n" + "\n".join(lines)
            if len(body) <= 3900:
                await bot.send_message(chat, body, parse_mode="HTML", disable_web_page_preview=True)
                return
            plain = "\n".join(f"{self.link_of(it)} — {' '.join((it.get('text') or '').split())[:120]}" for it in items)
            await bot.send_document(chat, _io.BytesIO(plain.encode()), filename="links.txt", caption=f"🔗 Список посилань · {len(items)}")
            return
        text = self.merged_text(items)
        if len(text) <= 3800:
            await bot.send_message(chat, f"📄 Усе одним текстом · {len(items)} повідомлень\n\n{text}"[:4096])
        else:  # завеликий — файлом; лонгрід чи pdf можна зробити з нього шаблоном «Готуй»
            await bot.send_document(chat, _io.BytesIO(text.encode()), filename="collected.txt",
                                    caption=f"📄 Усе одним текстом · {len(items)} повідомлень · {len(text)} символів — повтори прибрано, решта як є")

    def bundle_text(self, items):
        out = [f"Зібрані матеріали · {len(items)} · {time.strftime('%d.%m.%Y %H:%M')}", ""]
        for n, it in enumerate(items, 1):
            out.append(f"[{n}] {time.strftime('%d.%m %H:%M', time.localtime(it['at']))}" + (f" · {it['source']}" if it["source"] else "")
                       + (f" · {it['url']}" if it["url"] else ""))
            out.append(it["text"])
            out.append("")
        return "\n".join(out)

    async def send_bundle_to_bot(self, did, bid, bundle):
        res = await self.send_to_bot(did, bid)
        M = self.hub()
        if M and not res.startswith(("⚠️", "Не")):
            b = M.bot_get(bid)
            for i in range(0, min(len(bundle), 16000), 3800):  # матеріали — кількома подіями, щоб не обрізались
                eid, _why = M.event_add(0, "news_materials", bundle[i:i + 3800], "orion")
                if eid:
                    await M.deliver(M.event_get(eid), b)
        return res

    def _mark_used(self, chat, ids):
        with self.store.db() as con:
            con.executemany("UPDATE collect SET used=1 WHERE id=?", [(i,) for i in ids])

    # ----- маршрути
    async def digest_route(self, chat, a, x, y):
        if a == "dg":
            return None, self.digest_screen(chat)
        if a == "cgo":
            on = not self.collecting(chat)
            self.set_collecting(chat, on)
            return ("🟢 Збір увімкнено — надсилайте" if on else "⏹ Збір зупинено"), self.digest_screen(chat)
        if a == "cls":
            return None, self.collected_screen(chat)
        if a in ("cvl", "cvt"):
            if not self.collected(chat):
                return "Поки нічого не зібрано", self.digest_screen(chat)
            await self.send_variant(chat, a)
            return ("🔗 Список надіслано" if a == "cvl" else "📄 Текст надіслано"), self.digest_screen(chat)
        if a == "cpop":
            items = self.collected(chat)
            if items:
                with self.store.db() as con:
                    con.execute("DELETE FROM collect WHERE id=?", (items[-1]["id"],))
            return "Прибрано", self.collected_screen(chat)
        if a == "cclr":
            self.clear_collected(chat)
            return "🗑 Очищено", self.digest_screen(chat)
        if a == "cday":
            rows = [[("➕ " + t["title"], self.cb("cdt", t["id"]))] for t in self.desk.topics()]
            rows = [sum(rows[i:i + 2], []) for i in range(0, len(rows), 2)]
            rows.append([("➕ 🗂 Усі теми", self.cb("cdt", 0)), ("« Зведення", self.cb("dg"))])
            return None, ("➕ <b>Новини новинарні за добу</b>\n\nНа яку тему додати до зібраного? Бот візьме чернетки, схвалені й опубліковані "
                          "новини за 24 години, що стосуються теми (за ключовими словами теми й категорією).\nТеми й слова — ✍️ Як писати → 🗂 Теми пошуку.", rows)
        if a == "cdt":
            day = time.time() - 86400
            topic = next((t for t in self.desk.topics() if t["id"] == int(x)), None) if x and x != "0" else None
            have = {it["text"][:80] for it in self.collected(chat)}
            n = 0
            for d in self.store.drafts(("approved", "published", "draft"), since=day, limit=200):
                if d["kind"] != "news":
                    continue
                text = d["headline"] + "\n" + d["body"]
                if topic and not self.desk.matches_topic(topic, text, d.get("category", "")):
                    continue
                if text[:80] in have:
                    continue
                self.add_collected(chat, "text", text, "новинарня #" + str(d["id"]), (d["sources"] or [""])[0])
                n += 1
            name = topic["title"] if topic else "усі теми"
            return (f"➕ {name}: додано {n}" if n else f"За добу немає новин на тему «{name}»"), self.digest_screen(chat)
        if a == "cmk":
            if not self.collected(chat):
                return "Нічого не зібрано", self.digest_screen(chat)
            return None, self.scenario_pick_screen(x)
        if a in ("cly", "cln", "cll"):  # 🔗 відповідь: чи є кілька статей сайту для добірки з «ТУТ👈🏻»
            tid, _, sid = (y or "").partition("|")
            if a == "cll":
                self.ask(chat, "cll", f"{x}|{tid}|{sid}")
                return None, ("🔗 Надішліть посилання на статті сайту на цю тему — кожне з нового рядка (можна з короткою назвою).",
                              [[("✖️ Скасувати", self.cb("dg"))]])
            return self._links_go(chat, x, tid, sid, has=(a == "cly"))
        if a == "csa":  # 🤖 бот сам обирає формат (і чи робити енергетику окремим зведенням)
            plan = self.auto_plan(self.collected(chat))
            if any(next((s_ for s_ in self.scenarios() if s_["id"] == sid and s_.get("links")), None) for sid, _ids in plan) \
                    and not self.__dict__.get("_links_ok", {}).get(chat):
                return None, self.links_ask_screen("auto", x, "")
            for sid, ids in plan:
                sc = next((s_ for s_ in self.scenarios() if s_["id"] == sid), None)
                self._bg(self.make_from_collected(chat, x, sc or "", only_ids=ids))
            names = " + ".join(next((s_["label"] for s_ in self.scenarios() if s_["id"] == sid), "без сценарію") for sid, _ids in plan)
            return "🧾 Готую…", (f"🤖 <b>Бот обрав:</b> {esc(names)}\nСтатті й матеріали прийдуть окремо.", [[("🧾 Зведення", self.cb("dg"))]])
        if a == "csg":
            sc = next((s_ for s_ in self.scenarios() if s_["id"] == y), None)
            if sc and sc.get("links"):  # добірка з «ТУТ👈🏻» — спершу питаємо про статті сайту
                return None, self.links_ask_screen("one", x, y)
            self._bg(self.make_from_collected(chat, x, sc or ""))
            return "🧾 Готую…", ("🧾 <b>Готую зведення</b>" + (f" · {esc(sc['label'])}" if sc else "")
                                + " — стаття й матеріали прийдуть окремо (або підуть адресату з шаблону).", [[("🧾 Зведення", self.cb("dg"))]])
        if a == "csp":
            self.ask(chat, "csp", x)
            return None, ("✍️ Напишіть свій промт для цього зведення — як скласти, на чому наголосити:", [[("✖️ Скасувати", "m:cancel")]])
        if a == "csl":
            return None, self.scenarios_screen()
        if a == "csd":
            self.store.set("digest_scenarios", [c for c in self.scenarios() if c["id"] != x] or [dict(DEFAULT_SCENARIOS[0])])
            return "Прибрано", self.scenarios_screen()
        if a == "csn":
            self.ask(chat, "csn")
            return None, ("➕ Новий сценарій: <code>емодзі Назва | промт</code>\nНаприклад: <code>🌿 Еко-фокус | Наголос на впливі на довкілля й тварин, що можуть зробити читачі.</code>", [[("✖️ Скасувати", "m:cancel")]])
        if a == "cse":
            self.ask(chat, "cse", x)
            sc = next((c for c in self.scenarios() if c["id"] == x), {})
            return None, (f"✏️ Новий текст сценарію «{esc(sc.get('label', ''))}» (або <code>Назва | промт</code>). Зараз:\n<i>{esc(sc.get('prompt', ''))}</i>", [[("✖️ Скасувати", "m:cancel")]])
        if a == "ctp":
            return None, self.templates_screen_d()
        if a == "cte":
            return None, self.template_edit_screen(x)
        if a == "ctd":
            self.store.set("digest_templates", [t for t in self.templates() if t["id"] != x] or [dict(DEFAULT_TEMPLATES[0])])
            return "Прибрано", self.templates_screen_d()
        if a == "ctn":
            ts = self.templates() + [{"id": "t" + secrets.token_hex(3), "label": "🧾 Новий шаблон", "length": 2000, "dest": "review", "clear": True, "ideas": ""}]
            self.store.set("digest_templates", ts)
            return None, self.template_edit_screen(ts[-1]["id"])
        if a == "ctx":
            self._save_tpl(x, dest=y)
            return None, self.template_edit_screen(x)
        if a == "ctc":
            t = next((t for t in self.templates() if t["id"] == x), {})
            self._save_tpl(x, clear=not t.get("clear"))
            return None, self.template_edit_screen(x)
        if a in ("ctl", "cti", "ctz"):
            self.ask(chat, a, x)
            q = {"ctl": "✏️ Назва кнопки (з емодзі), наприклад «🌿 Еко-тиждень»:",
                 "cti": "💡 Ідеї й вказівки для цього зведення: структура, тон, на чому наголосити, що пропускати:",
                 "ctz": "📏 Обсяг у символах (0 — вільний):"}[a]
            return None, (q, [[("✖️ Скасувати", "m:cancel")]])
        return None, None

    async def digest_text(self, chat, key, data, text):
        t = text.strip()
        if key == "cll":  # 🔗 посилання на статті сайту для добірки
            return await self.links_text(chat, data, t)
        if key == "csp":
            self._bg(self.make_from_collected(chat, data, t[:2000]))
            return "🧾 Готую…", ("🧾 <b>Готую зведення за вашим промтом</b> — результат прийде окремо.", [[("🧾 Зведення", self.cb("dg"))]])
        if key in ("csn", "cse"):
            label, sep, prompt = t.partition("|")
            scs = self.scenarios()
            if key == "csn":
                if not sep:
                    return "Формат: Назва | промт", self.scenarios_screen()
                scs.append({"id": "s" + secrets.token_hex(3), "label": label.strip()[:30], "prompt": prompt.strip()[:2000]})
            else:
                for c in scs:
                    if c["id"] == data:
                        if sep:
                            c["label"], c["prompt"] = label.strip()[:30], prompt.strip()[:2000]
                        else:
                            c["prompt"] = t[:2000]
            self.store.set("digest_scenarios", scs)
            return "Збережено", self.scenarios_screen()
        if key == "ctl":
            self._save_tpl(data, label=t[:40])
        elif key == "cti":
            self._save_tpl(data, ideas=t[:2000])
        elif key == "ctz":
            self._save_tpl(data, length=int(t) if t.isdigit() else 0)
        return "Збережено", self.template_edit_screen(data)
