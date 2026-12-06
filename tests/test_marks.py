from plugins.media import marks as MK

CAP = ('Текст допису\n\n👤 <a href="https://x">maybe.artemii</a> · без локації · Threads · <a href="u">🔗 Допис</a>\n'
       '🎵 Відео без музики\n⚠️ Увага: російська мова\n📍 Kremenchuk')


def test_patch_all_marks():
    c = MK.patch_risks(CAP, set())
    assert "⚠️" not in c
    c = MK.patch_risks(c, {"ru"})
    assert "російська мова" in c
    c = MK.patch_music(c, "Океан Ельзи — Обійми")
    assert "🎵 Океан Ельзи — Обійми (вказано вручну)" in c and "Відео без музики" not in c
    c = MK.patch_place(c, "Кременчук")
    assert "📍 Кременчук" in c and "Kremenchuk" not in c
    c = MK.patch_country(c, "🇺🇦 Україна")
    assert 'maybe.artemii</a> 🇺🇦 Україна · Threads' in c and "без локації" not in c
    c = MK.patch_country(c, "")
    assert 'maybe.artemii</a> · без локації · Threads' in c
