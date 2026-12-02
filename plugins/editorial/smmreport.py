"""📊 Звіт по SMM: з «набору знаків» (текст слайдів підряд) — у суцільний звіт з аналітикою.

Звіт (Google Презентація, лише читаємо) — таблиця: мережа (FACEBOOK, INSTAGRAM…) → рядки
«Тип · Мета · на початку · на кінець · ріст/падіння · підписалось · відписалось».
Бот розбирає її, зберігає кожен місяць в історії й показує місяць, квартал (сума місяців) і рік.
"""
from __future__ import annotations

import datetime as dt
import re

from plugins import esc

MONTHS = ["січ", "лют", "берез", "квіт", "трав", "черв", "лип", "серп", "верес", "жовт", "листопад", "груд"]
MONTH_NAMES = ["Січень", "Лютий", "Березень", "Квітень", "Травень", "Червень", "Липень", "Серпень", "Вересень", "Жовтень",
               "Листопад", "Грудень"]
NET_ICON = {"FACEBOOK": "📘", "INSTAGRAM": "📸", "TELEGRAM": "✈️", "TIKTOK": "🎵", "YOUTUBE": "▶️", "X": "✖️", "TWITTER": "✖️",
            "THREADS": "🧵", "TUMBLR": "📓", "САЙТ": "🌐", "SITE": "🌐", "LINKEDIN": "💼", "VIBER": "💜"}
_LOOK = str.maketrans("АВЕКМНОРСТХІаеорсіху", "ABEKMHOPCTXIaeopcixy")


CUSTOM = {}  # {"FACEBOOK": "id кастомного емодзі"} — справжні іконки, якщо бот має право на кастомні емодзі (Fragment)


def icon_html(name):
    e = icon(name)
    n = str(name or "").translate(_LOOK).upper().strip()
    cid = CUSTOM.get(n)
    return f'<tg-emoji emoji-id="{cid}">{e}</tg-emoji>' if cid else e


def icon(name):
    """Емодзі соцмережі — і для назв із кириличними «двійниками» літер (TЕLEGRAM з кириличною Е тощо)."""
    n = str(name or "").translate(_LOOK).upper().strip()
    if n in NET_ICON:
        return NET_ICON[n]
    for k, v in NET_ICON.items():
        if len(k) > 2 and k in n:
            return v
    if "ТЕЛЕГР" in str(name).upper():
        return "✈️"
    return "🔹"


META_NETS = {"FACEBOOK", "INSTAGRAM"}

HEAD_WORDS = ("тип", "мета", "показники", "ріст", "підписал", "відписал", "звіт")
NUM = re.compile(r"[-−–+]?\s*\d[\d\s  .,]*")


def num(s):
    """«274 994» → 274994; «0,07%» → 0.07; не число → None."""
    t = str(s).replace(" ", " ").replace(" ", " ")
    m = re.search(r"\d[\d ]*(?:[.,]\d+)?", t)
    if not m:
        return None
    v = m.group(0).replace(" ", "").replace(",", ".")
    try:
        return float(v) if "." in v else int(v)
    except ValueError:
        return None


def is_net(line):
    t = line.strip()
    return bool(t) and not re.search(r"\d", t) and (t.upper() in NET_ICON or (t == t.upper() and re.search(r"[A-ZА-ЯІЇЄҐ]{2,}", t) and len(t) <= 20))


def is_numeric(line):
    t = line.strip().lstrip("➕➖+-−–— ").strip()
    return bool(t) and bool(re.fullmatch(r"[\d\s  .,]+(?:\s*\([\d\s.,]+%\))?%?", t))


