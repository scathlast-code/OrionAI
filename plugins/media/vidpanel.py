"""🎬 Панель для відео, яке людина сама скинула в бот: нічого не робимо автоматично — лише те, що людина обере.

  • 🗣 розшифрувати голос;
  • 🔤 субтитри: мовою відео або одразу в перекладі; де розмістити, яким шрифтом (Lora) і якого розміру → вшиті + .srt;
  • 🎵 музика з відео: Shazam слухає все відео шматками — кожна пісня окремо (з часом), для кожної: як звучить у відео
    чи лише музика без голосу й сторонніх звуків (ШІ розділяє доріжки); а також окремо всі доріжки: лише музика / голос і живий звук;
  • 🔊 увесь звук (MP3) · 🔇 без звуку · 🔁 інший формат (MP4, MOV, WEBM, MKV, GIF, MP3, M4A);
  • 🏷 лого GreenPost · ✍️ текст і лого (редактор написів).
"""
from __future__ import annotations

import asyncio
import logging
import re
import secrets
import tempfile
import time
from pathlib import Path

log = logging.getLogger("orion.plugins.media.vidpanel")

LANGS = [("orig", "🎙 Мовою відео"), ("uk", "🇺🇦 Українською"), ("en", "🇬🇧 English"), ("pl", "🇵🇱 Polski"),
         ("de", "🇩🇪 Deutsch"), ("fr", "🇫🇷 Français"), ("es", "🇪🇸 Español"), ("ru", "🟥 Російською")]
LANG_NAME = {"uk": "українську", "en": "англійську", "pl": "польську", "de": "німецьку", "fr": "французьку", "es": "іспанську", "ru": "російську"}
POS = {"b": ("⬇️ Знизу", 2, 60), "m": ("⏺ Посередині", 5, 0), "t": ("⬆️ Згори", 8, 60)}
FONTS = {"lb": ("Lora жирний", 1, 0), "l": ("Lora", 0, 0), "lbi": ("Lora жирний курсив", 1, 1)}
SIZES = {"s": ("Дрібний", 11), "m": ("Середній", 14), "l": ("Великий", 18)}
FORMATS = {"mp4": "🎬 MP4", "mov": "🍏 MOV", "webm": "🌐 WEBM", "mkv": "📦 MKV", "gif": "🎞 GIF", "mp3": "🎵 MP3", "m4a": "🎧 M4A"}
TTL = 2 * 86400


def sub_style(font="lb", size="m", pos="b"):
    """force_style для ffmpeg subtitles: шрифт Lora (з теки бренду), розмір, місце (ASS: 2 — низ, 5 — центр, 8 — верх)."""
    _n, bold, ital = FONTS.get(font, FONTS["lb"])
    _p, align, margin = POS.get(pos, POS["b"])
    return (f"FontName=Lora,Bold={bold},Italic={ital},FontSize={SIZES.get(size, SIZES['m'])[1]},PrimaryColour=&H00FFFFFF,"
            f"OutlineColour=&H00312A10,BackColour=&H80312A10,BorderStyle=3,Outline=1,Shadow=0,MarginV={margin},Alignment={align}")


def subs_filter(srt_path, font="lb", size="m", pos="b"):
    from plugins.newsroom.tools import BRAND
    p = str(srt_path).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    return f"subtitles='{p}':fontsdir='{BRAND}':force_style='{sub_style(font, size, pos)}'"


def parse_numbered(answer, n):
    """«3| текст» → {3: текст}; відсутні рядки — None (лишимо оригінал)."""
    out = {}
    for line in (answer or "").splitlines():
        m = re.match(r"\s*(\d+)\s*[|:.)]\s*(.*)", line)
        if m and 1 <= int(m.group(1)) <= n and m.group(2).strip():
            out[int(m.group(1))] = m.group(2).strip()
    return out


def mmss(sec):
    sec = int(sec or 0)
    return f"{sec // 60}:{sec % 60:02d}"


def ffmpeg_fmt_args(ext):
    """Аргументи ffmpeg для перетворення у формат (без -i й виходу)."""
    return {
        "mp4": ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart"],
        "mov": ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k"],
        "webm": ["-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-b:v", "0", "-crf", "33", "-c:a", "libopus", "-b:a", "128k"],
        "mkv": ["-c", "copy"],
        "gif": ["-vf", "fps=12,scale='min(480,iw)':-2:flags=lanczos,split[a][b];[a]palettegen[p];[b][p]paletteuse", "-an"],
        "mp3": ["-vn", "-c:a", "libmp3lame", "-q:a", "2"],
        "m4a": ["-vn", "-c:a", "aac", "-b:a", "192k"],
    }[ext]


