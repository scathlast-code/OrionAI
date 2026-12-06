"""✏️ Ручні позначки під скачаним: ⚠️ російська мова, 🎵 музика, 📍 місце відео, 🌍 країна автора — правлять запис і підпис файлу."""
from __future__ import annotations

import html
import re

from . import related as R


def _set_line(cap, icon_rx, new_line):
    """Замінити перший рядок, що починається значком (або всі для 🎵), чи дописати новий у кінець; new_line="" — прибрати."""
    lines = (cap or "").split("\n")
    hit = [i for i, ln in enumerate(lines) if re.match(icon_rx, ln)]
    if hit:
        lines[hit[0]] = new_line
        for i in reversed(hit[1:]):
            del lines[i]
    elif new_line:
        lines.append(new_line)
    return "\n".join(ln for i, ln in enumerate(lines) if ln or i == 0 or lines[i - 1]).strip("\n")


def patch_risks(cap, risks, song=""):
    """⚠️ рядок небезпек — заново з поточного набору (📉 якість лишається своїм рядком)."""
    only = {k for k in risks if not k.startswith("q:")}
    line = html.escape(R._risks_only(only, song)) if only else ""
    return _set_line(cap, r"⚠️", line)


def patch_music(cap, name):
    """🎵 — назва пісні (вказано вручну), «без музики» або прибрати (name=None)."""
    if name is None:
        return _set_line(cap, r"🎵", "")
    return _set_line(cap, r"🎵", "🎵 " + (html.escape(name) if name else "Без музики") + " (вказано вручну)")


def patch_place(cap, place):
    return _set_line(cap, r"📍", ("📍 " + html.escape(place)) if place else "")


def patch_country(cap, country):
    """🌍 країна автора одразу після ніка в рядку «👤 …»."""
    def fix(m):
        return m.group(1) + ((" " + html.escape(country)) if country else " · без локації")
    out, n = re.subn(r"(👤 (?:<a [^>]*>[^<]*</a>|[^\n·<]+?))(?: [\U0001F1E6-\U0001F1FF]{2} [^\n·<]+| · без локації)?(?= ·|\n|$)", fix, cap or "", count=1)
    return out if n else cap