def parse(lines):
    """Рядки звіту (усі слайди підряд) → {"title", "period": (рік, місяць) | None, "nets": [{"name", "rows": [...]}]}."""
    lines = [" ".join(str(x).split()) for x in lines]  # номер рядка = номер абзацу в презентації (для правок)
    title = next((x for x in lines if x and not is_net(x) and not is_numeric(x)), "Звіт по SMM")
    out = {"title": title, "period": period_of(" ".join(lines)), "nets": []}
    cur = None
    row = None
    for li, ln in enumerate(lines):
        if not ln:
            continue
        if not re.search(r"[\wА-Яа-яІіЇїЄєҐґ]", ln):  # лише значки (➖, —) — пропускаємо
            continue
        if is_net(ln) and not any(ln.lower().startswith(w) for w in HEAD_WORDS):
            cur = {"name": ln.strip().upper(), "rows": []}
            out["nets"].append(cur)
            row = None
            continue
        if cur is None:
            continue
        if is_numeric(ln):
            if row is None:
                row = {"type": "", "goal": "", "nums": []}
                cur["rows"].append(row)
            sign = -1 if ln.strip()[:1] in "➖-−–—" else 1
            row["nums"].append((num(ln), sign, "%" in ln, li))
            continue
        # текст: новий рядок (тип), якщо в попередньому вже є числа; інакше — мета
        if row is None or row["nums"]:
            row = {"type": ln, "goal": "", "nums": []}
            cur["rows"].append(row)
        elif not row["goal"]:
            row["goal"] = ln
    for n in out["nets"]:
        rows = []
        for r in n["rows"]:
            vals = [v for v in r["nums"] if v[0] is not None]
            plain = [v for v in vals if not v[2]]
            if len(plain) < 2:
                continue
            start, end = plain[0][0], plain[1][0]
            idx = {"start": plain[0][3], "end": plain[1][3]}
            rest = [v for v in vals if v[3] > plain[1][3]]
            if rest:  # перше після «на кінець» — «ріст/падіння»
                idx["delta"] = rest[0][3]
                rest = rest[1:]
            sv = next((v for v in rest if v[1] > 0), None)
            uv = next((v for v in rest if v[1] < 0), None)
            if sv:
                idx["sub"] = sv[3]
            if uv:
                idx["unsub"] = uv[3]
            rows.append({"type": r["type"], "goal": r["goal"], "start": start, "end": end, "sub": sv[0] if sv else None,
                         "unsub": uv[0] if uv else None, "idx": idx})
        n["rows"] = rows
    nets = [n for n in out["nets"] if n["rows"]]
    for n in nets:  # рядок без «Типу» (об'єднана клітинка) — це підписники
        for r in n["rows"]:
            if not r["type"] and not r["goal"]:
                r["type"] = "Підписники"
    # Facebook і Instagram удруге — це окремі дані з Meta Business (власник): окремий блок «· Meta Business»
    seen_meta = set()
    for n in nets:
        base = n["name"].translate(_LOOK)
        if base in META_NETS:
            if base in seen_meta:
                n["name"] = base + " · META BUSINESS"
            seen_meta.add(base)
    # інша мережа двічі = той самий звіт, але верхня частина застаріла (минулий місяць), нижня — поточна: лишаємо нижню
    last = {}
    for n in nets:
        last[n["name"]] = n
    out["older"] = [n for n in nets if last[n["name"]] is not n]
    seen, uniq = set(), []
    for n in nets:
        if n["name"] not in seen:
            seen.add(n["name"])
            uniq.append(last[n["name"]])
    out["nets"] = uniq
    return out


def period_of(text):
    t = text.lower()
    y = re.search(r"\b(20\d\d)\b", t)
    for i, m in enumerate(MONTHS):
        if re.search(r"\b" + m, t):
            return (int(y.group(1)) if y else None, i + 1)
    d = re.search(r"\b\d{1,2}\.(\d{1,2})\.(20\d\d)\b", t)
    if d:
        return (int(d.group(2)), int(d.group(1)))
    return None


def fmt(v):
    if v is None:
        return "—"
    if isinstance(v, float) and not v.is_integer():
        return f"{v:.2f}".replace(".", ",")
    return f"{int(v):,}".replace(",", " ")


def delta(a, b):
    if a is None or b is None:
        return ""
    d = b - a
    pct = (d / a * 100) if a else 0
    arrow = "🟢 ▲" if d > 0 else ("🔴 ▼" if d < 0 else "⚪️ =")
    p = f"{abs(pct):.1f}".replace(".", ",").rstrip("0").rstrip(",") if abs(pct) >= 0.1 else f"{abs(pct):.2f}".replace(".", ",")
    return f"{arrow} {fmt(abs(d))} ({'+' if d > 0 else '−' if d < 0 else ''}{p}%)"


def kind(r):
    t = (r["type"] + " " + r["goal"]).lower()
    if "охоп" in t or "впізна" in t or "перегляд" in t:
        return "reach"
    if "залуч" in t or "взаєм" in t or "реакц" in t:
        return "eng"
    if "підпис" in t or "всього" in t:
        return "subs"
    return "other"


def aggregate(reports):
    """Кілька місяців (за порядком) → один звіт: початок першого, кінець останнього, підписки/відписки — сума."""
    nets = {}
    order = []
    for rep in reports:
        for n in rep["nets"]:
            if n["name"] not in nets:
                nets[n["name"]] = {}
                order.append(n["name"])
            for r in n["rows"]:
                k = r["type"] or r["goal"]
                a = nets[n["name"]].get(k)
                if a is None:
                    nets[n["name"]][k] = dict(r)
                else:
                    a["end"] = r["end"]
                    for f in ("sub", "unsub"):
                        if r.get(f) is not None:
                            a[f] = (a.get(f) or 0) + r[f]
    title = re.sub(r"\s+(за|—|-)\s+.*$", "", reports[-1]["title"]) if reports else ""
    return {"title": title, "nets": [{"name": n, "rows": list(nets[n].values())} for n in order]}


