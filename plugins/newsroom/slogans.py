"""💬 Гасла GreenPost до свят і сезонів: тема → 20 гасел → «ще 20» → обрані номери збираються в одне повідомлення для копіювання."""
from __future__ import annotations

import asyncio
import re

from plugins import esc

THEMES = ["❄️ Зима", "🌷 Весна", "☀️ Літо", "🍂 Осінь",  # пори року, далі свята за календарем
          "🎄 Новий рік", "🤝 День Соборності (Злуки УНР і ЗУНР)", "💘 День закоханих", "🥚 Великдень", "📜 День Конституції",
          "🇺🇦 День Незалежності", "🎃 Геловін", "🎅 День святого Миколая", "⭐ Різдво"]
SHORT = {"📜 День Конституції": "📜 Конституція", "🇺🇦 День Незалежності": "🇺🇦 Незалежність"}  # кнопки по дві в ряд не обрізаються
THEME_ROWS = [["❄️ Зима", "🌷 Весна"], ["☀️ Літо", "🍂 Осінь"], ["🎄 Новий рік", "🇺🇦 День Незалежності"],
              ["🤝 День Соборності (Злуки УНР і ЗУНР)"], ["💘 День закоханих", "🥚 Великдень"], ["📜 День Конституції", "🎃 Геловін"],
              ["🎅 День святого Миколая"], ["⭐ Різдво"]]
STYLE = ("GreenPost — українське медіа про довкілля, здоров'я, сільське господарство й енергетику. Гасла — коротко (3–9 слів), "
         "тепло, без пафосу й штампів, з екологічним настроєм: природа, дбайливість, чисте довкілля, земля, здоров'я, енергія, "
         "відповідальність. Як приклади тону: «Літо лікує землю і людей», «Дбай про землю — дій мудро», "
         "«Земля щедра до дбайливих людей», «Зберігайте спокій — читайте перевірене».")


def slogans_from_text(text):
    """Відповідь моделі → список гасел. Терпить markdown («**1.** гасло», «1) гасло», «1 – гасло»); без нумерації — рядки як є."""
    clean = (text or "").replace("**", "").replace("__", "")
    items = []
    for line in clean.splitlines():
        m = re.match(r"^\s*(?:[-•*]\s*)?\d{1,2}\s*[.)\-–:]\s*(.+?)\s*$", line)
        if m:
            items.append(m.group(1))
    if not items:  # модель забула нумерацію — беремо непорожні рядки
        items = [ln.strip() for ln in clean.splitlines() if ln.strip()]
    out = [re.sub(r"[«»\"*_#`]", "", x).strip(" .—-") for x in items]
    return [x for x in dict.fromkeys(out) if 2 <= len(x) <= 120][:20]


