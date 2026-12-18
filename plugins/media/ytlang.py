"""🎙 Озвучка й субтитри YouTube: які доріжки є, які субтитри є (власні, автоматичні, автопереклад), назви мов,
і «зробити нейромережею», коли потрібного немає (розпізнавання → переклад ШІ → edge-tts / .srt). Без платних ключів.

Тут лише логіка без Telegram — екрани в ytlang_ui.py.
"""
from __future__ import annotations

import asyncio
import re
from pathlib import Path

# код → (прапор, назва українською). Для російської — без прапора держави-агресора (як і всюди в боті).
LANGS = {
    "uk": ("🇺🇦", "українська"), "en": ("🇬🇧", "англійська"), "pl": ("🇵🇱", "польська"), "de": ("🇩🇪", "німецька"),
    "fr": ("🇫🇷", "французька"), "es": ("🇪🇸", "іспанська"), "it": ("🇮🇹", "італійська"), "pt": ("🇵🇹", "португальська"),
    "nl": ("🇳🇱", "нідерландська"), "cs": ("🇨🇿", "чеська"), "sk": ("🇸🇰", "словацька"), "ro": ("🇷🇴", "румунська"),
    "hu": ("🇭🇺", "угорська"), "bg": ("🇧🇬", "болгарська"), "lt": ("🇱🇹", "литовська"), "lv": ("🇱🇻", "латиська"),
    "et": ("🇪🇪", "естонська"), "fi": ("🇫🇮", "фінська"), "sv": ("🇸🇪", "шведська"), "no": ("🇳🇴", "норвезька"),
    "da": ("🇩🇰", "данська"), "el": ("🇬🇷", "грецька"), "tr": ("🇹🇷", "турецька"), "ka": ("🇬🇪", "грузинська"),
    "he": ("🇮🇱", "іврит"), "iw": ("🇮🇱", "іврит"), "ar": ("🇸🇦", "арабська"), "hi": ("🇮🇳", "гінді"), "bn": ("🇧🇩", "бенгальська"),
    "ta": ("🇮🇳", "тамільська"), "te": ("🇮🇳", "телугу"), "ml": ("🇮🇳", "малаялам"), "pa": ("🇮🇳", "панджабі"),
    "ja": ("🇯🇵", "японська"), "ko": ("🇰🇷", "корейська"), "zh": ("🇨🇳", "китайська"), "id": ("🇮🇩", "індонезійська"),
    "vi": ("🇻🇳", "вʼєтнамська"), "th": ("🇹🇭", "тайська"), "kk": ("🇰🇿", "казахська"), "az": ("🇦🇿", "азербайджанська"),
    "hr": ("🇭🇷", "хорватська"), "sr": ("🇷🇸", "сербська"), "sl": ("🇸🇮", "словенська"), "be": ("🇧🇾", "білоруська"),
    "ru": ("🟥", "російська"),
}
# Псевдоніми для введення назвою (українською, англійською, власною мовою).
ALIASES = {
    "українська": "uk", "українською": "uk", "ukrainian": "uk", "англійська": "en", "англійською": "en", "english": "en",
    "польська": "pl", "polish": "pl", "polski": "pl", "німецька": "de", "german": "de", "deutsch": "de",
    "французька": "fr", "french": "fr", "français": "fr", "іспанська": "es", "spanish": "es", "español": "es",
    "італійська": "it", "italian": "it", "italiano": "it", "португальська": "pt", "portuguese": "pt", "português": "pt",
    "нідерландська": "nl", "голландська": "nl", "dutch": "nl", "чеська": "cs", "czech": "cs", "словацька": "sk", "slovak": "sk",
    "румунська": "ro", "romanian": "ro", "угорська": "hu", "hungarian": "hu", "болгарська": "bg", "bulgarian": "bg",
    "литовська": "lt", "латиська": "lv", "естонська": "et", "фінська": "fi", "finnish": "fi", "шведська": "sv", "swedish": "sv",
    "норвезька": "no", "norwegian": "no", "данська": "da", "danish": "da", "грецька": "el", "greek": "el",
    "турецька": "tr", "turkish": "tr", "грузинська": "ka", "georgian": "ka", "іврит": "he", "hebrew": "he",
    "арабська": "ar", "arabic": "ar", "гінді": "hi", "hindi": "hi", "бенгальська": "bn", "bengali": "bn",
    "тамільська": "ta", "tamil": "ta", "телугу": "te", "telugu": "te", "малаялам": "ml", "malayalam": "ml", "панджабі": "pa", "punjabi": "pa",
    "японська": "ja", "japanese": "ja", "корейська": "ko", "korean": "ko", "китайська": "zh", "chinese": "zh",
    "індонезійська": "id", "indonesian": "id", "вʼєтнамська": "vi", "в'єтнамська": "vi", "vietnamese": "vi", "тайська": "th", "thai": "th",
    "казахська": "kk", "азербайджанська": "az", "хорватська": "hr", "сербська": "sr", "словенська": "sl", "білоруська": "be",
    "російська": "ru", "russian": "ru",
}
# Голоси edge-tts (безкоштовно, без ключа) для нейроозвучки.
VOICES = {
    "uk": "uk-UA-PolinaNeural", "en": "en-US-JennyNeural", "pl": "pl-PL-ZofiaNeural", "de": "de-DE-KatjaNeural",
    "fr": "fr-FR-DeniseNeural", "es": "es-ES-ElviraNeural", "it": "it-IT-ElsaNeural", "pt": "pt-BR-FranciscaNeural",
    "nl": "nl-NL-ColetteNeural", "cs": "cs-CZ-VlastaNeural", "sk": "sk-SK-ViktoriaNeural", "ro": "ro-RO-AlinaNeural",
    "hu": "hu-HU-NoemiNeural", "bg": "bg-BG-KalinaNeural", "lt": "lt-LT-OnaNeural", "lv": "lv-LV-EveritaNeural",
    "et": "et-EE-AnuNeural", "fi": "fi-FI-NooraNeural", "sv": "sv-SE-SofieNeural", "da": "da-DK-ChristelNeural",
    "el": "el-GR-AthinaNeural", "tr": "tr-TR-EmelNeural", "ka": "ka-GE-EkaNeural", "he": "he-IL-HilaNeural",
    "ar": "ar-SA-ZariyahNeural", "hi": "hi-IN-SwaraNeural", "ja": "ja-JP-NanamiNeural", "ko": "ko-KR-SunHiNeural",
    "zh": "zh-CN-XiaoxiaoNeural", "id": "id-ID-GadisNeural", "vi": "vi-VN-HoaiMyNeural", "kk": "kk-KZ-AigulNeural",
    "ru": "ru-RU-SvetlanaNeural",
}
# Що показувати першим у сітці перекладів (решту — назвою).
POPULAR = ["uk", "en", "pl", "de", "fr", "es", "it", "pt", "cs", "tr", "ja", "ar"]
NEURAL_MAX_MIN = 40  # довші відео нейромережею не обробляємо: безкоштовне розпізнавання не потягне (≈19 МБ звуку)


