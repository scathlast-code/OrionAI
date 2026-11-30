import zipfile

import filecheck as F


def test_archive_and_risks(tmp_path):
    z = tmp_path / "a.zip"
    with zipfile.ZipFile(z, "w") as zz:
        zz.writestr("readme.txt", "привіт світ")
        zz.writestr("invoice.pdf.exe", "MZ")
    kind, items, note = F.list_archive(z)
    assert kind == "ZIP" and len(items) == 2
    rs = F.risks(z, "a.zip")
    assert any("виконувані" in r for r in rs)
    assert any("Подвійне" in r for r in F.risks(tmp_path / "x.pdf.exe", "x.pdf.exe"))
    assert "привіт" in F.read_text(z)
    assert len(F.sha256(z)) == 64
