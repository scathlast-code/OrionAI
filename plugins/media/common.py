import asyncio
import os
import re
import signal
from contextlib import suppress
from pathlib import Path

WEB_LIMIT = 2000 * 1024 * 1024  # до 2 ГБ: великі файли йдуть через MTProto (bigsend.py)
TELEGRAM_IN = 20_000_000
TELEGRAM_OUT = 50_000_000


class JobError(Exception):
    pass


class URLDenied(JobError):
    pass


class URLRisk(URLDenied):
    """⚠️ Ресурс Росії, Білорусі, Китаю чи Ірану — качаємо лише після «▶️ Продовжити» людини."""
    def __init__(self, country, host):
        super().__init__(f"Це ресурс: {country} ({host}). Завантажити — лише після вашого підтвердження.")
        self.country, self.host = country, host


def safe_name(value, default="файл"):
    name = str(value or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r'[\x00-\x1f\x7f<>:"/\\|?*]', "_", name).strip(" .")
    if not name:
        return default
    extension = Path(name).suffix
    stem = name[:-len(extension)] if extension else name
    stem = stem[:80].encode("utf-8")[:150].decode("utf-8", "ignore")
    return (stem.strip(" .") or default) + extension[:20]


import contextvars as _cv

# 📊 куди показувати прогрес обробки: async fn(частка 0–1, лишилось_с | None). Ставить дія бота (студія, шаблони, завантаження) —
# тоді кожен довгий ffmpeg сам повідомляє відсоток і скільки лишилось.
PROGRESS = _cv.ContextVar("orion_progress", default=None)


def _ff_needs_progress(args):
    if not args or Path(args[0]).name not in ("ffmpeg",) or "-progress" in args or "-i" not in args:
        return False
    if any(a in args for a in ("-frames:v", "-vframes")):
        return False
    return Path(args[-1]).suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp")


async def _probe_seconds(path):
    try:
        p = await asyncio.create_subprocess_exec("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path),
                                                 stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(p.communicate(), 20)
        return float(out.strip() or 0)
    except Exception:  # noqa: BLE001
        return 0.0


async def run(*args, cwd=None, timeout=90):
    args = tuple(map(str, args))
    sink = PROGRESS.get()
    if sink and _ff_needs_progress(args):
        src = args[args.index("-i") + 1]
        total = await _probe_seconds(src)
        tlim = next((float(args[i + 1]) for i, a in enumerate(args[:-1]) if a == "-t" and args[i + 1].replace(".", "", 1).isdigit()), 0)
        total = min(total, tlim) if tlim else total
        if total > 4:
            return await ff_progress(list(args), total, sink, timeout=timeout)
    env = {
        "PATH": os.environ.get("PATH", os.defpath),
        "HOME": str(cwd or "/tmp"),
        "PYTHONDONTWRITEBYTECODE": "1",
        "LANG": "C.UTF-8",
    }
    if args[0] == "rclone" and "RCLONE_CONFIG" in os.environ:
        env["RCLONE_CONFIG"] = os.environ["RCLONE_CONFIG"]
    process = await asyncio.create_subprocess_exec(
        *args, cwd=cwd, env=env, start_new_session=True,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout)
    except (asyncio.CancelledError, TimeoutError) as exc:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        await process.communicate()
        if isinstance(exc, asyncio.CancelledError):
            raise
        raise JobError(f"{args[0]} перевищив час обробки.") from None
    if process.returncode:
        lines = stderr.decode("utf-8", "replace").strip().splitlines()
        detail = lines[-1][:250] if lines else ""
        detail = re.sub(r"https?://\S+", "[посилання]", detail)
        raise JobError(f"{args[0]} · код {process.returncode}. {detail}".strip())
    return stdout.decode("utf-8", "replace")


async def run_stream(*args, on_line=None, cwd=None, timeout=90):
    """Як run(), але читає вивід по рядку (stderr злитий зі stdout) і віддає кожен рядок у on_line — для відсотків."""
    args = tuple(map(str, args))
    env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(cwd or "/tmp"),
           "PYTHONDONTWRITEBYTECODE": "1", "LANG": "C.UTF-8"}
    process = await asyncio.create_subprocess_exec(
        *args, cwd=cwd, env=env, start_new_session=True, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, limit=1 << 20)
    tail = []

    async def pump():
        while True:
            raw = await process.stdout.readline()
            if not raw:
                break
            line = raw.decode("utf-8", "replace").rstrip()
            if not line:
                continue
            tail.append(line)
            del tail[:-30]
            if on_line:
                try:
                    await on_line(line)
                except Exception:  # noqa: BLE001 — показ відсотків не повинен ламати завантаження
                    pass
        await process.wait()

    try:
        await asyncio.wait_for(pump(), timeout)
    except (asyncio.CancelledError, TimeoutError) as exc:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        with suppress(Exception):
            await process.wait()
        if isinstance(exc, asyncio.CancelledError):
            raise
        raise JobError(f"{args[0]} перевищив час обробки.") from None
    if process.returncode:
        errors = [l for l in tail if not l.startswith("ORP ")]
        detail = next((l for l in reversed(errors) if "ERROR" in l), errors[-1] if errors else "")[:250]
        detail = re.sub(r"https?://\S+", "[посилання]", detail)
        raise JobError(f"{args[0]} · код {process.returncode}. {detail}".strip())


async def ff_progress(args, total, on_pct=None, timeout=1800):
    """ffmpeg із живим прогресом: args — повна команда ffmpeg (останній — вихідний файл); total — тривалість джерела, с.
    on_pct(частка 0–1, лишилось_с) викликається не частіше ніж раз на 2 с."""
    import time as _t
    args = [str(a) for a in args]
    cmd = args[:-1] + ["-progress", "pipe:1", "-nostats", args[-1]]
    t0, last = _t.monotonic(), [0.0]

    async def line(ln):
        if not on_pct or not total or not ln.startswith(("out_time_us=", "out_time_ms=")):
            return
        try:
            done = int(ln.split("=", 1)[1]) / 1e6
        except ValueError:
            return
        frac = max(0.0, min(1.0, done / total))
        now = _t.monotonic()
        if now - last[0] < 2 and frac < 1:
            return
        last[0] = now
        el = now - t0
        await on_pct(frac, el / frac - el if frac > 0.02 else None)
    return await run_stream(*cmd, on_line=line, timeout=timeout)


def bar(frac, width=10):
    n = int(round(max(0.0, min(1.0, frac)) * width))
    return "▓" * n + "░" * (width - n)
