"""📖 «Читати повністю»: повний текст допису окремою гарною сторінкою на сервері бота (Lora, фірмові кольори).
Відкривається у вбудованому браузері Telegram, нікуди не переходячи з чату; живе 90 днів."""
from __future__ import annotations

import html
import re
import secrets
import time
from pathlib import Path

TTL = 90 * 86400
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{10,40}")
URL_RE = re.compile(r"https?://[^\s<>\"']+")


def _root(base_dir):
    d = Path(base_dir) / "texts"
    d.mkdir(parents=True, exist_ok=True)
    return d


def page_html(text, title="", who="", src=""):
    def para(p):
        e = html.escape(p)
        return URL_RE.sub(lambda m: f'<a href="{m.group(0)}">{m.group(0)}</a>', e).replace("\n", "<br>")
    body = "".join(f"<p>{para(p.strip())}</p>" for p in re.split(r"\n\s*\n", text or "") if p.strip())
    meta = " · ".join(x for x in (html.escape(who) if who else "", f'<a href="{html.escape(src)}">🔗 Допис</a>' if src else "") if x)
    head = html.escape(title or (text or "").strip().split("\n")[0][:90] or "Допис")
    return f"""<!DOCTYPE html><html lang="uk"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{head}</title>
<style>
@font-face{{font-family:Lora;src:url(/app/font/Lora-Regular.ttf)}}
@font-face{{font-family:Lora;font-weight:700;src:url(/app/font/Lora-Bold.ttf)}}
@font-face{{font-family:Lora;font-weight:700;font-style:italic;src:url(/app/font/Lora-BoldItalic.ttf)}}
:root{{--g:#277055;--l:#93D09B;--bg:#ffffff;--fg:#1d2a24}}
@media (prefers-color-scheme:dark){{:root{{--bg:#13201a;--fg:#e8f3ec}}}}
body{{margin:0;background:var(--bg);color:var(--fg);font:18px/1.6 Lora}}
main{{max-width:720px;margin:0 auto;padding:20px 18px 48px}}
h1{{font-size:1.25em;color:var(--g);margin:.2em 0 .4em}}
.meta{{font-style:italic;font-weight:700;opacity:.8;margin-bottom:1em;border-left:4px solid var(--l);padding-left:10px}}
a{{color:var(--g)}} p{{margin:0 0 1em}}
</style></head><body><main><h1>{head}</h1>{f'<div class="meta">{meta}</div>' if meta else ''}{body}</main></body></html>"""


def save(base_dir, text, title="", who="", src=""):
    """→ токен сторінки. Старі (понад 90 днів) прибираємо."""
    root = _root(base_dir)
    for f in root.glob("*.html"):
        try:
            if time.time() - f.stat().st_mtime > TTL:
                f.unlink()
        except OSError:
            pass
    tok = secrets.token_urlsafe(12)
    (root / f"{tok}.html").write_text(page_html(text, title, who, src), "utf-8")
    return tok


def load(base_dir, tok):
    if not TOKEN_RE.fullmatch(tok or ""):
        return None
    f = _root(base_dir) / f"{tok}.html"
    return f.read_text("utf-8") if f.is_file() else None