def analytics(rep):
    """Висновки без ШІ: загальні підсумки, лідери й просідання, залученість (ER)."""
    tot = {"reach": [0, 0], "eng": [0, 0], "subs": [0, 0]}
    sub = uns = 0
    moves = []
    er = []
    for n in [x for x in rep["nets"] if "META" not in x["name"]]:
        rr = {kind(r): r for r in n["rows"]}
        for k in tot:
            if k in rr:
                tot[k][0] += rr[k]["start"] or 0
                tot[k][1] += rr[k]["end"] or 0
        if "subs" in rr:
            sub += rr["subs"].get("sub") or 0
            uns += rr["subs"].get("unsub") or 0
        if "reach" in rr and rr["reach"]["start"]:
            moves.append(((rr["reach"]["end"] - rr["reach"]["start"]) / rr["reach"]["start"] * 100, n["name"]))
        if "reach" in rr and "eng" in rr and rr["reach"]["end"]:
            er.append((rr["eng"]["end"] / rr["reach"]["end"] * 100, n["name"]))
    L = []
    if tot["reach"][0]:
        L.append(f"• Охоплення разом: {fmt(tot['reach'][1])} — {delta(*tot['reach'])}")
    if tot["eng"][0]:
        L.append(f"• Взаємодії разом: {fmt(tot['eng'][1])} — {delta(*tot['eng'])}")
    if tot["subs"][0]:
        L.append(f"• Підписників разом: {fmt(tot['subs'][1])} — {delta(*tot['subs'])}" + (f" (прийшло {fmt(sub)}, пішло {fmt(uns)})" if sub or uns else ""))
    if moves:
        moves.sort()
        best, worst = moves[-1], moves[0]
        if best[0] > 0:
            L.append(f"• Найкраще зросло охоплення: {best[1].title()} (+{best[0]:.1f}%)".replace(".", ","))
        if worst[0] < 0:
            L.append(f"• Найбільше просіло: {worst[1].title()} ({worst[0]:.1f}%)".replace(".", ","))
    if er:
        er.sort()
        L.append("• Залученість (взаємодії / охоплення): " + ", ".join(f"{n.title()} {v:.1f}%".replace(".", ",") for v, n in reversed(er)))
        if len(er) > 1:
            L.append(f"  Найактивніша аудиторія — {er[-1][1].title()}.")
    if sub and uns:
        L.append(f"• Баланс підписок: {'+' if sub >= uns else '−'}{fmt(abs(sub - uns))} — " + ("аудиторія росте" if sub > uns else "відтік більший за приплив" if uns > sub else "без змін"))
    return L


def render(rep, label):
    """Суцільний звіт одним повідомленням: усі мережі, цифри з динамікою й аналітика."""
    L = [f"📊 <b>{esc(rep.get('title') or 'Звіт по SMM')}</b>", f"🗓 <b>{esc(label)}</b>", ""]
    if not rep["nets"]:
        return "\n".join(L + ["Не вдалося розібрати таблицю звіту — відкрийте оригінал."])
    for n in rep["nets"]:
        L.append(f"{icon_html(n['name'])} <b>{esc(n['name'].title())}</b>")
        for r in n["rows"]:
            name = r["type"] or r["goal"]
            goal = f" <i>({esc(r['goal'])})</i>" if r["goal"] and r["type"] else ""
            L.append(f"• {esc(name)}{goal}: <b>{fmt(r['end'])}</b>  {delta(r['start'], r['end'])}")
            L.append(f"   було {fmt(r['start'])}" + (f" · ➕ {fmt(r['sub'])} підписалось" if r.get("sub") is not None else "")
                     + (f" · ➖ {fmt(r['unsub'])} відписалось" if r.get("unsub") is not None else ""))
        L.append("")
    an = analytics(rep)
    if an:
        L += ["📈 <b>Аналітика</b>", "<blockquote>" + "\n".join(esc(x) for x in an) + "</blockquote>"]
    return "\n".join(L)


def report_month(d):
    """Звіт, що пишеться наприкінці місяця чи на початку наступного, — про місяць, який закінчився:
    до 10 числа — попередній місяць (кінець листопада і початок грудня — це листопад)."""
    if d.day <= 10:
        d = d.replace(day=1) - dt.timedelta(days=1)
    return d


