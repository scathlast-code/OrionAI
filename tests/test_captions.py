import io

from PIL import Image

from plugins.media import captions as C


def _img(w, h):
    b = io.BytesIO()
    Image.new("RGB", (w, h), (90, 90, 90)).save(b, "JPEG")
    return b.getvalue()


def test_layer_any_size_and_fields():
    cfg = {"head": "Канадець знайшов\nгавкаючого котика", "loc": "Ванкувер", "who": "Sean Butler"}
    for w, h in ((1080, 1920), (1170, 1540), (1920, 1080), (800, 800)):
        lay = C.layer(w, h, cfg)
        assert lay.size == (w, h)
        assert lay.getbbox()  # щось намальовано
        out = Image.open(io.BytesIO(C.on_image(_img(w, h), cfg)))
        assert out.size == (w, h)


def test_headline_position_like_samples():
    lay = C.layer(1080, 1920, {"head": "Канадець знайшов гавкаючого котика", "logo": False})
    box = lay.getbbox()
    cy = (box[1] + box[3]) / 2
    assert abs(cy - 1920 * 0.73) < 60 and abs((box[0] + box[2]) / 2 - 540) < 30


def test_positions_sizes_colors():
    base = C.layer(1080, 1920, {"loc": "Київ", "logo": False}).getbbox()
    top = C.layer(1080, 1920, {"loc": "Київ", "logo": False, "pos": {"loc": "tr"}}).getbbox()
    assert top[0] > base[0] and top[1] < base[1]
    big = C.layer(1080, 1920, {"loc": "Київ", "logo": False, "size": {"loc": "xl"}}).getbbox()
    assert (big[2] - big[0]) > (base[2] - base[0])
    navy = C.layer(1080, 1920, {"loc": "Київ", "logo": False, "color": {"loc": "navy"}})
    assert navy.getpixel((base[0] + 5, (base[1] + base[3]) // 2))[:3] == C.COLORS["navy"][1]


def test_video_filter_duration():
    assert "lte(t,3)" in C.video_filter("3")
    assert "enable" not in C.video_filter("all")


def test_overlay_uses_no_ai():
    """Накладання написів і лого — звичайний редактор, без ШІ (правило редакції)."""
    from pathlib import Path
    import plugins.media.captions as cap, plugins.media.captions_ui as ui
    for m in (cap, ui):
        assert "ask_ai" not in Path(m.__file__).read_text("utf-8")


def test_textremove_parse_merge_delogo():
    from plugins.media import textremove as T
    ans = '{"texts":[{"box":[0.22,0.70,0.55,0.06],"text":"КАНАДЕЦЬ","kind":"title"},{"box":[0.18,0.28,0.24,0.03],"text":"📍 ВАНКУВЕР","kind":"location"}]}'
    hits = T.parse_texts(ans)
    assert len(hits) == 2
    times = T.sample_times(10)
    g = T.merge_hits({times[0]: hits, times[1]: hits, times[2]: hits}, times, 10)
    assert len(g) == 2 and g[0]["a"] == 0.0 and 2.5 <= g[0]["b"] <= 4
    vf = T.delogo_chain(g, 1080, 1920)
    assert vf.count("delogo=") == 2 and "between(t," in vf
    assert T.found_hints(g) == {"head": "КАНАДЕЦЬ", "loc": "ВАНКУВЕР"}
    assert set(T.field_boxes(g)) == {"head", "loc"}


def test_replace_in_old_place():
    box = (0.22, 0.70, 0.55, 0.06)
    lay = C.layer(1080, 1920, {"head": "Новий заголовок", "logo": False, "pos": {"head": "old"}, "boxes": {"head": box}})
    bb = lay.getbbox()
    assert bb and abs((bb[1] + bb[3]) / 2 - (box[1] + box[3] / 2) * 1920) < 40
    loc = C.layer(1080, 1920, {"loc": "Канада", "logo": False, "pos": {"loc": "old"}, "boxes": {"loc": (0.18, 0.28, 0.24, 0.03)}}).getbbox()
    assert abs(loc[0] - 0.18 * 1080) < 3 and abs(loc[1] - 0.28 * 1920) < 3
