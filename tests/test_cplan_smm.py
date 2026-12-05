import io

import openpyxl
from openpyxl.styles import PatternFill

from plugins.newsroom import contentplan as CP


def _book():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Листопад 2026"
    ws.append([2026]); ws.append(["листопад"])
    ws.append([None, 2, 3, 4, 5])
    ws.append([None, "День А - Валентин", None, None, None])
    ws.append(["smm", "Пост 1 - Олександр", None, "Пост 2 - Олександр", None])
    ws2 = wb.create_sheet("Грудень 2026")
    ws2.append([2026]); ws2.append(["грудень"])
    ws2.append([None, 7, 8, 9])
    ws2.append([None, "День Б - Лариса", None, None])
    ws2.append(["smm", None, None, "+"])
    ws2.cell(row=5, column=2).fill = PatternFill("solid", fgColor="FFFFC000")  # 7 грудня — день СММ позначено кольором
    buf = io.BytesIO(); wb.save(buf)
    return buf.getvalue()


def test_marked_smm_days_get_standing_assignee():
    plan = CP.parse(_book())
    CP.fill_authors(plan)
    d7 = [i for i in plan.get("2026-12-07", []) if i["where"] == "Соцмережі"]
    d9 = [i for i in plan.get("2026-12-09", []) if i["where"] == "Соцмережі"]
    assert d7 and d7[0]["author"] == "Олександр" and d7[0].get("author_auto"), plan.get("2026-12-07")
    assert d9 and d9[0]["author"] == "Олександр"
    assert not [i for i in plan.get("2026-12-08", []) if i["where"] == "Соцмережі"]  # не позначено — не завдання