def period_key(p, fallback):
    if p and p[1]:
        return f"{p[0] or fallback.year}-{p[1]:02d}"
    m = report_month(fallback)
    return f"{m.year}-{m.month:02d}"


def key_label(k):
    y, m = k.split("-")
    return f"{MONTH_NAMES[int(m) - 1]} {y}"


def quarter(k):
    y, m = k.split("-")
    return f"{y}-Q{(int(m) - 1) // 3 + 1}"


WD_NAMES = ["понеділок", "вівторок", "середа", "четвер", "п'ятниця", "субота", "неділя"]


def context_block(ctx):
    """🔗 UTM-переходи й ✈️ телеграм-канал GreenPost за той самий місяць."""
    L = []
    u = (ctx or {}).get("utm")
    if u:
        L.append("🔗 <b>Переходи за UTM-мітками</b>")
        L.append(f"• Кліків за місяць: <b>{fmt(u['clicks'])}</b>" + (f" (ще {fmt(u['shortio_all_time'])} у Short.io за весь час)" if u.get("shortio_all_time") else ""))
        if u.get("networks"):
            L.append("• Звідки: " + ", ".join(f"{icon(k)} {esc(str(k))} {fmt(n)}" for k, n in u["networks"]))
        if u.get("articles"):
            L.append("• Найбільше переходів: " + "; ".join(f"{esc(str(k).split('//')[-1][:45])} — {fmt(n)}" for k, n in u["articles"]))
        L.append("")
    t = (ctx or {}).get("tg")
    if t:
        L.append("✈️ <b>Телеграм-канал GreenPost</b>")
        L.append(f"• Дописів: <b>{t['posts']}</b> · переглядів: <b>{fmt(t['views'])}</b> · у середньому {fmt(t['avg'])} на допис"
                 + (f" ({delta(t['prev_avg'], t['avg'])} до попередніх 30 днів)" if t.get("prev_avg") else ""))
        L.append(f"• Реакцій {fmt(t['likes'])} · поширень {fmt(t['reposts'])} · коментарів {fmt(t['comments'])}")
        for title, url, v in t.get("top", []):
            L.append(f"• 🔝 <a href=\"{esc(url)}\">{esc(title or 'допис')}</a> — {fmt(v)}")
        L.append("")
    return L


def advice(rep, ctx):
    """💡 Подальші поради — з цифр самого звіту, UTM-переходів і каналу (без ШІ, нічого не вигадуємо)."""
    T = []
    for n in [x for x in rep["nets"] if "META" not in x["name"]]:
        rr = {kind(r): r for r in n["rows"]}
        nm = icon(n["name"]) + " " + n["name"].title()
        re_, en, su = rr.get("reach"), rr.get("eng"), rr.get("subs")
        if re_ and re_["start"] and (re_["end"] - re_["start"]) / re_["start"] <= -0.1:
            if en and en["start"] and en["end"] >= en["start"]:
                T.append(f"{nm}: охоплення впало, а взаємодії тримаються — аудиторія лояльна, але алгоритм показує менше. "
                         "Більше форматів, які мережа просуває (відео/рілс, каруселі), і частіші публікації в пікові години.")
            elif en:
                T.append(f"{nm}: просіли й охоплення, й взаємодії — перегляньте теми й подачу: що з минулого місяця «зайшло», те й повторити; "
                         "додати заклики до обговорення.")
            else:
                T.append(f"{nm}: охоплення впало більш ніж на 10% — перевірте частоту й час публікацій, додайте формати, які мережа просуває.")
        elif re_ and re_["start"] and (re_["end"] - re_["start"]) / re_["start"] >= 0.1:
            T.append(f"{nm}: охоплення зросло — закріпіть успіх: ті самі формати й час публікацій, частіше.")
        if su and su.get("unsub") and su.get("sub") is not None and su["unsub"] > su["sub"]:
            T.append(f"{nm}: відписок більше, ніж підписок — менше повторів і реклами, більше корисного; перевірте частоту дописів.")
        if re_ and en and re_["end"] and en["end"] / re_["end"] < 0.02:
            T.append(f"{nm}: низька залученість (<2%) — питання до читачів, опитування, коротші тексти з чітким висновком.")
    u = (ctx or {}).get("utm")
    if u is not None:
        if not u.get("clicks"):
            T.append("🔗 UTM: переходів за місяць майже немає — публікуйте саме короткі посилання з міток, тоді видно, яка мережа веде людей на сайт.")
        elif u.get("networks"):
            best = u["networks"][0][0]
            T.append(f"🔗 UTM: найбільше людей на сайт приводить {icon(best)} {best} — ставте туди посилання на ключові матеріали першими.")
    t = (ctx or {}).get("tg")
    if t:
        if t.get("prev_avg") and t["avg"] < t["prev_avg"] * 0.85:
            T.append("✈️ Телеграм-канал: перегляди на допис нижчі, ніж місяцем раніше — менше дрібних дописів, більше сильних тем і фото/відео.")
        if t.get("best_hour") is not None:
            T.append(f"✈️ Телеграм-канал: найбільше переглядів збирають дописи близько {t['best_hour']:02d}:00 — важливе публікуйте в цей час; "
                     f"найактивніший день — {WD_NAMES[t['busy_wd']]}.")
        if t.get("top"):
            T.append("✈️ Телеграм-канал: теми з топу місяця варто продовжити й розкласти на інші мережі (картка, відео, допис).")
    return T


