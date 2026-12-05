from plugins.media.captions_ui import parse_windows


def test_parse_windows():
    assert parse_windows("0:03–0:10, 20-31") == [(3.0, 10.0), (20.0, 31.0)]
    assert parse_windows("1:05.5-1:10") == [(65.5, 70.0)]
    assert parse_windows("щось") == []


def test_removal_groups_respect_windows(tmp_path):
    from plugins import Host
    from plugins.media import Plugin
    p = Plugin(Host(data_dir=str(tmp_path), admins=lambda: [1], is_admin=lambda u: True))
    g1 = {"box": [0.1, 0.1, 0.3, 0.1], "text": "A", "kind": "title", "a": 0.0, "b": 30.0}
    g2 = {"box": [0.1, 0.8, 0.3, 0.1], "text": "B", "kind": "caption", "a": 5.0, "b": 9.0}
    p.cap_draft = lambda chat: {"found": [g1, g2]}
    p.found_state = lambda chat: [(0, g1, "del"), (1, g2, "del")]
    assert [(g["a"], g["b"]) for g in p.removal_groups(1)] == [(0.0, 30.0), (5.0, 9.0)]
    g1["wins"] = [(3.0, 10.0), (20.0, 25.0)]
    g2["wins"] = []  # «ніколи» — не прибирати
    assert [(g["a"], g["b"]) for g in p.removal_groups(1)] == [(3.0, 10.0), (20.0, 25.0)]
