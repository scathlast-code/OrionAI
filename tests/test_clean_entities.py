import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_clean_entities():
    old = dict(os.environ)
    os.environ.setdefault("TELEGRAM_TOKEN", "1:x")
    try:
        import faketg; faketg.install()
        import bot
    finally:
        os.environ.clear(); os.environ.update(old)
    assert bot.clean_entities("1492&amp;nbsp;— Колумб") == "1492 — Колумб"
    assert bot.clean_entities("а&amp;mdash;б &amp;amp;nbsp;в") == "а—б  в"
    assert bot.clean_entities("x &amp;lt;b&amp;gt; y") == "x &lt;b&gt; y"
    assert bot.clean_entities("AT&amp;T") == "AT&amp;T"