def render_full(rep, label, ctx=None):
    base = render(rep, label)
    extra = context_block(ctx)
    tips = advice(rep, ctx)
    if extra:
        base += "\n\n" + "\n".join(extra).rstrip()
    if tips:
        base += "\n\n💡 <b>Що робити далі</b>\n<blockquote expandable>" + "\n".join("• " + esc(x) for x in tips[:10]) + "</blockquote>"
    return base


SHORT_KIND = {"reach": "Охоплення", "eng": "Взаємодії", "subs": "Підписники"}


def net_title(name):
    """«FACEBOOK · META BUSINESS» → «Meta Facebook»; інші — «Facebook»."""
    n = str(name)
    if "META" in n.upper():
        return "Meta " + n.split("·")[0].strip().title()
    return n.title()


def dot(a, b):
    """Зміна для таблички: 🟢▲4,6% / 🔴▼4,6% / ⚪0%."""
    if not a:
        return ""
    p = (b - a) / a * 100
    v = f"{abs(p):.1f}" if abs(p) >= 0.1 else f"{abs(p):.2f}"
    v = v.rstrip("0").rstrip(".").replace(".", ",")
    return ("🟢▲" if p > 0 else "🔴▼" if p < 0 else "⚪") + v + "%"


def exact(v):
    """Точне число з пробілами: 1 000 000; дробове — з комою."""
    if v is None:
        return "—"
    if isinstance(v, float) and not v.is_integer():
        return f"{v:,.2f}".replace(",", " ").replace(".", ",")
    return f"{int(v):,}".replace(",", " ")


def cnum(v):
    """Коротко для таблиці: 5 500 · 261,3к · 1,4м."""
    if v is None:
        return "—"
    a = abs(v)
    if a >= 1_000_000:
        return f"{v / 1_000_000:.2f}".rstrip("0").rstrip(".").replace(".", ",") + "м"
    if a >= 10_000:
        return f"{v / 1000:.1f}".rstrip("0").rstrip(".").replace(".", ",") + "к"
    return f"{int(v):,}".replace(",", " ")


def cpct(a, b):
    if not a:
        return ""
    p = (b - a) / a * 100
    v = f"{abs(p):.1f}" if abs(p) >= 0.1 else f"{abs(p):.2f}"
    return ("▲" if p > 0 else "▼" if p < 0 else "=") + v.rstrip("0").rstrip(".").replace(".", ",") + "%"


def short(v):
    """261 289 → «261,3 тис»; 1 040 000 → «1,04 млн»."""
    if v is None:
        return "—"
    a = abs(v)
    if a >= 1_000_000:
        return f"{v / 1_000_000:.2f}".rstrip("0").rstrip(".").replace(".", ",") + " млн"
    if a >= 10_000:
        return f"{v / 1000:.1f}".rstrip("0").rstrip(".").replace(".", ",") + " тис"
    return fmt(v)


def pct(a, b):
    if not a:
        return ""
    p = (b - a) / a * 100
    arrow = "🟢▲" if p > 0 else ("🔴▼" if p < 0 else "⚪️")
    v = f"{abs(p):.1f}" if abs(p) >= 0.1 else f"{abs(p):.2f}"
    return f"{arrow}{v.rstrip('0').rstrip('.').replace('.', ',')}%"


def bar(part, total, width=10):
    n = round(width * part / total) if total else 0
    return "▰" * n + "▱" * (width - n)


def totals(rep):
    """Підсумки звіту без Meta (щоб не рахувати двічі): {"reach": кінець, "eng": …, "subs": …}."""
    out = {"reach": 0, "eng": 0, "subs": 0}
    for n in rep.get("nets", []):
        if "META" in n["name"]:
            continue
        for r in n["rows"]:
            k = kind(r)
            if k in out:
                out[k] += r.get("end") or 0
    return out


