import featuremap as F


def test_parse_ai_and_rules():
    items = [{"data": "m:nt", "label": "📝 Нотатки", "path": "Записник → Нотатки", "text": "нотатки", "st": F.stems("нотатки")},
             {"data": "m:pl:med", "label": "⬇️ Завантажити", "path": "Медійка → Завантажити", "text": "скачати відео", "st": F.stems("скачати відео")}]
    assert F.parse_ai('{"action":"open","items":["m:nt"]}', items) == ("open", items[0])
    act, x = F.parse_ai('ось: {"action":"offer","items":["m:pl:med","m:zzz"]}', items)
    assert act == "offer" and x == [items[1]]
    assert F.parse_ai('{"action":"none","items":[]}', items) == ("none", None)
    assert F.parse_ai("не JSON", items) == (None, None)
    assert F.EXEC_RE.match("відкрий нотатки") and F.WISH_RE.search("хочу скачати відео") and not F.WISH_RE.search("привіт, як справи?")
    assert "відео" in F.stems("відос")
