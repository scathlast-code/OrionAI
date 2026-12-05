"""🗓 Контент-план редакції (таблиця Google / .xlsx у Google Диску) — лише ЧИТАННЯ: ШІ нічого в нього не пише.

Формат — календар: аркуш на місяць (рядок 1 — рік, рядок 2 — місяць), далі тижні: рядок із числами дат (пн…нд),
під ним — теми дня («Назва - Автор», кілька в клітинці через новий рядок), рядки «Сайт» і «smm» — що й де публікуємо."""
from __future__ import annotations

import datetime as dt
import io
import re

# Назви місяців різними мовами (за початком слова): українська, англійська, польська, німецька, французька, іспанська, італійська.
MONTHS = {"січ": 1, "лют": 2, "бер": 3, "квіт": 4, "трав": 5, "черв": 6, "лип": 7, "серп": 8, "верес": 9, "жовт": 10, "листоп": 11, "груд": 12,
          "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
          "sty": 1, "lut": 2, "marz": 3, "kwi": 4, "maj": 5, "czer": 6, "lip": 7, "sier": 8, "wrz": 9, "paź": 10, "paz": 10, "lis": 11, "gru": 12,
          "jän": 1, "mär": 3, "mai": 5, "okt": 10, "dez": 12, "janv": 1, "févr": 2, "fevr": 2, "mars": 3, "avr": 4, "juin": 6, "juil": 7,
          "août": 8, "aout": 8, "déc": 12, "ene": 1, "abr": 4, "ago": 8, "dic": 12, "gen": 1, "giu": 6, "lug": 7, "ott": 10}