class VidPanelUI:
    # ---------------------------------------------------------------- стан
    def _vids(self):
        d = self.__dict__.setdefault("_vidp", {})
        for k in [k for k, v in d.items() if time.time() - v["t"] > TTL]:
            d.pop(k, None)
        return d

    def vid_new(self, chat, file_id, name, size, mid):
        from .common import safe_name
        tok = secrets.token_hex(4)
        self._vids()[tok] = {"chat": chat, "file_id": file_id, "name": safe_name(name or "video.mp4"), "size": size or 0, "mid": mid,
                             "t": time.time(), "lang": "orig", "pos": "b", "font": "lb", "fsize": "m", "music": None}
        self.__dict__.setdefault("_capu", {})[tok] = (file_id, safe_name(name or "video.mp4"), size or 0, mid, "video")  # ✍️ той самий файл — у редактор написів
        return tok

    async def vid_panel(self, chat, file_id, name, size, mid):
        """Людина скинула відео — показуємо, що можна з ним зробити. Самі нічого не запускаємо."""
        tok = self.vid_new(chat, file_id, name, size, mid)
        self.recent_add(chat, file_id=file_id, name=name, size=size, mid=mid)  # 🔗 для «Склеїти останні»
        t, rows = self.vid_screen(tok)
        await self.host.notify(chat, t, rows)
        return tok

    # ---------------------------------------------------------------- екрани
    def vid_screen(self, tok):
        v = self._vids().get(tok)
        if not v:
            return "Відео застаріло — надішліть його ще раз.", [[("« Медіа", self.cb())]]
        c = lambda *p: self.cb("vp", tok, *p)  # noqa: E731
        text = ("🎬 <b>Що зробити з цим відео?</b>\nСамостійно бот нічого не запускає — оберіть дію. "
                "Результат прийде окремим повідомленням, оригінал не зміниться.")
        rows = [[("🗣 Розшифрувати голос", c("stt")), ("🔤 Субтитри ▸", c("sub"))],
                [("🎵 Музика з відео ▸", c("mus")), ("🔊 Увесь звук", c("aud"))],
                [("🔇 Без звуку", c("mute")), ("🔁 Інший формат ▸", c("fmt"))],
                [("🏷 Лого GreenPost", c("logo")), ("⏱ " + self.logo_secs_label(v["chat"]), self.cb("stulogot", "vp", tok))],
                [("✍️ Текст і лого ▸", self.cb("capj", v["job"]) if v.get("job") else self.cb("capu", tok))]]
        if v.get("job"):  # 📥 скачане — ще й можливості студії
            j = v["job"]
            rows += [[("✂️ Короткі ролики", self.cb("stu", j, "clips")), ("🛡 Без музики й водяних знаків", self.cb("stu", j, "safe"))],
                     [("🧽 Прибрати чи замінити тексти", self.cb("capt", j))]]
        if v.get("mt"):
            rows.append([("« Монтаж", self.cb("mt"))])
        else:
            rows += self.join_row(v["chat"])
        return text, rows

    def vid_sub_screen(self, tok):
        v = self._vids()[tok]
        c = lambda *p: self.cb("vp", tok, *p)  # noqa: E731
        on = lambda cur, k: "● " if cur == k else ""  # noqa: E731
        lang = dict(LANGS).get(v["lang"], "")
        text = ("🔤 <b>Субтитри</b>\nОберіть мову (можна одразу в перекладі), місце, шрифт і розмір — і «▶️ Зробити».\n\n"
                f"Зараз: {lang} · {POS[v['pos']][0]} · {FONTS[v['font']][0]} · {SIZES[v['fsize']][0].lower()}")
        langs = [(on(v["lang"], k) + t, c("sl", k)) for k, t in LANGS]
        rows = [langs[i:i + 3] for i in range(0, len(langs), 3)]
        rows.append([(on(v["pos"], k) + t, c("sp", k)) for k, (t, _a, _m) in POS.items()])
        rows.append([(on(v["font"], k) + t, c("sf", k)) for k, (t, _b, _i) in FONTS.items()])
        rows.append([(on(v["fsize"], k) + t, c("ss", k)) for k, (t, _s) in SIZES.items()])
        rows.append([("▶️ Зробити субтитри", c("sgo"))])
        return text, rows + [[("« Медіа", self.cb()) if v.get("job") and not v.get("mt") else ("« До відео", c("p"))]]

    def vid_fmt_screen(self, tok):
        c = lambda *p: self.cb("vp", tok, *p)  # noqa: E731
        btns = [(t, c("f", k)) for k, t in FORMATS.items()]
        return ("🔁 <b>Інший формат</b>\nMP4 — найсумісніший · MOV — для Apple · WEBM — для сайтів · MKV — без перекодування · "
                "GIF — анімація без звуку · MP3/M4A — лише звук."), [btns[i:i + 3] for i in range(0, len(btns), 3)] + [[("« До відео", c("p"))]]

    def vid_mus_screen(self, tok):
        v = self._vids()[tok]
        c = lambda *p: self.cb("vp", tok, *p)  # noqa: E731
        segs = (v.get("music") or {}).get("segs") or []
        lines = ["🎵 <b>Музика з відео</b>"]
        rows = []
        if v.get("music") is None:
            lines.append("Бот прослухає все відео шматками й розпізнає кожну пісню окремо (з часом, коли звучить).")
            rows.append([("🔎 Розпізнати музику", c("scan"))])
        elif segs:
            lines.append(f"Знайдено пісень: {len(segs)}. Оберіть, яку зберегти: «🔊 як у відео» — з усіма звуками, "
                         "«🎼 лише музика» — ШІ прибере голос і сторонні звуки.")
            for i, g in enumerate(segs[:8]):
                name = ((g.get("artist") + " — ") if g.get("artist") else "") + g.get("title", "")
                lines.append(f"{i + 1}. {mmss(g['a'])}–{mmss(g['b'])} · {name}")
                rows.append([(f"🔊 {i + 1} як у відео", c("ms", i, "raw")), (f"🎼 {i + 1} лише музика", c("ms", i, "clean"))])
        else:
            lines.append("Відомих пісень не розпізнано. Можна все одно зберегти доріжки окремо.")
        lines.append("\nДоріжки окремо (ШІ розділяє звук): «🎼 лише музика» без голосу й сторонніх звуків, «🗣 голос і живий звук» без музики.")
        rows.append([("🎼 Лише музика", c("stem", "music")), ("🗣 Голос і живий звук", c("stem", "voice"))])
        rows.append([("🔊 Увесь звук", c("aud"))])
        return "\n".join(lines), rows + [[("« До відео", c("p"))]]

    # ---------------------------------------------------------------- маршрут
    async def vid_route(self, chat, tok, act, rest):
        v = self._vids().get(tok)
        if not v or v["chat"] != chat:
            return "Відео застаріло — надішліть його ще раз", None
        parts = [p for p in (rest or "").split(":") if p != ""]
        if act in ("", "p"):
            return None, self.vid_screen(tok)
        if act == "sub":
            return None, self.vid_sub_screen(tok)
        if act in ("sl", "sp", "sf", "ss") and parts:
            key = {"sl": "lang", "sp": "pos", "sf": "font", "ss": "fsize"}[act]
            ok = {"lang": dict(LANGS), "pos": POS, "font": FONTS, "fsize": SIZES}[key]
            if parts[0] in ok:
                v[key] = parts[0]
            return None, self.vid_sub_screen(tok)
        if act == "fmt":
            return None, self.vid_fmt_screen(tok)
        if act == "mus":
            return None, self.vid_mus_screen(tok)
        if self.busy(chat):
            return "⏳ Ще виконую попереднє — зачекайте", None
        if act == "f" and parts and parts[0] in FORMATS:
            self._bg(chat, self.vid_job(chat, tok, "fmt", parts[0]))
        elif act == "ms" and len(parts) >= 2:
            self._bg(chat, self.vid_job(chat, tok, "song", f"{parts[0]}:{parts[1]}"))
        elif act == "stem" and parts:
            self._bg(chat, self.vid_job(chat, tok, "stem", parts[0]))
        elif act in ("stt", "aud", "mute", "logo", "sgo", "scan"):
            self._bg(chat, self.vid_job(chat, tok, act))
        else:
            return None, self.vid_screen(tok)
        return "▶️ Починаю", None

    # ---------------------------------------------------------------- робота
    async def _vid_src(self, v, work):
        if v.get("job"):  # 📥 відео, скачане ботом: беремо його з джерела ще раз (як студія)
            from .common import JobError
            job = self.job_by(v["chat"], v["job"])
            if not job:
                raise JobError("набір скачаного вже забувся — надішліть посилання ще раз")
            path, _item = await self._studio_src(job, Path(work))
            return path
        dest = Path(work) / ("in" + (Path(v["name"]).suffix or ".mp4"))
        if v["size"] > 20 * 1024 * 1024:
            if not self.big.ready():
                from .common import JobError
                raise JobError("відео більше 20 МБ, а завантаження великих файлів зараз не підключене")
            await self.big.download(v["chat"], v["mid"], dest)
        else:
            await (await self.host.bot().get_file(v["file_id"])).download_to_drive(str(dest))
        return dest

    async def vid_translate(self, segs, lang):
        """Сегменти (початок, кінець, текст) → ті самі сегменти в перекладі (ШІ, порціями; не перекладене лишається як було)."""
        out = list(segs)
        name = LANG_NAME.get(lang, lang)
        for s0 in range(0, len(segs), 40):
            chunk = segs[s0:s0 + 40]
            prompt = (f"Переклади кожен рядок субтитрів на {name} мову. Збережи нумерацію й кількість рядків, формат «N| переклад». "
                      "Нічого не додавай.\n\n" + "\n".join(f"{i + 1}| {t}" for i, (_a, _b, t) in enumerate(chunk)))
            try:
                ans, _m = await asyncio.wait_for(self.host.ask_ai(prompt, system="Ти перекладач субтитрів. Відповідай лише рядками «N| переклад».",
                                                                  label="🔤 Переклад субтитрів"), 120)
            except Exception:  # noqa: BLE001
                log.info("переклад субтитрів не вдався", exc_info=True)
                continue
            got = parse_numbered(ans, len(chunk))
            for i, (a, b, t) in enumerate(chunk):
                out[s0 + i] = (a, b, got.get(i + 1, t))
        return out

    async def vid_job(self, chat, tok, act, arg=""):  # noqa: C901
        from . import media as M
        from .common import JobError, run
        esc = self._esc
        v = self._vids().get(tok)
        if not v:
            return
        titles = {"stt": "🗣 Розшифровка голосу", "aud": "🔊 Увесь звук", "mute": "🔇 Без звуку", "logo": "🏷 Лого GreenPost",
                  "sgo": "🔤 Субтитри", "scan": "🎵 Розпізнаю музику", "fmt": f"🔁 Формат {arg.upper()}", "song": "🎵 Пісня з відео",
                  "stem": "🎼 Лише музика" if arg == "music" else "🗣 Голос і живий звук"}
        title = titles.get(act, "🎬 Відео")
        back = [[("« До відео", self.cb("vp", tok, "p"))]]
        status = await self._status(chat, None, f"{title}: завантажую відео…", [[("⏹ Зупинити", self.cb("stop"))]])

        async def say(t):
            await self._status(chat, status, f"{title}: {t}", [[("⏹ Зупинити", self.cb("stop"))]])
        stem = Path(v["name"]).stem[:50] or "video"
        try:
            with tempfile.TemporaryDirectory(prefix="orion-vidp-") as work:
                work = Path(work)
                src = await self._vid_src(v, work)
                if act in ("stt", "aud", "song", "stem", "scan", "sgo") and not await self._has_audio(src):
                    raise JobError("у цьому відео немає звуку")
                if act == "stt":
                    import media as core
                    await say("розшифровую…")
                    aud = work / "a.mp3"
                    await run(*M.FF, "-i", src, "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k", aud, timeout=900)
                    text, _prov, _err = await core.transcribe(aud.read_bytes(), "a.mp3")
                    body = f"<b>📝 Розшифровка голосу</b>\n<pre>{esc(text[:3500])}</pre>"
                    await self.host.bot().send_message(chat, body, parse_mode="HTML", reply_to_message_id=v["mid"])
                    if len(text) > 3500:
                        f = work / f"{stem} · розшифровка.txt"
                        f.write_text(text, "utf-8")
                        await self.send_doc(chat, f, "📝 Повна розшифровка")
                elif act == "aud":
                    out = work / f"{stem} · звук.mp3"
                    await run(*M.FF, "-i", src, *ffmpeg_fmt_args("mp3"), out, timeout=900)
                    await self.send_media(chat, out, esc("🔊 Увесь звук із відео"))
                elif act == "mute":
                    out = work / f"{stem} · без звуку.mp4"
                    await run(*M.FF, "-i", src, "-an", "-c:v", "copy", "-movflags", "+faststart", out, timeout=900)
                    await self.send_media(chat, out, esc("🔇 Відео без звуку"))
                elif act == "logo":
                    await say("накладаю лого…")
                    out = work / f"{stem} · GreenPost.mp4"
                    await self._brand(src, out, self.brand_start(chat))
                    await self.send_media(chat, out, esc("🏷 Відео з лого GreenPost · " + self.logo_secs_label(chat)))
                elif act == "fmt":
                    await say("перетворюю…")
                    out = work / f"{stem}.{arg}"
                    await run(*M.FF, "-i", src, *ffmpeg_fmt_args(arg), out, timeout=1800)
                    await (self.send_doc(chat, out, f"🔁 {FORMATS[arg]}") if arg in ("mkv", "webm", "mov") else
                           self.send_media(chat, out, esc(f"🔁 {FORMATS[arg]}")))
                elif act == "scan":
                    async def prog(done, total, eta, _segs):
                        await say(f"слухаю шматок {done} з {total}" + (f" · лишилось ≈{mmss(eta)}" if eta else ""))
                    res = await self._shazam_scan(src, progress=prog)
                    v["music"] = {"segs": res.get("segs") or [], "dur": res.get("dur") or 0}
                    t, rows = self.vid_mus_screen(tok)
                    await self._status(chat, status, t, rows)
                    return
                elif act == "song":
                    i, mode = arg.split(":")
                    g = ((v.get("music") or {}).get("segs") or [])[int(i)]
                    name = ((g.get("artist") + " — ") if g.get("artist") else "") + g.get("title", "")
                    base = src
                    if mode == "clean":
                        await say("відокремлюю музику від голосу й звуків (ШІ, ≈1–2 хв на хвилину)…")
                        _voice, music = await M.separate(src, work, progress=say)
                        base = music
                    out = work / f"{re.sub(r'[^\w .-]', '', name)[:60] or 'пісня'}{' · лише музика' if mode == 'clean' else ''}.mp3"
                    await run(*M.FF, "-ss", str(g["a"]), "-to", str(g["b"]), "-i", base, *ffmpeg_fmt_args("mp3"), out, timeout=900)
                    await self.send_media(chat, out, esc(f"🎵 {name} · {mmss(g['a'])}–{mmss(g['b'])}"
                                                         + (" · лише музика" if mode == "clean" else " · як звучить у відео")))
                elif act == "stem":
                    await say("розділяю звук на доріжки (ШІ, ≈1–2 хв на хвилину)…")
                    voice, music = await M.separate(src, work, progress=say)
                    pick = music if arg == "music" else voice
                    out = work / f"{stem} · {'лише музика' if arg == 'music' else 'голос і звуки'}.mp3"
                    await run(*M.FF, "-i", pick, *ffmpeg_fmt_args("mp3"), out, timeout=900)
                    await self.send_media(chat, out, esc("🎼 Лише музика (без голосу й сторонніх звуків)" if arg == "music"
                                                         else "🗣 Голос і живий звук (без музики)"))
                elif act == "sgo":
                    from plugins.newsroom.tools import to_srt
                    await say("розшифровую мову з часом…")
                    segs = await self._timed(src, work)
                    if not segs:
                        raise JobError("мову не розпізнано (немає мовлення або сервіс розшифровки недоступний)")
                    lang = v["lang"]
                    if lang != "orig":
                        await say(f"перекладаю на {LANG_NAME.get(lang, lang)}…")
                        segs = await self.vid_translate(segs, lang)
                    srt = work / f"{stem}{'' if lang == 'orig' else '.' + lang}.srt"
                    srt.write_text(to_srt(segs), "utf-8")
                    out = work / f"{stem} · субтитри.mp4"
                    await say("вшиваю субтитри…")
                    await run(*M.FF, "-i", src, "-vf", subs_filter(srt, v["font"], v["fsize"], v["pos"]), "-c:v", "libx264", "-preset",
                              "veryfast", "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", out, timeout=1800)
                    await self.send_media(chat, out, esc(f"🔤 Субтитри: {dict(LANGS)[lang]} · {POS[v['pos']][0]} · {FONTS[v['font']][0]}"))
                    await self.send_doc(chat, srt, "📄 Субтитри окремо (.srt)")
            await self._status(chat, status, f"{title}: ✅ готово", back)
        except JobError as exc:
            await self._status(chat, status, f"{title}: ⚠️ {esc(str(exc)[:300])}", back)
        except Exception as exc:  # noqa: BLE001
            log.exception("vidpanel %s", act)
            await self._status(chat, status, f"{title}: ⚠️ не вдалося ({esc(type(exc).__name__)})", back)