class SlogansUI:
    """Мікс до плагіна новинарні: екрани гасел (cb «slg»)."""

    def slg_state(self, chat):
        return self.store.get(f"slg:{chat}") or {"theme": "", "items": [], "seen": [], "saved": []}

    def slg_save(self, chat, s):
        s["seen"] = s.get("seen", [])[-300:]
        self.store.set(f"slg:{chat}", s)

    def slg_home(self, chat):
        s = self.slg_state(chat)
        ix = {t: i for i, t in enumerate(THEMES)}
        rows = [[(SHORT.get(t, t), self.cb("slg", "t", ix[t])) for t in r] for r in THEME_ROWS]
        rows.append([("✍️ Своя тема", self.cb("slg", "own"))])
        if s.get("saved"):
            rows.append([(f"⭐ Обрані гасла · {len(s['saved'])}", self.cb("slg", "s"))])
        rows.append([("« Контент-план", self.cb("obcp"))])
        return ("💬 <b>Гасла GreenPost</b>\n\nОберіть тему — бот запропонує 20 гасел у стилі видання. Не сподобались — «🔄 Ще 20». "
                "Сподобались — напишіть їхні номери, і вони зберуться в «⭐ Обрані» одним повідомленням для копіювання."), rows

    async def slg_gen(self, chat, theme):
        s = self.slg_state(chat)
        if theme != s.get("theme"):
            s["seen"] = []
        avoid = "\n".join("- " + x for x in s.get("seen", [])[-60:])
        topic = re.sub(r"^\W+", "", theme)
        prompt = (f"Придумай 20 різних гасел українською на тему «{topic}» для соцмереж і обкладинок. {STYLE} "
                  "Кожне — з нового рядка у форматі «N. гасло», без лапок, без емодзі, без пояснень."
                  + (f"\nНЕ повторюй і не перефразовуй ці, що вже були:\n{avoid}" if avoid else ""))
        ask = getattr(self.host, "ask_ai", None)
        text = ""
        if ask:
            try:
                text, _m = await asyncio.wait_for(ask(prompt, system="Ти — копірайтер екологічного медіа GreenPost.", label="💬 Гасла"), 90)
            except Exception:  # noqa: BLE001
                text = ""
        items = slogans_from_text(text)
        s.update(theme=theme, items=items)
        s["seen"] = s.get("seen", []) + items
        self.slg_save(chat, s)
        return self.slg_list(chat)

    def slg_list(self, chat, picking=False):
        s = self.slg_state(chat)
        if not s.get("items"):
            return ("💬 ШІ зараз не відповів — гасел немає. Спробуйте «🔄 Ще 20» за хвилину.",
                    [[("🔄 Ще 20", self.cb("slg", "more"))], [("« Теми", self.cb("slg"))]])
        lines = [f"💬 <b>{esc(s['theme'])}</b> · 20 гасел", ""] + [f"{i}. {esc(x)}" for i, x in enumerate(s["items"], 1)]
        lines += ["", "⭐ <b>Напишіть номери, які сподобались</b>, напр.: <code>2, 7, 15</code> — список лишається перед очима."
                  if picking else "Сподобались? Натисніть «⭐ Зберегти номери» й напишіть, напр.: <code>2, 7, 15</code>."]
        rows = [[("🔄 Ще 20", self.cb("slg", "more")), ("⭐ Зберегти номери", self.cb("slg", "pick"))],
                [(f"⭐ Обрані · {len(s.get('saved', []))}", self.cb("slg", "s")), ("« Теми", self.cb("slg"))]]
        return "\n".join(lines)[:4000], rows

    def slg_saved(self, chat):
        s = self.slg_state(chat)
        sv = s.get("saved", [])
        if not sv:
            return "⭐ Обраних гасел поки немає.", [[("« Теми", self.cb("slg"))]]
        body = "\n".join(sv)
        return (f"⭐ <b>Обрані гасла · {len(sv)}</b>\nТоркніться блоку — скопіюються всі разом.\n\n<pre>{esc(body)}</pre>")[:4000], [
            [("🧹 Очистити все", self.cb("slg", "clr")), ("➖ Прибрати номери", self.cb("slg", "rm"))],
            [("« Теми", self.cb("slg"))]]

    def slg_pick(self, chat, text, remove=False):
        s = self.slg_state(chat)
        nums = [int(n) for n in re.findall(r"\d+", text or "")]
        if remove:
            keep = [x for i, x in enumerate(s.get("saved", []), 1) if i not in nums]
            s["saved"] = keep
            self.slg_save(chat, s)
            return "➖ Прибрано", self.slg_saved(chat)
        got = [s["items"][n - 1] for n in nums if 1 <= n <= len(s.get("items", []))]
        if not got:
            self.ask(chat, "slgpick", None)
            return "Потрібні номери зі списку, напр. 2, 7, 15", None
        s["saved"] = list(dict.fromkeys(s.get("saved", []) + got))
        self.slg_save(chat, s)
        return f"⭐ Збережено: {len(got)}", self.slg_list(chat)

    async def slg_route(self, chat, x, y):
        if not x:
            return None, self.slg_home(chat)
        if x == "t" and y is not None and str(y).isdigit() and int(y) < len(THEMES):
            s = self.slg_state(chat)
            if s.get("theme") == THEMES[int(y)] and s.get("items"):  # «Назад» чи повторне відкриття теми — ті самі гасла; нові — лише «🔄 Ще 20»
                return None, self.slg_list(chat)
            return "💬 Придумую…", await self.slg_gen(chat, THEMES[int(y)])
        if x == "own":
            self.ask(chat, "slgown", None)
            return None, ("✍️ Напишіть тему для гасел (напр. «День Землі», «Збір врожаю», «Енергозбереження»).", [[("« Теми", self.cb("slg"))]])
        if x == "more":
            s = self.slg_state(chat)
            return "🔄 Ще 20…", await self.slg_gen(chat, s.get("theme") or THEMES[0])
        if x == "pick":
            self.ask(chat, "slgpick", None)
            t_, _r = self.slg_list(chat, picking=True)  # гасла лишаються на екрані, поки обираєте номери
            return None, (t_, [[("✖️ Скасувати", self.cb("slg", "l"))]])
        if x == "l":
            return None, self.slg_list(chat)
        if x == "s":
            return None, self.slg_saved(chat)
        if x == "clr":
            s = self.slg_state(chat)
            s["saved"] = []
            self.slg_save(chat, s)
            return "🧹 Очищено", self.slg_home(chat)
        if x == "rm":
            self.ask(chat, "slgrm", None)
            return None, ("➖ Які номери прибрати з обраних? Напр. <code>1, 3</code>.", [[("« Обрані", self.cb("slg", "s"))]])
        return None, self.slg_home(chat)