def base(code):
    c = str(code or "").strip().lower().replace("_", "-")
    c = c[:-5] if c.endswith("-orig") else c
    c = c.split("-")[0]
    return "he" if c == "iw" else c


def flag(code):
    return LANGS.get(base(code), ("🏳️", ""))[0]


def name(code):
    b = base(code)
    return LANGS.get(b, ("", b.upper()))[1] or b.upper()


def label(code, short=True):
    """«🇬🇧 EN» для кнопки (коротко, щоб ставали по 3) або «🇬🇧 англійська» для тексту."""
    return f"{flag(code)} {base(code).upper() if short else name(code)}"


def parse_lang(text):
    """Назва чи код мови → код («англійська», «English», «en», «pt-BR»). Невідоме → ''."""
    t = re.sub(r"\s+", " ", str(text or "").strip().lower()).strip(" .!«»\"'")
    if not t:
        return ""
    if t in ALIASES:
        return ALIASES[t]
    for k, v in ALIASES.items():  # «англійську», «англійською» → за коренем
        if len(t) >= 5 and len(k) >= 5 and k[:5] == t[:5]:
            return v
    if re.fullmatch(r"[a-z]{2,3}(?:-[a-z0-9]{2,8})?", t):
        return base(t)
    for k, (_f, n) in LANGS.items():
        if n[:5] == t[:5]:
            return k
    return ""


