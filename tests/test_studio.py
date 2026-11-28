from plugins.media import studio as S


def test_parse_box_and_delogo():
    box, what = S.parse_box('{"box":[0.8,0.02,0.15,0.06],"what":"логотип ТСН"}')
    assert box and what == "логотип ТСН"
    f = S.delogo_filter(box, 1080, 1920)
    assert f.startswith("delogo=x=") and "w=" in f
    assert S.parse_box('{"box":null}')[0] is None
    assert S.parse_box('{"box":[0,0,0.9,0.9]}')[0] is None  # завелике — не водяний знак


def test_parse_clips_and_shift():
    clips = S.parse_clips('{"clips":[{"start":5,"end":40,"title":"a"},{"start":50,"end":52},{"start":60,"end":200}]}', 150)
    assert clips[0] == (5.0, 40.0, "a") and len(clips) == 2 and clips[1][1] - clips[1][0] <= 60
    segs = [(0, 4, "x"), (6, 10, "y"), (38, 45, "z")]
    assert S.shift_segs(segs, 5, 40) == [(1, 5, "y"), (33, 35, "z")]


def test_logo_center_like_greenpost_samples():
    for W, H in ((1170, 1540), (1920, 1080), (1080, 1920), (800, 800), (1333, 777)):  # точно в центрі будь-якого кадру
        lw, x, y = S.logo_box(W, H)
        lh = int(lw * 291 / 1200)
        assert abs(x + lw / 2 - W / 2) <= 1 and abs(y + lh / 2 - H / 2) <= 1
    assert abs(S.logo_box(1170, 1540)[0] - 205) <= 4
    assert "enable='lte(t,3)'" in S.logo_filter(1170, 1540, True)
    assert "enable" not in S.logo_filter(1170, 1540)
    assert S.LOGO.is_file()


def test_logo_on_image_keeps_size():
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (1170, 1540), (10, 10, 10)).save(buf, "JPEG")
    out = Image.open(io.BytesIO(S.logo_on_image(buf.getvalue())))
    assert out.size == (1170, 1540)
    lw, x, y = S.logo_box(1170, 1540)
    box = out.convert("L").crop((x, y, x + lw, y + lw // 4))
    assert box.getextrema()[1] > 100  # лого справді в центрі