def render_pretty(rep, label, ctx=None, extras=True, compact=0, prev=None, prev_label=""):
    """compact: 2 — без смужок частки; 3 — ще коротші поради й блок «поруч»."""
    t = _render_pretty(rep, label, ctx, extras, compact)
    if prev and prev.get("nets"):  # 📅 порівняно з попереднім місяцем — з історії, яку бот зберігає сам
        a, b = totals(prev), totals(rep)
        names = {"reach": "👁 охоплення", "eng": "💬 взаємодії", "subs": "👥 підписники"}
        bits = [f"{names[k]} {exact(a[k])} → {exact(b[k])} {pct(a[k], b[k])}" for k in names if a[k] and b[k]]
        if bits:
            line = f"\n📅 <b>Порівняно з попереднім місяцем</b> ({esc(prev_label)})\n" + "\n".join(bits)
            t = t.replace("\n\n", "\n\n📌", 1) if False else t
            i = t.find("\n", t.find("📌 <b>Головне</b>") + 1)
            j = t.find("\n\n", i) if i > 0 else -1
            t = (t[:j] + line + t[j:]) if j > 0 else (t + line)
    return t


def render_fit(rep, label, ctx=None, limit=3900):
    """Усе в одному повідомленні (Telegram — до 4096 знаків): якщо не влазить — стискаємо другорядне, а не ховаємо в кнопку."""
    for c in range(4):
        t = _render_pretty(rep, label, ctx, True, c)
        if visible_len(t) <= limit:
            return t
    return t