# ---------------------------------------------------------------- що є на YouTube
def audio_tracks(info):
    """[{code, orig, auto}] — доріжки озвучки за мовою; orig — оригінал, auto — автодубляж YouTube."""
    out = {}
    for f in (info or {}).get("formats") or []:
        if not isinstance(f, dict) or f.get("acodec") in (None, "none") or not f.get("language"):
            continue
        c = base(f["language"])
        note = str(f.get("format_note") or "").lower()
        t = out.setdefault(c, {"code": c, "orig": False, "auto": False})
        if "original" in note or (f.get("language_preference") or -1) >= 10:
            t["orig"] = True
        if "dubbed-auto" in note or "auto-dubbed" in note:
            t["auto"] = True
    return sorted(out.values(), key=lambda t: (not t["orig"], t["code"] != "uk", t["code"]))


def original_audio(info):
    tr = audio_tracks(info)
    o = [t["code"] for t in tr if t["orig"]]
    if o:
        return o[0]
    lang = base((info or {}).get("language") or "")
    return lang if lang else (tr[0]["code"] if len(tr) == 1 else "")


def need_audio_choice(info):
    """Кілька доріжок і жодна не позначена оригіналом — без вибору yt-dlp може взяти випадкову або не взяти звук."""
    tr = audio_tracks(info)
    return len(tr) > 1 and not any(t["orig"] for t in tr) and not base((info or {}).get("language") or "")


def subtitles(info):
    """{'own': {base: key}, 'auto_orig': {base: key}, 'tr': {base: key}} — власні, автоматичні оригіналом і автопереклад."""
    own, orig, tr = {}, {}, {}
    for k in ((info or {}).get("subtitles") or {}):
        if k == "live_chat":
            continue
        own.setdefault(base(k), k)
    auto = (info or {}).get("automatic_captions") or {}
    for k in auto:
        if k.endswith("-orig"):
            orig.setdefault(base(k), k)
    for k in auto:
        if not k.endswith("-orig") and base(k) not in tr:
            tr[base(k)] = k
    if not orig and auto:  # старий формат: лише мова звуку без «-orig»
        lang = base((info or {}).get("language") or "")
        if lang in tr:
            orig[lang] = tr[lang]
    return {"own": own, "auto_orig": orig, "tr": tr}


def sub_kind(info, code):
    """Як отримати субтитри цією мовою: 'own' | 'auto' | 'tr' | '' (немає — лише нейромережею)."""
    s, b = subtitles(info), base(code)
    if b in s["own"]:
        return "own"
    if b in s["auto_orig"]:
        return "auto"
    if b in s["tr"]:
        return "tr"
    return ""


def sub_key(info, code):
    s, b = subtitles(info), base(code)
    return s["own"].get(b) or s["auto_orig"].get(b) or s["tr"].get(b) or ""


def sub_keys(info, codes):
    """Ключі для yt-dlp --sub-langs (точні, через кому) — лише для мов, які YouTube справді має."""
    keys = [sub_key(info, c) for c in codes]
    return ",".join(re.escape(k) for k in keys if k)


KIND_MARK = {"own": "📄", "auto": "🅰", "tr": "🔁", "": "🧠"}
KIND_TEXT = {"own": "власні субтитри автора", "auto": "автоматичні YouTube", "tr": "автопереклад YouTube",
             "": "немає на YouTube — зробить нейромережа"}


def summary(info):
    """Короткий текст: які озвучки й субтитри є."""
    tr = audio_tracks(info)
    s = subtitles(info)
    lines = []
    if len(tr) > 1:
        lines.append("🎙 Озвучки: " + ", ".join(label(t["code"], False) + (" (оригінал)" if t["orig"] else " (автодубляж)" if t["auto"] else "")
                                               for t in tr[:12]) + (f" і ще {len(tr) - 12}" if len(tr) > 12 else ""))
    else:
        o = original_audio(info)
        lines.append("🎙 Озвучка одна" + (f": {label(o, False)}" if o else "") + " — інші мови може зробити нейромережа")
    if s["own"]:
        lines.append("📄 Субтитри автора: " + ", ".join(label(c, False) for c in list(s["own"])[:10]))
    if s["auto_orig"]:
        lines.append("🅰 Автоматичні: " + ", ".join(label(c, False) for c in s["auto_orig"])
                     + (f" + автопереклад ще на {len(s['tr'])} мов" if s["tr"] else ""))
    if not (s["own"] or s["auto_orig"] or s["tr"]):
        lines.append("💬 Субтитрів немає навіть автоматичних — можу зробити свої (одна або кілька мов)")
    return lines


