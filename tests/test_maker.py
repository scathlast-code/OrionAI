import io

from PIL import Image

from plugins.media.maker import COVERS, make_avatar, make_cover


def _bg():
    b = io.BytesIO()
    Image.new("RGB", (1200, 800), (30, 90, 40)).save(b, "JPEG")
    return b.getvalue()


def test_avatar_sizes():
    for variant in ("base", "ny"):
        assert Image.open(io.BytesIO(make_avatar(variant, 400))).size == (400, 400)


def test_cover_sizes_safe_default_and_toggles():
    for k, c in COVERS.items():
        img, warn = make_cover(k, _bg(), {"text": "Земля щедра до дбайливих людей", "pos": {}, "plate": 1, "txt": 1, "logo": 1})
        assert Image.open(io.BytesIO(img)).size == c["size"]
        assert warn is False  # типове місце — не під аватаркою й кнопками
    img, _w = make_cover("x", _bg(), {"text": "", "pos": {"x": ("c", "m")}, "plate": 0, "txt": 0, "logo": 0})
    assert Image.open(io.BytesIO(img)).size == (1500, 500)


def test_collage_and_time():
    from plugins.media.maker import LAYOUTS, make_collage, parse_time
    for k in LAYOUTS:
        im = Image.open(io.BytesIO(make_collage([_bg()] * 9, k)))
        assert im.size[0] > 1000
    assert parse_time("1:05") == 65 and parse_time("0:01:05.5") == 65.5 and parse_time("x") is None


def test_dub_langs_have_voices():
    from plugins.media.maker import DUB_LANGS, LANG_NAMES
    assert set(DUB_LANGS) == set(LANG_NAMES) and all("Neural" in v[1] for v in DUB_LANGS.values())