def _render_pretty(rep, label, ctx=None, extras=True, compact=0):
    """Наочний звіт: головне зверху, мережі одним рядком, деталі — у розгортаних блоках, частки — смужками."""
    title = re.sub(r"\s+(за|—|-)\s+.*$", "", rep.get("title") or "Звіт по SMM")
    L = [f"📊 <b>{esc(title)}</b> · {esc(label)}"]
    if not rep["nets"]:
        return "\n".join(L + ["", "Не вдалося розібрати таблицю звіту — відкрийте оригінал."])
    tot = {"reach": [0, 0], "eng": [0, 0], "subs": [0, 0]}
    sub = uns = 0
    per = []
    for n in rep["nets"]:
        rr = {kind(r): r for r in n["rows"]}
        per.append((n, rr))
        if "META" in n["name"]:
            continue  # Meta — ті самі дані іншим підрахунком: у підсумки не додаємо, щоб не рахувати двічі
        for k in tot:
            if k in rr:
                tot[k][0] += rr[k]["start"] or 0
                tot[k][1] += rr[k]["end"] or 0
        if "subs" in rr:
            sub += rr["subs"].get("sub") or 0
            uns += rr["subs"].get("unsub") or 0
    L += ["", "📌 <b>Головне</b>"]
    if tot["reach"][0]:
        L.append(f"👁 Охоплення: <b>{exact(tot['reach'][1])}</b> {pct(*tot['reach'])}")
    if tot["eng"][0]:
        L.append(f"💬 Взаємодії: <b>{exact(tot['eng'][1])}</b> {pct(*tot['eng'])}")
    if tot["subs"][0]:
        L.append(f"👥 Підписники: <b>{exact(tot['subs'][1])}</b> {pct(*tot['subs'])}"
                 + (f" · ➕{fmt(sub)} ➖{fmt(uns)} = <b>{'+' if sub >= uns else '−'}{fmt(abs(sub - uns))}</b>" if sub or uns else ""))
    # лідер і просідання за охопленням
    mv = sorted(((rr["reach"]["end"] - rr["reach"]["start"]) / rr["reach"]["start"] * 100, n["name"]) for n, rr in per
                if "reach" in rr and rr["reach"]["start"] and "META" not in n["name"])
    if mv:
        if mv[-1][0] > 0:
            L.append(f"🏆 Охоплення найкраще росте: {icon(mv[-1][1])} <b>{esc(mv[-1][1].title())}</b>")
        if mv[0][0] < 0:
            L.append(f"⚠️ Охоплення найбільше просіло: {icon(mv[0][1])} <b>{esc(mv[0][1].title())}</b>")
    # частки охоплення
    reach = [(rr["reach"]["end"] or 0, n["name"]) for n, rr in per if "reach" in rr and "META" not in n["name"]]
    if len(reach) > 1 and tot["reach"][1] and compact < 2:
        L += ["", "📶 <b>Частка охоплення</b>"]
        for v, nm in sorted(reach, reverse=True):
            L.append(f"<code>{bar(v, tot['reach'][1])}</code> {icon(nm)} {esc(nm.title())} {round(v / tot['reach'][1] * 100)}%")
    # мережі: табличка (<pre>) «було · стало · зміна» з 🟢/🔴; під нею — шкали частки охоплення й залученості, далі згорнуті топ-дописи.
    # Meta Facebook / Meta Instagram (ті самі дані, інша система підрахунку) — наприкінці, як окремі мережі, без топ-дописів.
    L += ["", "🗂 <b>Мережі</b>"]
    ers = [rr["eng"]["end"] / rr["reach"]["end"] * 100 for _n, rr in per if "reach" in rr and "eng" in rr and rr["reach"]["end"]]
    er_max = max(ers) if ers else 0
    ordered = [x for x in per if "META" not in x[0]["name"]] + [x for x in per if "META" in x[0]["name"]]
    for n, rr in ordered:
        L.append(f"{icon_html(n['name'])} <b>{esc(net_title(n['name']))}</b>")
        cells = []
        for r in n["rows"]:
            nm = SHORT_KIND.get(kind(r)) or (r["type"] or r["goal"])[:11]
            cells.append((nm, exact(r["start"]), exact(r["end"]), dot(r["start"], r["end"])))
        w1 = max([len(c[0]) for c in cells] + [0])
        w2 = max([len(c[1]) for c in cells] + [4])
        w3 = max([len(c[2]) for c in cells] + [5])
        t = [f"{'':<{w1}} {'було':>{w2}} {'стало':>{w3}} зміна"] + [f"{a:<{w1}} {b:>{w2}} {c:>{w3}} {d}" for a, b, c, d in cells]
        L.append("<pre>" + esc("\n".join(t)) + "</pre>")
        under = []
        if "reach" in rr and tot["reach"][1] and len(reach) > 1 and "META" not in n["name"]:
            v = rr["reach"]["end"] or 0
            under.append(f"<code>{bar(v, tot['reach'][1])}</code> {round(v / tot['reach'][1] * 100)}% усього охоплення")
        if "reach" in rr and "eng" in rr and rr["reach"]["end"]:
            er = rr["eng"]["end"] / rr["reach"]["end"] * 100
            under.append(f"<code>{bar(er, er_max or er)}</code> Залученість {er:.1f}%".replace(".", ","))
        subs = next((r for r in n["rows"] if r.get("sub") is not None or r.get("unsub") is not None), None)
        if subs:
            under.append(f"Прийшло {fmt(subs.get('sub') or 0)}, пішло {fmt(subs.get('unsub') or 0)}")
        if under:
            L.append("\n".join(under))
        if "META" not in n["name"]:
            tb = top_block((rep.get("top") or {}).get(n["name"]) or (rep.get("top") or {}).get(str(n["name"]).translate(_LOOK).upper()))
            if tb:
                L.append(tb)
        L.append("")
    extra = context_block(ctx) if extras else []
    if compact >= 3:
        extra = [x for x in extra if not x.startswith("• 🔝")]
    if extra:
        L += ["", "🔎 <b>Поруч зі звітом</b>", "<blockquote expandable>" + "\n".join(x for x in extra if x).replace("<b>", "").replace("</b>", "") + "</blockquote>"]
    tips = advice(rep, ctx) if extras else []
    if tips:
        L += ["", "💡 <b>Що робити далі</b>", "<blockquote expandable>" + "\n".join("• " + esc(x) for x in tips[:(10 if compact < 3 else 5)]) + "</blockquote>"]
    return "\n".join(L)


def plain(v):
    return f"{int(v):,}".replace(",", " ") if float(v).is_integer() else str(v).replace(".", ",")


FIELDS = {"start": "на початку", "end": "на кінець", "sub": "підписалось", "unsub": "відписалось"}


def delta_text(a, b):
    """Як у презентації: «➖ 13 705 (5%)»."""
    d = b - a
    p = abs(d) / a * 100 if a else 0
    ps = f"{p:.0f}" if p >= 1 else f"{p:.2f}".replace(".", ",")
    return f"{'➕' if d > 0 else '➖' if d < 0 else ''} {plain(abs(d))} ({ps}%)".strip()


def cell_text(field, v):
    return (("➕ " if field == "sub" else "➖ ") + plain(v)) if field in ("sub", "unsub") else plain(v)


def changes_for(row, field, value):
    """Які абзаци змінити: саме поле і, якщо змінились початок/кінець, — «ріст/падіння»."""
    idx = row.get("idx") or {}
    if field not in idx:
        return {}
    ch = {idx[field]: cell_text(field, value)}
    if field in ("start", "end") and "delta" in idx:
        a = value if field == "start" else row["start"]
        b = value if field == "end" else row["end"]
        ch[idx["delta"]] = delta_text(a, b)
    return ch


