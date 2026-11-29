import io

from PIL import Image, ImageChops

from plugins.media import captions as C


def _img(w, h, color=(90, 90, 90)):
    b = io.BytesIO()
    Image.new("RGB", (w, h), color).save(b, "JPEG")
    return b.getvalue()


CFG = {"head": "Канадець знайшов гавкаючого котика", "loc": "Ванкувер", "who": "sean_butler | Threads"}


def test_presets_exact_sizes_no_borders():
    """Кожен шаблон дає файл рівно свого розміру, без білих чи темних полів (кадр обрізано під розмір)."""
    src = _img(1600, 900, (200, 30, 30))
    for t in C.presets():
        out = Image.open(io.BytesIO(C.tpl_image(src, CFG, t))).convert("RGB")
        assert out.size == C.FORMATS[t["fmt"]][2]
        W, H = out.size
        for px in ((0, 0), (W - 1, 0), (0, H - 1), (W - 1, H - 1), (W // 2, 2), (2, H // 2)):
            r, g, b = out.getpixel(px)
            assert r > 150 and g < 90, (t["id"], px, (r, g, b))  # краї — сам кадр, не поля


def test_video_filter_crop_default():
    for t in C.presets():
        vf, size = C.tpl_video_filter(t, 1920, 1080, "3")
        assert size == C.FORMATS[t["fmt"]][2] and "crop=" in vf and "lte(t,3)" in vf and "pad=" not in vf
    assert "enable" not in C.tpl_video_filter(C.presets()[0], 1920, 1080, "all")[0]


def test_elements_layers_and_styles():
    base = {"head": "Тест", "els": [C.BX(0.5, 0.5, 0.5, 0.2, "navy"), C.T("head", y=0.5)]}
    front = C.layer(1080, 1920, base)
    back = C.layer(1080, 1920, {**base, "els": base["els"][::-1]})  # плашка поверх тексту — текст сховано
    assert ImageChops.difference(front.convert("RGB"), back.convert("RGB")).getbbox()
    assert back.getpixel((540, 960))[:3] == C.COLORS["navy"][1]
    t = C.layer(1080, 1920, {"loc": "Київ", "els": [C.T("loc", x=0.1, y=0.3, ax="l", bg="green", icon="pin")]}).getbbox()
    assert abs(t[0] - 108) <= 2
    big = C.layer(1080, 1920, {"loc": "Київ", "els": [C.T("loc", x=0.1, y=0.3, ax="l", bg="green", scale=2)]}).getbbox()
    assert big[2] - big[0] > t[2] - t[0]
    assert C.font(40, True).path.endswith("Lora-BoldItalic.ttf") and C.font(40).path.endswith("Lora-Bold.ttf")
    assert set(C.COLORS) == {"white", "light", "green", "navy"}


def test_emoji_arrows_logo_render():
    lay = C.layer(1080, 1080, {"els": [C.EM("😠", 0.5, 0.5, 2), C.AR(0.8, 0.8), C.LG(0.5, 0.2, 1, "color")]})
    assert lay.getbbox()
    e = lay.crop((480, 480, 600, 600)).convert("RGB")
    assert any(r > 180 and g < 120 for r, g, b in e.getdata())  # червоне обличчя емодзі


def test_logo_on_top_when_last():
    els = [C.T("head", y=0.5, bg="navy"), C.LG()]
    a = C.layer(1080, 1920, {"head": "ДУЖЕ ДОВГИЙ ЗАГОЛОВОК", "els": els})
    b = C.layer(1080, 1920, {"head": "ДУЖЕ ДОВГИЙ ЗАГОЛОВОК", "els": els[:1]})
    lw = int(1080 * 0.175)
    diff = ImageChops.difference(a.convert("RGB"), b.convert("RGB")).crop((540 - lw // 2, 930, 540 + lw // 2, 990)).getbbox()
    assert diff and diff[2] - diff[0] > lw * 0.8


def test_textremove_parse_merge_delogo():
    from plugins.media import textremove as T
    ans = ('{"texts":[{"box":[0.22,0.70,0.55,0.06],"text":"КАНАДЕЦЬ","kind":"title"},{"box":[0.18,0.28,0.24,0.03],"text":"📍 ВАНКУВЕР",'
           '"kind":"location"},{"box":[0.4,0.49,0.2,0.03],"text":"GreenPost","kind":"watermark"}]}')
    hits = T.parse_texts(ans)
    assert len(hits) == 2  # наше лого GreenPost не прибираємо
    times = T.sample_times(10)
    g = T.merge_hits({times[0]: hits, times[1]: hits, times[2]: hits}, times, 10)
    assert len(g) == 2 and g[0]["a"] == 0.0 and 2.5 <= g[0]["b"] <= 4
    vf = T.delogo_chain(g, 1080, 1920)
    assert vf.count("delogo=") == 2 and "between(t," in vf
    assert T.found_hints(g) == {"head": "КАНАДЕЦЬ", "loc": "ВАНКУВЕР"}


def test_replace_template_same_place():
    boxes = {"head": (0.22, 0.70, 0.55, 0.06), "loc": (0.18, 0.28, 0.24, 0.03)}
    t = C.replace_template(boxes, {"head": [255, 255, 255]}, {"loc": [134, 201, 142]})
    lay = C.layer(1080, 1920, C.tpl_cfg({"head": "Новий", "loc": "Канада", "orig_bg": {"loc": [134, 201, 142]}}, t))
    bb = lay.crop((0, 0, 1080, 800)).getbbox()
    assert abs(bb[0] - 0.18 * 1080) < 4
    assert lay.getpixel((int(0.18 * 1080) + 4, int(0.295 * 1920)))[:3] == (134, 201, 142)


def test_overlay_uses_no_ai():
    from pathlib import Path
    import plugins.media.captions as cap
    import plugins.media.captions_ui as ui
    assert "ask_ai" not in Path(cap.__file__).read_text("utf-8")
    assert "ask_ai" not in Path(ui.__file__).read_text("utf-8")


def test_ourlogo_parse_and_mask():
    from plugins.media import textremove as T
    assert T.parse_logo('{"box":[0.405,0.46,0.19,0.08]}') == (0.405, 0.46, 0.19, 0.08)
    assert T.parse_logo('{"box":null}') is None and T.parse_logo("немає") is None
    img = Image.new("RGB", (1170, 824), (120, 80, 60))
    lg = Image.open(C.BRAND / "logo_center.png").convert("RGBA").resize((205, 50))
    img.paste(lg, (482, 387), lg)
    m = T.logo_mask(img, (0.405, 0.46, 0.19, 0.08)).convert("L")
    bb = m.getbbox()
    assert bb and 470 <= bb[0] <= 500 and bb[2] <= 700  # маска — лише на лого, не на всьому кадрі


def test_existing_logo_kept_no_second():
    t = next(p for p in C.presets() if p["id"] == "p6")
    cfg = C.tpl_cfg({"head": "x", "has_logo": True}, t)
    assert not any(e["t"] == "logo" for e in cfg["els"]) and any(e["t"] == "text" for e in cfg["els"])
    assert any(e["t"] == "logo" for e in C.tpl_cfg({"head": "x"}, t)["els"])


def test_logo_width_from_editorial_templates():
    assert C.logo_width(1170, 1540) == 203 and C.logo_width(1080, 1920) == 245 and C.logo_width(1170, 824) == 195
    assert 180 <= C.logo_width(1080, 1080) <= 200
    assert C.logo_width(720, 1280) == int(245 * 720 / 1080)


def test_found_items_edit_delete_and_windows():
    groups = [{"box": (0.2, 0.7, 0.5, 0.06), "text": "СТАРИЙ", "kind": "title", "a": 0.0, "b": 3.2},
              {"box": (0.6, 0.1, 0.2, 0.02), "text": "AUTHOR", "kind": "author", "a": 1.0, "b": 5.0}]
    t = C.found_template(groups)
    assert [e.get("found") for e in t["els"]] == [0, 1] and t["els"][0]["upper"] is True
    empty = C.layer(1080, 1920, C.tpl_cfg({}, t))
    assert not empty.getbbox()  # незмінене не малюємо — лишається в кадрі як було
    t["els"][0].update(dirty=True, txt="Новий")
    cfg = C.tpl_cfg({}, t)
    assert C.windows(cfg) == [(0.0, 3.2)]
    vf, size, last = C.tpl_video_filter_multi({"fmt": "orig"}, 1080, 1920, C.windows(cfg))
    assert "between(t,0.0,3.2)" in vf and last == "o1"
    assert C.layer(1080, 1920, cfg, window=(0.0, 3.2)).getbbox()


def test_custom_canvas_no_fill():
    src = _img(1600, 900, (200, 30, 30))
    out = Image.open(io.BytesIO(C.tpl_image(src, {}, {"fmt": "custom", "size": [720, 900], "els": []}))).convert("RGB")
    assert out.size == (720, 900)
    for px in ((0, 0), (719, 899), (0, 899), (719, 0)):
        assert out.getpixel(px)[0] > 150
    assert set(C.FITS) == {"crop"}