WEEKDAYS = {"пн": 0, "вт": 1, "ср": 2, "чт": 3, "пт": 4, "сб": 5, "нд": 6, "mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
WHERE = {"сайт": "Сайт", "блог": "Блог", "blog": "Блог", "smm": "Соцмережі", "смм": "Соцмережі", "соцмереж": "Соцмережі",
         "соц. мереж": "Соцмережі", "social": "Соцмережі"}


def file_id(url):
    m = re.search(r"/d/([\w-]{20,})", url or "") or re.search(r"[?&]id=([\w-]{20,})", url or "")
    return m.group(1) if m else ""


def download_urls(url):
    fid = file_id(url)
    return [f"https://docs.google.com/spreadsheets/d/{fid}/export?format=xlsx",
            f"https://drive.google.com/uc?export=download&id={fid}"] if fid else []


def _month_of(text):
    t = str(text or "").strip().lower()
    for k, v in sorted(MONTHS.items(), key=lambda kv: -len(kv[0])):  # довші ключі першими («marz» раніше за «mar»)
        if t.startswith(k):
            return v
    return None


def _infer_year(rows, month, taken=()):
    """Року ніде немає — шукаємо рік, у якому числа першого тижня припадають на ті самі дні тижня, що в таблиці."""
    wd_col = {}
    for r in rows[:8]:
        for i, c in enumerate(r):
            k = str(c or "").strip().lower()[:3]
            if k in WEEKDAYS or k[:2] in WEEKDAYS:
                wd_col[i] = WEEKDAYS.get(k, WEEKDAYS.get(k[:2]))
    for r in rows:
        nums = [(i, int(c)) for i, c in enumerate(r) if isinstance(c, (int, float)) and 1 <= int(c) <= 31]
        if nums and len(nums) >= len([c for c in r if c not in (None, "")]) - 1:  # рядок дат тижня
            i, d = next(((i, d) for i, d in nums if d <= 28), nums[0])
            want = wd_col.get(i, i % 7)
            now = dt.date.today().year
            for y in sorted(range(now - 6, now + 2), key=lambda y: (y in taken, abs(y - now))):
                try:
                    if dt.date(y, month, d).weekday() == want:
                        return y
                except ValueError:
                    continue
            return None
    return None


def _split(cell):
    """Клітинка → [(назва, автор)]: «Всесвітній день медузи - Валентин»; кілька тем — через новий рядок."""
    out = []
    for line in re.split(r"[\n\r]+", str(cell or "")):
        line = line.strip(" •·-—\t")
        if len(line) < 3:
            continue
        m = re.match(r"^(.*\S)\s+[-–—]\s+([А-ЯІЇЄҐ][а-яіїєґ'’]+(?:\s+[А-ЯІЇЄҐ][а-яіїєґ'’]+)?)$", line)
        out.append((m.group(1), m.group(2)) if m else (line, ""))
    return out


MARK_TITLE = {"Соцмережі": "день СММ", "Сайт": "день сайту", "Блог": "день блогу"}
NAME_RE = re.compile(r"[А-ЯІЇЄҐ][а-яіїєґ'’]+(?:\s+[А-ЯІЇЄҐ][а-яіїєґ'’]+)?")


def marked(cell):
    """Клітинка залита кольором (не білим) — так у плані позначають дні для СММ, сайту чи блогу."""
    try:
        f = cell.fill
        if not f or f.fill_type in (None, "none"):
            return False
        col = f.fgColor
        kind = getattr(col, "type", "rgb")
        if kind == "rgb":
            rgb = str(col.rgb or "").upper()
            return bool(rgb) and not rgb.endswith("FFFFFF") and rgb != "00000000"
        if kind == "indexed":
            return getattr(col, "indexed", 64) not in (64, 9, 1)  # 64 — «авто», 9/1 — білий
        return kind == "theme" and getattr(col, "theme", 0) not in (0,)  # тема 0 — фон (білий)
    except Exception:  # noqa: BLE001
        return False


def fill_authors(plan, share=0.7, least=2):
    """Постійні призначення: якщо в рядку «СММ» (сайт, блог) майже завжди одна людина — на позначені дні без імені
    (і в місяцях, де ім'я не вписане) ставимо її, з позначкою author_auto. → скільки підставлено."""
    from collections import Counter
    per = {}
    for items in plan.values():
        for i in items:
            if i.get("where") and i.get("author") and not i.get("author_auto"):
                per.setdefault(i["where"], Counter())[i["author"]] += 1
    lead = {}
    for w, cnt in per.items():
        who, n = cnt.most_common(1)[0]
        if n >= least and n >= share * sum(cnt.values()):
            lead[w] = who
    k = 0
    for items in plan.values():
        for i in items:
            if i.get("where") in lead and not i.get("author"):
                i["author"], i["author_auto"] = lead[i["where"]], True
                k += 1
    return k


def _lines(cell):
    """Ті самі рядки клітинки, що бере _split, — дослівно (щоб правка замінила саме їх)."""
    return [ln for ln in (x.strip() for x in re.split(r"[\n\r]+", str(cell or ""))) if len(ln.strip(" •·-—\t")) >= 3]


def replace_line(cell, orig, new):
    """Клітинка з кількома темами: замінити одну (new=None — прибрати)."""
    out, done = [], False
    for ln in re.split(r"\r?\n", str(cell or "")):
        if not done and ln.strip() == orig:
            done = True
            if new:
                out.append(new)
            continue
        out.append(ln)
    return "\n".join(x for x in out if x.strip()), done


DAY_TXT_RE = re.compile(r"\s*(\d{1,2})(?:\s*[./]\s*(\d{1,2})(?:\s*[./]\s*\d{2,4})?|\s+([^\W\d_]{3,})\.?)?\s*$")


def day_of(c, month=None):
    """Число дня з клітинки рядка дат: 16, «16», дата Excel, «16.12», «16 грудня». Інакше None.
    Дата з іншим місяцем теж є числом дня (останній тиждень, що заходить на наступний місяць)."""
    if isinstance(c, bool):
        return None
    if isinstance(c, (dt.datetime, dt.date)):
        return c.day
    if isinstance(c, (int, float)):
        return int(c) if 1 <= int(c) <= 31 and float(c).is_integer() else None
    if isinstance(c, str):
        m = DAY_TXT_RE.fullmatch(c)
        if not m or not 1 <= int(m.group(1)) <= 31:
            return None
        if m.group(3) and _month_of(m.group(3)) is None:
            return None  # «16 тем» — не дата
        if m.group(2) and not 1 <= int(m.group(2)) <= 12:
            return None
        return int(m.group(1))
    return None


def col_letter(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def parse(data: bytes, report: list | None = None, cells: dict | None = None):
    """→ {"YYYY-MM-DD": [{"title", "author", "where"}]} з усіх аркушів-місяців. report — сюди підсумок по кожному аркушу."""
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    plan = {}
    for ws in wb.worksheets:
        crow = [list(r) for r in ws.iter_rows()]
        rows = [[getattr(c, "value", None) for c in r] for r in crow]
        year = month = None
        for r in rows[:6]:  # рік і місяць — у перших рядках (або в назві аркуша)
            for c in r:
                if isinstance(c, (int, float)) and 2000 < int(c) < 2100:
                    year = year or int(c)
                elif isinstance(c, str):
                    if re.fullmatch(r"\s*20\d\d\s*", c):
                        year = year or int(c)
                    month = month or _month_of(c)
        title_m = _month_of(ws.title)
        month = month or title_m
        ym = re.search(r"20\d\d", ws.title or "")
        year = year or (int(ym.group(0)) if ym else None)
        if month and not year:
            taken = {int(k[:4]) for k in plan if int(k[5:7]) == month}
            year = _infer_year(rows, month, taken)
        if not (year and month):
            if report is not None:
                report.append(f"{ws.title}: не знайшов рік/місяць — пропущено")
            continue
        before = {k: len(v) for k, v in plan.items()}
        cols = {}  # колонка → дата поточного тижня
        prev_day = 0
        date_row = -1
        for ri, r in enumerate(rows):
            nums = {i: d for i, d in ((i, day_of(c)) for i, c in enumerate(r)) if d}  # числа, дати Excel, «16.12», «16 грудня»
            filled = [c for c in r if c not in (None, "")]
            if nums and len(nums) >= max(1, len(filled) - 1):  # рядок дат тижня
                cols = {}
                date_row = ri
                for i, d in sorted(nums.items()):
                    m_ = month
                    if d < 8 and prev_day > 20:  # дні наступного місяця в останньому тижні
                        m_ = month % 12 + 1
                    elif d > 20 and not cols and prev_day == 0 and d > 24:  # дні попереднього місяця в першому тижні
                        m_ = (month - 2) % 12 + 1
                    y_ = year + (1 if m_ < month and month == 12 else 0) - (1 if m_ > month and month == 1 else 0)
                    try:
                        cols[i] = dt.date(y_, m_, d)
                    except ValueError:
                        continue
                    if m_ == month:
                        prev_day = d
                continue
            if not cols:
                continue
            label = str(r[0] or "").strip().lower() if r else ""
            where = next((v for k, v in WHERE.items() if label.startswith(k)), "")
            row_who = ""  # «smm Олександр» у назві рядка — виконавець усіх позначених днів цього рядка
            if where and 0 not in cols:
                rest_ = re.sub(r"(?i)^\s*(?:сайт|блог|blog|smm|смм|соц\.?\s*мереж\w*|social\w*)\s*[-–—:()]*\s*", "", str(r[0] or "")).strip(" ()")
                if NAME_RE.fullmatch(rest_ or ""):
                    row_who = rest_
            if cells is not None:  # 📍 де в таблиці клітинка кожного дня — щоб людина могла правити план із бота
                slot = "topics" if ri == date_row + 1 else {"Сайт": "site", "Блог": "blog", "Соцмережі": "smm"}.get(where, "")
                if slot:
                    for i, day0 in cols.items():
                        if abs((day0.year * 12 + day0.month) - (year * 12 + month)) <= 0 and not (slot == "topics" and where):
                            cells.setdefault(day0.isoformat(), {})[slot] = [ws.title, ri + 1, i + 1]
            for i, c in enumerate(r):
                if i not in cols:
                    continue
                if where and (c in (None, "") or len(str(c).strip()) < 3):  # 🎨 день позначено кольором чи коротким знаком («+») — завдання рядка без теми
                    cell_ = crow[ri][i] if i < len(crow[ri]) else None
                    if (c not in (None, "") and str(c).strip()) or marked(cell_):
                        day = cols[i]
                        if abs((day.year * 12 + day.month) - (year * 12 + month)) <= 1:
                            plan.setdefault(day.isoformat(), []).append({"title": MARK_TITLE.get(where, where), "author": row_who, "where": where, "mark": True,
                                                                         "cell": [ws.title, ri + 1, i + 1], "orig": str(c or "")})
                    continue
                txt = str(c)
                if i == 0 and where:
                    txt = re.sub(r"(?i)^\s*(?:сайт|блог|blog|smm|смм|соцмереж\w*)\s*", "", txt)
                for (title, author), orig in zip(_split(txt), _lines(txt)):
                    if title.lower() in WHERE:
                        continue
                    day = cols[i]
                    if abs((day.year * 12 + day.month) - (year * 12 + month)) > 1:  # дата далеко від місяця аркуша — помилка розбору
                        continue
                    plan.setdefault(day.isoformat(), []).append({"title": title, "author": author or (row_who if where else ""), "where": where,
                                                                 "cell": [ws.title, ri + 1, i + 1], "orig": orig})
        if report is not None:
            got = {k: len(v) - before.get(k, 0) for k, v in plan.items() if len(v) > before.get(k, 0)}
            ks = sorted(got)
            report.append(f"{ws.title}: {month:02d}.{year} · днів {len(ks)}, тем {sum(got.values())}"
                          + (f" ({ks[0][8:]}.{ks[0][5:7]}–{ks[-1][8:]}.{ks[-1][5:7]}.{ks[-1][:4]})" if ks else ""))
    return plan