def extras_text(rep, label, ctx):
    """🔎 UTM і канал + 💡 поради — окремим екраном, якщо в одне повідомлення все не вміщається."""
    L = [f"🔎 <b>До звіту · {esc(label)}</b>", ""] + context_block(ctx)
    tips = advice(rep, ctx)
    if tips:
        L += ["💡 <b>Що робити далі</b>"] + ["• " + esc(x) for x in tips[:12]]
    return "\n".join(L)


def visible_len(html):
    import html as _h
    return len(_h.unescape(re.sub(r"<[^>]+>", "", html)))


# ---------------------------------------------------------------- 🔝 найпопулярніші дописи (таблиця від Gemini)
TOP_COLS = ["Місяць", "Соцмережа", "Місце", "Допис", "Посилання", "Дата", "Охоплення", "Реакції", "Коментарі", "Поширення", "Збереження"]
_COL_KEYS = {"місяць": "month", "соцмережа": "net", "мережа": "net", "місце": "rank", "допис": "title", "назва": "title",
             "посилання": "url", "лінк": "url", "дата": "date", "охоплення": "views", "перегляди": "views",
             "реакції": "likes", "лайки": "likes", "коментарі": "comments", "поширення": "shares", "репости": "shares",
             "збереження": "saves"}


def _rows_from_text(text):
    """Таблиця, вставлена текстом: з Google Таблиць (табуляції), CSV (кома чи крапка з комою) або markdown (|)."""
    import csv
    import io
    lines = [ln for ln in (text or "").splitlines() if ln.strip() and not re.fullmatch(r"[\s|:\-+]+", ln)]
    if not lines:
        return []
    if "|" in lines[0]:
        return [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in lines]
    sep = "\t" if "\t" in lines[0] else (";" if lines[0].count(";") > lines[0].count(",") else ",")
    return [r for r in csv.reader(io.StringIO("\n".join(lines)), delimiter=sep)]


def rows_from_xlsx(data):
    import io
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    ws = wb.worksheets[0]
    return [["" if v is None else str(v) for v in r] for r in ws.iter_rows(values_only=True)]


def parse_top(rows, default_key):
    """[[клітинки]] з рядком заголовків -> {місяць «2026-11»: {МЕРЕЖА: [допис, …]}}."""
    if not rows:
        return {}
    head = [str(h).strip().lower() for h in rows[0]]
    idx = {}
    for i, h in enumerate(head):
        for word, key in _COL_KEYS.items():
            if h.startswith(word) and key not in idx:
                idx[key] = i
    if "net" not in idx or ("title" not in idx and "url" not in idx):
        return {}
    out = {}
    for r in rows[1:]:
        get = lambda k: (str(r[idx[k]]).strip() if k in idx and idx[k] < len(r) and r[idx[k]] is not None else "")
        net = get("net").translate(_LOOK).upper()
        if not net:
            continue
        m = re.search(r"(\d{1,2})[./-](20\d\d)|(20\d\d)[./-](\d{1,2})", get("month"))
        key = (f"{m.group(2)}-{int(m.group(1)):02d}" if m and m.group(1) else f"{m.group(3)}-{int(m.group(4)):02d}") if m else default_key
        if not get("title") and not get("url"):
            continue  # незаповнений рядок шаблону
        item = {"title": get("title")[:120], "url": get("url"), "date": get("date")[:16]}
        for k in ("rank", "views", "likes", "comments", "shares", "saves"):
            v = num(get(k)) if get(k) else None
            if v is not None:
                item[k] = v
        out.setdefault(key, {}).setdefault(net, []).append(item)
    for nets in out.values():
        for net, items in nets.items():
            items.sort(key=lambda x: (x.get("rank") or 999, -(x.get("views") or 0)))
            nets[net] = items[:10]
    return out


def top_block(items):
    """🔝 Згорнутий список найпопулярніших дописів мережі (5–10)."""
    if not items:
        return ""
    L = []
    for k, it in enumerate(items[:10], 1):
        title = esc(it.get("title") or "допис")
        t = f'<a href="{esc(it["url"])}">{title}</a>' if it.get("url", "").startswith("http") else title
        stats = [f"{e} {exact(it[k_])}" for k_, e in (("views", "👁"), ("likes", "❤️"), ("comments", "💬"), ("shares", "🔁"), ("saves", "🔖")) if it.get(k_) is not None]
        L.append(f"{k}. {t}" + (f" · {esc(it['date'])}" if it.get("date") else "") + ("\n    " + " · ".join(stats) if stats else ""))
    return "🔝 <b>Найпопулярніші дописи</b>\n<blockquote expandable>" + "\n".join(L) + "</blockquote>"
