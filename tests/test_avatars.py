import asyncio
import io


def _png(color=(200, 50, 50), size=(300, 200)):
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", size, color).save(b, "PNG")
    return b.getvalue()


def test_square_and_ring():
    from PIL import Image
    from plugins.media.avatars import ring, square_pad
    sq = square_pad(_png(), 400)
    im = Image.open(io.BytesIO(sq))
    assert im.size == (400, 400) and im.getpixel((2, 2)) == (255, 255, 255)
    r = Image.open(io.BytesIO(ring(sq))).convert("RGB")
    assert r.getpixel((200, 15)) == (39, 112, 85)  # кільце кольору бренду згори


def test_avatar_menu(tmp_path):
    from plugins import Host
    from plugins.media import Plugin
    p = Plugin(Host(data_dir=str(tmp_path), admins=lambda: [1], is_admin=lambda u: True))
    t, rows = p.av_screen(1)
    labels = [b[0] for r in rows for b in r]
    for want in ("● 🌿 Звичайна", "🎄 Новорічна", "📤 Своє фото", "🎨 Згенерувати нову", "✍️ Текст і лого на аватарку",
                 "📦 Аватарки для всіх мереж", "🎨 Аватарку в Canva", "🖼 Обкладинки"):
        assert want in labels, labels
    t, rows = p.home(1)
    labels = [b[0] for r in rows for b in r]
    assert "✂️ Монтаж" not in labels and "👤 Аватарки" not in labels and "🖼 Обкладинки" not in labels
    t, rows = p.mt_screen(1)
    assert not any("Відео з фото" in b[0] for r in rows for b in r)
    t, rows = p.cov_screen(1)
    labels = [b[0] for r in rows for b in r]
    assert "🎨 Згенерувати фон" in labels and "🎨 Перенести в Canva" in labels
    _x, (t, _r) = asyncio.run(p.route(None, None, 1, ["brand"]))
    assert "Аватарки" in t
    assert p.av_image(1)[:4] == b"\x89PNG"