# ---------------------------------------------------------------- складнощі (попередження ДО спроби)
NEURAL_SLOW_MIN = 15  # довше — обробка забере чимало часу, варто попередити
SUBS_MANY = 3         # стільки й більше мов своїх субтитрів — довгий переклад


def stt_ready():
    """Чи є хоч одне безкоштовне розпізнавання мовлення з мітками часу (Groq / Gemini / OpenRouter)."""
    try:
        import media as STT
        return any(STT.STT_PROVIDERS[k]["ready"]() for k in ("groq_stt", "gemini_stt", "openrouter_stt") if k in STT.STT_PROVIDERS)
    except Exception:  # noqa: BLE001
        return True  # не знаємо напевно — не лякаємо даремно


def difficulties(info, dub="", subs=(), ai=True):
    """Що завадить чи сповільнить 🧠 озвучку/субтитри — ще до спроби. -> (блокує, [(що, чому, що зробити)]).
    Порожній список — складнощів немає, і бот нічого не каже, просто робить."""
    if not (dub or subs):
        return False, []
    dur = int(info.get("duration") or 0)
    items, block = [], False
    if info.get("is_live") or info.get("live_status") == "is_live":
        block = True
        items.append(("🔴 Це пряма трансляція", "ефір ще триває, повного запису для розпізнавання немає",
                      "дочекайтеся кінця ефіру й надішліть посилання ще раз"))
    if dur > NEURAL_MAX_MIN * 60:
        block = True
        items.append((f"⏱ Відео задовге — {dur // 60} хв", f"безкоштовне розпізнавання мовлення тягне до ~{NEURAL_MAX_MIN} хв запису",
                      "виріжте потрібний фрагмент у «✂️ Монтаж» і зробіть там «🗣 Озвучку», або візьміть субтитри YouTube"))
    elif dur > NEURAL_SLOW_MIN * 60 and dub:
        items.append((f"⏱ Довге відео — {dur // 60} хв", f"озвучка займе приблизно {max(3, dur // 120)}–{max(5, dur // 60)} хв: "
                      "кожну фразу треба розпізнати, перекласти й начитати", "можна зачекати або озвучити лише фрагмент у «✂️ Монтаж»"))
    if not stt_ready():
        block = True
        items.append(("🎧 Немає розпізнавання мовлення", "не підключено жодного безкоштовного ключа (GROQ_API_KEY, GEMINI_API_KEY чи OPENROUTER_API_KEY)",
                      "додайте один із ключів на сервері (/limits покаже стан) або візьміть субтитри YouTube"))
    if not ai and any(base(c) != base(info.get("language") or "") for c in ([dub] if dub else []) + list(subs)):
        block = True
        items.append(("🤖 Немає моделі ШІ для перекладу", "жодна безкоштовна модель зараз не відповідає", "спробуйте за кілька хвилин (/limits)"))
    if len(subs) >= SUBS_MANY:
        items.append((f"💬 Багато мов — {len(subs)}", "кожну мову перекладає ШІ окремо, це довше й витрачає безкоштовні ліміти",
                      "залиште 1–2 найпотрібніші мови"))
    if dub and base(dub) not in VOICES:
        block = True
        items.append((f"🎙 Немає голосу для «{name(dub)}»", "безкоштовний edge-tts не має такої мови", "оберіть іншу мову озвучки"))
    return block, items


# ---------------------------------------------------------------- нейромережею
def srt(segs):
    def tm(t):
        ms = int(round(max(0.0, t) * 1000))
        return f"{ms // 3600000:02d}:{ms % 3600000 // 60000:02d}:{ms % 60000 // 1000:02d},{ms % 1000:03d}"
    return "\n\n".join(f"{i}\n{tm(s)} --> {tm(e if e > s else s + 2)}\n{t}" for i, (s, e, t) in enumerate(segs, 1)) + "\n"


_END = re.compile(r"[.!?…。！？]\W*$")


def phrases(segs, gap=0.7, longest=14.0):
    """Склеює уривки розпізнавання в цілі речення: голос читає речення цілком — з природною інтонацією, а не шматками."""
    out = []
    for s, e, t in segs:
        t = (t or "").strip()
        if not t:
            continue
        if out:
            ps, pe, pt = out[-1]
            if not _END.search(pt) and s - pe <= gap and e - ps <= longest:
                out[-1] = (ps, max(pe, e), f"{pt} {t}")
                continue
        out.append((s, e, t))
    return out


