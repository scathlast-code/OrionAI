import readpage


def test_page_saved_and_loaded(tmp_path):
    tok = readpage.save(tmp_path, "Заголовок\n\nПерший абзац https://greenpost.ua/x\n\nДругий <b>абзац</b>", "Заголовок", "Автор", "https://t.me/x/1")
    page = readpage.load(tmp_path, tok)
    assert "Lora" in page and "#277055" in page and "&lt;b&gt;" in page and '<a href="https://greenpost.ua/x">' in page
    assert readpage.load(tmp_path, "../etc/passwd") is None and readpage.load(tmp_path, "nonexistenttoken1") is None


def test_media_read_full_url(tmp_path):
    from plugins import Host
    from plugins.media import Plugin
    h = Host(data_dir=str(tmp_path), admins=lambda: [1], is_admin=lambda u: True)
    p = Plugin(h)
    assert p.read_full_url("текст") == ""  # немає публічної адреси — як раніше
    h.extra["public_base"] = lambda: "https://bot.example"
    u = p.read_full_url("довгий текст", "Тема", "Автор", "https://t.me/a/1")
    assert u.startswith("https://bot.example/app/t/") and readpage.load(p.dir, u.rsplit("/", 1)[1])
