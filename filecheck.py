"""🛡 Перевірка файлів і архівів: що всередині, чи немає небезпечного, текст звідти.

- Архіви: ZIP (і DOCX/XLSX/APK усередині), TAR/GZ/BZ2/XZ — вбудовано; RAR і 7Z — через bsdtar/7z, якщо є в системі.
- Віруси й шпигунські програми: справжнього антивіруса в боті немає. Тому:
  1) VirusTotal за SHA-256 (якщо в Railway є VIRUSTOTAL_API_KEY) — перевірка десятками антивірусів без передачі самого файлу;
  2) власні ознаки ризику: виконувані файли, макроси в офісних документах, подвійні розширення, скрипти, APK з
     небезпечними дозволами, архіви-бомби, паролі на архіві. Чесно кажемо, що це не гарантія.
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import subprocess
import tarfile
import zipfile

EXEC_EXT = {".exe", ".scr", ".com", ".bat", ".cmd", ".msi", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".hta", ".lnk",
            ".jar", ".apk", ".dll", ".sys", ".reg", ".sh", ".dmg", ".pkg", ".app", ".iso", ".img", ".cpl", ".pif"}
MACRO_EXT = {".docm", ".xlsm", ".pptm", ".dotm", ".xltm"}
TEXT_EXT = {".txt", ".md", ".csv", ".json", ".xml", ".html", ".htm", ".log", ".ini", ".yaml", ".yml", ".srt", ".vtt"}
APK_DANGER = ("SEND_SMS", "READ_SMS", "RECEIVE_SMS", "READ_CONTACTS", "RECORD_AUDIO", "ACCESSIBILITY", "BIND_DEVICE_ADMIN",
              "READ_CALL_LOG", "PROCESS_OUTGOING_CALLS", "SYSTEM_ALERT_WINDOW", "REQUEST_INSTALL_PACKAGES", "CAMERA")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def list_archive(path):
    """-> (тип, [(ім'я, розмір)], примітка). Порожній список — не архів або не вдалося відкрити."""
    p = str(path)
    try:
        if zipfile.is_zipfile(p):
            with zipfile.ZipFile(p) as z:
                enc = any(i.flag_bits & 0x1 for i in z.infolist())
                return "ZIP", [(i.filename, i.file_size) for i in z.infolist() if not i.is_dir()], "🔒 з паролем" if enc else ""
        if tarfile.is_tarfile(p):
            with tarfile.open(p) as t:
                return "TAR", [(m.name, m.size) for m in t.getmembers() if m.isfile()], ""
    except Exception as exc:  # noqa: BLE001
        return "?", [], f"не вдалося відкрити: {type(exc).__name__}"
    tool = shutil.which("bsdtar") or shutil.which("7z")
    if tool and re.search(r"\.(rar|7z|cab|iso|xz|lzma|zst)$", p, re.I):
        try:
            args = [tool, "-tvf", p] if tool.endswith("bsdtar") else [tool, "l", "-ba", p]
            out = subprocess.run(args, capture_output=True, text=True, timeout=60).stdout
            items = []
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 5:
                    size = next((int(x) for x in parts if x.isdigit() and len(x) < 13), 0)
                    items.append((parts[-1], size))
            return os.path.splitext(p)[1][1:].upper(), items, ""
        except Exception as exc:  # noqa: BLE001
            return "?", [], f"не вдалося прочитати: {type(exc).__name__}"
    if re.search(r"\.(rar|7z)$", p, re.I):
        return "?", [], "RAR/7Z: потрібна програма bsdtar або 7z на сервері — її немає"
    return "", [], ""


def risks(path, name=""):
    """-> [рядки ризиків]. Порожньо — ознак небезпеки не знайдено (але це не гарантія)."""
    out = []
    name = name or os.path.basename(str(path))
    low = name.lower()
    ext = os.path.splitext(low)[1]
    if ext in EXEC_EXT:
        out.append(f"⚠️ Виконуваний файл ({ext}) — запускайте лише з перевіреного джерела")
    if re.search(r"\.(pdf|docx?|xlsx?|jpe?g|png|mp4|txt)\.(exe|scr|js|vbs|bat|cmd|lnk|hta)$", low):
        out.append("🚨 Подвійне розширення (маскування під документ чи фото) — типова ознака шкідливого файлу")
    if ext in MACRO_EXT:
        out.append("⚠️ Офісний файл з макросами — не вмикайте макроси, якщо не впевнені")
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                names = z.namelist()
                total = sum(i.file_size for i in z.infolist())
                packed = sum(i.compress_size for i in z.infolist()) or 1
                if total / packed > 100 and total > 500 * 1024 * 1024:
                    out.append("🚨 Архів-бомба: розпакований займе надто багато місця")
                if any(n.lower().endswith("vbaproject.bin") for n in names):
                    out.append("⚠️ Документ містить макроси (vbaProject.bin)")
                bad = [n for n in names if os.path.splitext(n.lower())[1] in EXEC_EXT]
                if bad:
                    out.append(f"⚠️ Усередині виконувані файли: {', '.join(bad[:5])}" + (" …" if len(bad) > 5 else ""))
                if any(i.flag_bits & 0x1 for i in z.infolist()):
                    out.append("ℹ️ Архів захищений паролем — уміст перевірити не можна (так часто ховають шкідливе)")
                if "AndroidManifest.xml" in names:
                    raw = z.read("AndroidManifest.xml")
                    txt = raw.decode("utf-16-le", "ignore") + raw.decode("latin-1", "ignore")
                    perms = sorted({p for p in APK_DANGER if p in txt})
                    if perms:
                        out.append("⚠️ Застосунок Android просить чутливі дозволи: " + ", ".join(perms)
                                   + " — так роблять і шпигунські програми")
    except Exception:  # noqa: BLE001
        pass
    return out


async def virustotal(path, key, client):
    """VirusTotal за хешем (сам файл не надсилається). -> (рядок результату, посилання) або (None, None)."""
    if not key:
        return None, None
    h = sha256(path)
    r = await client.get(f"https://www.virustotal.com/api/v3/files/{h}", headers={"x-apikey": key}, timeout=30)
    link = f"https://www.virustotal.com/gui/file/{h}"
    if r.status_code == 404:
        return "VirusTotal: цей файл там ще не перевіряли (невідомий файл — будьте обережні)", link
    if r.status_code != 200:
        return f"VirusTotal не відповів (HTTP {r.status_code})", link
    st = r.json().get("data", {}).get("attributes", {}).get("last_analysis_stats", {})
    bad, sus = st.get("malicious", 0), st.get("suspicious", 0)
    total = sum(v for v in st.values() if isinstance(v, int))
    verdict = "🚨 НЕБЕЗПЕЧНИЙ" if bad >= 3 else "⚠️ підозрілий" if bad or sus else "✅ чистий"
    return f"VirusTotal: {verdict} — шкідливим вважають {bad} з {total} антивірусів, підозрілим {sus}", link


def read_text(path, limit=6000):
    """Текст із файлу чи текстових файлів архіву (для переказу/перевірки)."""
    p = str(path)
    ext = os.path.splitext(p.lower())[1]
    try:
        if ext in TEXT_EXT:
            return open(p, encoding="utf-8", errors="replace").read()[:limit]
        if ext == ".docx":
            with zipfile.ZipFile(p) as z:
                xml = z.read("word/document.xml").decode("utf-8", "ignore")
            return re.sub(r"<[^>]+>", " ", re.sub(r"</w:p>", "\n", xml))[:limit]
        if zipfile.is_zipfile(p):
            parts = []
            with zipfile.ZipFile(p) as z:
                for i in z.infolist():
                    if os.path.splitext(i.filename.lower())[1] in TEXT_EXT and i.file_size < 2_000_000 and not i.flag_bits & 0x1:
                        parts.append(f"— {i.filename} —\n" + z.read(i).decode("utf-8", "replace"))
                    if sum(map(len, parts)) > limit:
                        break
            return "\n\n".join(parts)[:limit]
    except Exception:  # noqa: BLE001
        return ""
    return ""


def human_size(n):
    for u in ("Б", "КБ", "МБ", "ГБ"):
        if n < 1024:
            return f"{n:.0f} {u}"
        n /= 1024
    return f"{n:.1f} ТБ"