TONES = {  # тон фрази → (rate, pitch) для edge-tts: м'які зсуви, щоб звучало живо, а не роботом
    "радісно": ("+6%", "+4Hz"), "збуджено": ("+10%", "+7Hz"), "сумно": ("-8%", "-4Hz"), "серйозно": ("-3%", "-2Hz"),
    "сердито": ("+4%", "-3Hz"), "здивовано": ("+4%", "+6Hz"), "спокійно": ("+0%", "+0Hz"),
}
_TONE_RE = re.compile(r"^\[(\w+)\]\s*")


async def translate_segs(ask, segs, code, voice=False):
    """Переклад фраз зі збереженням часу. ask — host.ask_ai. voice=True — для озвучки: тон фрази [тон] на початку,
    числа й скорочення словами (правильні наголоси й відмінки), розділові знаки для живої інтонації."""
    if not ask:
        raise RuntimeError("немає жодної моделі ШІ для перекладу")
    out = []
    for k in range(0, len(segs), 40):
        chunk = segs[k:k + 40]
        src = "\n".join(f"{i}. {t}" for i, (_s, _e, t) in enumerate(chunk, 1))
        if voice:
            task = (f"Переклади кожен рядок такою мовою: {name(code)} (код {base(code)}) для дубляжу диктором. Пиши живою розмовною мовою, "
                    "як говорить людина, приблизно тієї ж довжини. Збережи емоції й інтонацію: розділові знаки (! ? … , —) там, де мовець "
                    "наголошує, питає чи робить паузу. Числа, дати, одиниці, скорочення й символи пиши СЛОВАМИ у правильному відмінку, "
                    "щоб диктор не помилився з наголосом. Без лапок і пояснень. На початку кожного рядка — тон у квадратних дужках, "
                    f"одне з: {', '.join(TONES)}. Якщо рядок уже цією мовою — лиши текст, але додай тон. "
                    f"Відповідь — лише рядки «N. [тон] переклад», стільки ж рядків.\n\n{src}")
        else:
            task = (f"Переклади кожен рядок такою мовою: {name(code)} (код {base(code)}). Природно й коротко, приблизно тієї ж довжини — "
                    f"це субтитри. Якщо рядок уже цією мовою — лиши як є. Відповідь — лише рядки «N. переклад», стільки ж рядків.\n\n{src}")
        txt, _m = await asyncio.wait_for(ask(task, system="Ти — перекладач субтитрів і дубляжу.", label="🗣 Переклад"), 180)
        got = dict(re.findall(r"(?m)^\s*(\d+)[.)]\s*(.+?)\s*$", txt or ""))
        out += [(s, e, got.get(str(i), t).replace("\u0301", "")) for i, (s, e, t) in enumerate(chunk, 1)]
    return out


def split_tone(text):
    """«[радісно] Привіт!» → ("радісно", "Привіт!"); невідомий чи відсутній тон — спокійно."""
    m = _TONE_RE.match(text or "")
    if not m:
        return "спокійно", (text or "").strip()
    tone = m.group(1).lower()
    return (tone if tone in TONES else "спокійно"), text[m.end():].strip()


async def recognize(path, work):
    """Мовлення відео/звуку → [(початок, кінець, текст)], провайдер. Безкоштовні: Groq/Gemini/OpenRouter (що з ключів є)."""
    import media as STT  # кореневий модуль розпізнавання мовлення
    from .maker import _ff
    speech = Path(work) / "speech.mp3"
    await _ff("-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k", str(speech))
    data = speech.read_bytes()
    if len(data) > 19 * 1024 * 1024:
        raise RuntimeError(f"запис задовгий для безкоштовного розпізнавання (понад ~{NEURAL_MAX_MIN} хв)")
    segs, prov = await STT.transcribe_timed(data, "audio.mp3")
    segs = [x for x in segs or [] if x[2]]
    if not segs or (len(segs) == 1 and segs[0][1] == 0):
        raise RuntimeError("мовлення не розпізнано (можливо, лише музика) або не підключено розпізнавання (GROQ_API_KEY чи GEMINI_API_KEY)")
    return segs, prov


async def tts_mp3(text, code, rate="+0%", pitch="+0Hz"):
    import edge_tts
    buf = bytearray()
    async for ch in edge_tts.Communicate(text, VOICES[base(code)], rate=rate, pitch=pitch).stream():
        if ch["type"] == "audio":
            buf += ch["data"]
    return bytes(buf)


