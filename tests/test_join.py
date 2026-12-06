import time
from plugins.media import Plugin


def _p():
    p = Plugin.__new__(Plugin)
    p.cb = lambda *a: ":".join(str(x) for x in a)
    return p


def test_recent_join_row_and_views():
    p = _p()
    assert p.join_row(1) == []
    p.recent_add(1, file_id="a", name="один")
    p.recent_add(1, job="tok", name="два")
    assert "Склеїти останні 2" in p.join_row(1)[0][0][0]
    t, rows = p.join_screen(1)
    labels = [b[0] for r in rows for b in r]
    assert "🌫 З переходами" in labels and "🔀 Порядок і обрізка" in labels
    assert p.is_view(["mt"]) and not p.is_view(["mt", "join", "seq"]) and not p.is_view(["jn", "fade"]) and p.is_view(["mt", "ord"])


def test_trim_parsing_keep_and_cut():
    p = _p()
    st = {"files": [{"kind": "video", "path": "/x.mp4", "name": "v", "dur": 60.0}]}
    p.mt_state = lambda c: st
    runs = []
    p.mt_run = lambda chat, coro, label: (runs.append(coro.cr_frame.f_locals["keep"]), coro.close())
    p.ask = lambda *a: None
    p.mt_order_screen = lambda c, n="": ("t", [])
    seen = []
    orig = Plugin.mt_trim

    async def fake(self, chat, idx, keep):
        seen.append(keep)
    Plugin.mt_trim = fake
    try:
        p.mt_trim_text(1, 0, "без 0:10-0:15, 0:40-0:45")
        p.mt_trim_text(1, 0, "0:05-0:20")
    finally:
        Plugin.mt_trim = orig
    assert runs == [[(0.0, 10.0), (15.0, 40.0), (45.0, 60.0)], [(5.0, 20.0)]]


def test_join_takes_older_downloaded_posts(tmp_path):
    """06.12: 4 скачані дописи — бралось 0, бо в self.jobs живе лише останній. Тепер допис тримається в списку."""
    import asyncio
    from types import SimpleNamespace
    from plugins.media import maker
    p = _p()
    p.jobs = {}
    p.mt_state = lambda chat, _s={}: _s.setdefault(chat, {})
    got, sent = [], []

    async def src(job, work):
        f = work / "v.mp4"
        f.write_bytes(b"x")
        got.append(job.token)
        return f, None

    async def probe(path):
        return (5.0, True, True)

    async def joined(chat, how):
        sent.append(how)
    p._studio_src, p.mt_join = src, joined
    p.host = SimpleNamespace(notify=lambda *a, **k: asyncio.sleep(0))
    for t in ("a", "b", "c"):
        p.recent_add(1, job=t, jobref=SimpleNamespace(token=t), name=t)
    old = maker._probe
    maker._probe = probe
    try:
        asyncio.run(p.join_recent(1, "seq"))
    finally:
        maker._probe = old
    assert got == ["a", "b", "c"] and sent == ["seq"]


def test_old_post_buttons_still_work(tmp_path):
    """06.12: кнопки під давно скачаним файлом (лого, монтаж…) — саме щодо нього, і після перезапуску бота."""
    from types import SimpleNamespace
    from plugins.media import _Jobs, Job
    p = _p()
    p.jobs = _Jobs()
    old, new = Job("aaa", "u1", []), Job("bbb", "u2", [])
    p.jobs[1] = old
    p.jobs[1] = new
    assert p.job_by(1, "aaa") is old and p.job_by(1, "bbb") is new
    assert p.job_by(2, "aaa") is None  # чужий чат — ні
    p.jobs.save(tmp_path / "j.pkl")
    again = _Jobs()
    again.load(tmp_path / "j.pkl")
    assert again.find(1, "aaa").url == "u1"
    _ = SimpleNamespace


def test_mem_warning_only_for_big(monkeypatch):
    """06.12: на Free (0,5 ГБ) попереджаємо лише про справді великі відео; без межі пам'яті — мовчимо."""
    import asyncio
    from plugins.media import maker
    sizes = {}

    async def wh(p):
        return sizes[p]
    monkeypatch.setattr(maker, "_wh", wh)
    monkeypatch.setattr(maker, "_mem_room", lambda: (512 << 20, 220 << 20))
    sizes.update(a=(1080, 1920), b=(3840, 2160), c=(1920, 1080), d=(1920, 1080), e=(1920, 1080))
    assert asyncio.run(maker.mem_warning(["a"], (1080, 1920))) == ""  # звичайне вертикальне відео
    assert "3840×2160" in asyncio.run(maker.mem_warning(["b"], (1080, 1920)))  # 4K
    assert asyncio.run(maker.mem_warning(["c", "d", "e", "a"], (1920, 1080), 4))  # сітка з чотирьох Full HD
    monkeypatch.setattr(maker, "_mem_room", lambda: None)
    assert asyncio.run(maker.mem_warning(["b"], (1080, 1920))) == ""


def test_risky_sites_need_confirm():
    """06.12: Росія, Білорусь, Китай, Іран — перед кожним завантаженням питаємо; після «▶️ Продовжити» — качаємо."""
    import asyncio
    from plugins.media import media as M
    from plugins.media.common import URLRisk, URLDenied
    assert M.risk_country("vk.com") == "🇷🇺 Росія" and M.risk_country("www.bilibili.com") == "🇨🇳 Китай"
    assert M.risk_country("aparat.com") == "🇮🇷 Іран" and M.risk_country("news.tut.by") == "🇧🇾 Білорусь"
    assert M.risk_country("youtube.com") == "" and M.risk_country("yandex.kz") == "🇷🇺 Росія"
    M.RU_DL["on"] = True
    try:
        asyncio.run(M.check_url("https://rutube.ru/video/1/"))
        raise AssertionError("має спитати")
    except URLRisk as e:
        assert "Росія" in e.country
    M.RU_DL["on"] = False
    try:
        asyncio.run(M.check_url("https://rutube.ru/video/1/"))
        raise AssertionError("вимкнено — відмова")
    except URLRisk:
        raise AssertionError("вимкнено — не питати, а відмовити")
    except URLDenied:
        pass
    M.RU_DL["on"] = True