def _pct(p):
    return int(str(p).rstrip("%") or 0)


async def _voice(text, code, tone, slot, path):
    """Начитує фразу тоном tone; якщо не вміщається у свій проміжок — начитує ще раз швидше (до +35%),
    щоб голос не наїжджав на наступну фразу. -> тривалість, с."""
    from .maker import _probe
    rate, pitch = TONES.get(tone, TONES["спокійно"])
    path.write_bytes(await tts_mp3(text, code, rate, pitch))
    d, _v, _a = await _probe(path)
    if slot > 0.5 and d > slot * 1.05:
        faster = min(35, _pct(rate) + int((d / slot - 1) * 100) + 4)
        if faster > _pct(rate):
            path.write_bytes(await tts_mp3(text, code, f"+{faster}%", pitch))
            d, _v, _a = await _probe(path)
    return d


async def dub(path, segs, code, work):
    """Озвучка мовою code → mp4. Плавно: цілі речення, тон кожної фрази, фрази не накладаються (кожна починається не раніше,
    ніж скінчилась попередня), м'які наростання/згасання, гучність вирівняна, а оригінал приглушується лише під голосом.
    Фрази мішаються пачками по 40 (довгі відео не валять ffmpeg)."""
    from .maker import _ff, _probe
    work = Path(work)
    dur, has_v, has_a = await _probe(path)
    items = [(s, e) + split_tone(t) for s, e, t in segs if (t or "").strip()]
    sem, files = asyncio.Semaphore(4), {}

    async def one(i):
        s, _e, tone, text = items[i]
        nxt = items[i + 1][0] if i + 1 < len(items) else (dur or s + 30)
        p = work / f"tts_{code}_{i}.mp3"
        async with sem:
            files[i] = (p, await _voice(text, code, tone, nxt - s, p))
    await asyncio.gather(*(one(i) for i in range(len(items))))
    starts, free = [], 0.0
    for i, (s, *_rest) in enumerate(items):
        st = max(s, free)
        starts.append(st)
        free = st + files[i][1] + 0.08
    tracks = []
    for k in range(0, len(items), 40):
        idx = range(k, min(k + 40, len(items)))
        ins, fc = [], []
        for j, i in enumerate(idx):
            p, d = files[i]
            ins += ["-i", str(p)]
            ms = int(starts[i] * 1000)
            fo = max(0.0, d - 0.08)
            fc.append(f"[{j}:a]aresample=24000,afade=t=in:d=0.03,afade=t=out:st={fo:.2f}:d=0.08,adelay={ms}|{ms}[d{j}]")
        part = work / f"part_{code}_{k}.wav"
        mix = "".join(f"[d{j}]" for j in range(len(idx)))
        await _ff(*ins, "-filter_complex", ";".join(fc) + f";{mix}amix=inputs={len(idx)}:duration=longest:normalize=0[a]",
                  "-map", "[a]", "-ac", "1", "-ar", "24000", str(part), timeout=900)
        tracks.append(part)
    out = work / (f"dub_{code}.mp4" if has_v else f"dub_{code}.m4a")
    args = ["-i", str(path)] + [x for t in tracks for x in ("-i", str(t))]
    voices = "".join(f"[{i + 1}:a]" for i in range(len(tracks)))
    vo = (f"{voices}amix=inputs={len(tracks)}:duration=longest:normalize=0," if len(tracks) > 1 else f"{voices}") + \
        "dynaudnorm=f=250:g=15,aresample=48000,aformat=channel_layouts=stereo"
    if has_a:  # оригінал тихий фоном і ще тихіший під голосом (sidechain) — переходи м'які
        fc = (f"{vo},asplit=2[v][sc];[0:a]aresample=48000,aformat=channel_layouts=stereo,volume=0.35[o];"
              "[o][sc]sidechaincompress=threshold=0.03:ratio=10:attack=40:release=500[bg];"
              "[bg][v]amix=inputs=2:duration=first:normalize=0[a]")
    else:
        fc = f"{vo}[a]"
    args += ["-filter_complex", fc] + (["-map", "0:v", "-c:v", "copy"] if has_v else []) + ["-map", "[a]", "-c:a", "aac", "-b:a", "160k",
             "-t", str(dur or 3600), str(out)]
    await _ff(*args, timeout=1800)
    return out
