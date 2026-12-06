"""🌍 Країна автора — з його профілю (статус/опис, налаштування акаунта, геотеги), не вигадуючи.

Повертає «🇺🇦 Україна» або "" (тоді в підписі — «без локації»)."""
from __future__ import annotations

import re

C = [  # (прапор, назва, шаблон: назви укр/англ/рос, ISO-код у JSON окремо)
    ("🇺🇦", "Україна", r"україн\w*|ukrain\w*|украин\w*", "UA"), ("🇵🇱", "Польща", r"польщ\w*|poland|polska|польш\w*", "PL"),
    ("🇩🇪", "Німеччина", r"німеччин\w*|germany|deutschland|германи\w*", "DE"), ("🇺🇸", "США", r"сша\b|usa\b|united states|америк\w*", "US"),
    ("🇬🇧", "Велика Британія", r"британі\w*|united kingdom|england|англі[яї]\b|великобритан\w*", "GB"),
    ("🇫🇷", "Франція", r"франці\w*|france|франци\w*", "FR"), ("🇮🇹", "Італія", r"італі\w*|italy|italia|итали\w*", "IT"),
    ("🇪🇸", "Іспанія", r"іспані\w*|spain|españa|испани\w*", "ES"), ("🇹🇭", "Таїланд", r"таїланд\w*|thailand|таиланд\w*", "TH"),
    ("🇨🇦", "Канада", r"канад\w*|canada", "CA"), ("🇨🇿", "Чехія", r"чехі\w*|czech\w*|чехи[яи]", "CZ"),
    ("🇳🇱", "Нідерланди", r"нідерланд\w*|netherlands|holland|нидерланд\w*", "NL"), ("🇹🇷", "Туреччина", r"туреччин\w*|turkey|türkiye|турци\w*", "TR"),
    ("🇮🇱", "Ізраїль", r"ізраїл\w*|israel|израил\w*", "IL"), ("🇯🇵", "Японія", r"японі\w*|japan|япони\w*", "JP"),
    ("🇨🇳", "Китай", r"китай\w*|китаї|china", "CN"), ("🇷🇺", "росія", r"\bросі[яї]\b|russia|росси[яи]", "RU"),
    ("🇧🇾", "Білорусь", r"білорус\w*|belarus|беларус\w*", "BY"), ("🇲🇩", "Молдова", r"молдов\w*|moldova", "MD"),
    ("🇷🇴", "Румунія", r"румуні\w*|romania|румыни\w*", "RO"), ("🇬🇪", "Грузія", r"грузі[яї]|грузи[яи]|sakartvelo", "GE"),
    ("🇰🇿", "Казахстан", r"казахстан\w*|kazakhstan", "KZ"), ("🇦🇹", "Австрія", r"австрі[яї]|austria|австри[яи]", "AT"),
    ("🇨🇭", "Швейцарія", r"швейцарі\w*|switzerland|швейцари\w*", "CH"), ("🇵🇹", "Португалія", r"португалі\w*|portugal", "PT"),
    ("🇱🇹", "Литва", r"литв\w*|lithuania", "LT"), ("🇱🇻", "Латвія", r"латві\w*|latvia|латви\w*", "LV"), ("🇪🇪", "Естонія", r"естоні\w*|estonia|эстони\w*", "EE"),
    ("🇸🇰", "Словаччина", r"словаччин\w*|slovakia|словаки\w*", "SK"), ("🇭🇺", "Угорщина", r"угорщин\w*|hungary|венгри\w*", "HU"),
    ("🇸🇪", "Швеція", r"швеці\w*|sweden|швеци\w*", "SE"), ("🇳🇴", "Норвегія", r"норвегі\w*|norway|норвеги\w*", "NO"),
    ("🇫🇮", "Фінляндія", r"фінлянд\w*|finland|финлянд\w*", "FI"), ("🇩🇰", "Данія", r"дані[яї]\b|denmark|дани[яи]\b", "DK"),
    ("🇧🇪", "Бельгія", r"бельгі\w*|belgium|бельги\w*", "BE"), ("🇦🇪", "ОАЕ", r"оае\b|uae\b|emirates|дубай|dubai", "AE"),
    ("🇮🇳", "Індія", r"інді[яї]\b|india\b|инди[яи]\b", "IN"), ("🇦🇺", "Австралія", r"австралі\w*|australia|австрали\w*", "AU"),
    ("🇧🇷", "Бразилія", r"бразилі\w*|brazil|brasil|бразили\w*", "BR"), ("🇲🇽", "Мексика", r"мексик\w*|mexico|méxico", "MX"),
    ("🇮🇪", "Ірландія", r"ірланді\w*|ireland|ирланди\w*", "IE"), ("🇰🇷", "Південна Корея", r"корея|south korea|корее", "KR"),
    ("🇮🇩", "Індонезія", r"індонезі\w*|indonesia|индонези\w*|балі|bali", "ID"), ("🇻🇳", "В'єтнам", r"в['ʼ’]?єтнам\w*|vietnam|вьетнам\w*", "VN"),
]
UA_CITIES = (r"київ|kyiv|kiev|киев|харків|kharkiv|харьков|львів|lviv|одес|odesa|odessa|дніпр|dnipro|днепр|запоріж|zaporizh|"
             r"вінниц|vinnyts|полтав|poltava|кременчу|kremenchuk|черніг|chernihiv|sumy|житомир|zhytomyr|rivne|луцьк|lutsk|"
             r"тернопіл|ternopil|франківськ|frankivsk|ужгород|uzhhorod|чернівц|chernivtsi|хмельниц|khmelnytsk|черкас|cherkasy|"
             r"миколаїв|mykolaiv|херсон|kherson|кропивниц|kropyvnytsk|біла церква|кривий ріг|kryvyi|ірпін|irpin|буча|bucha")
AMBIG_CITY = re.compile(r"(?<![\w-])(?:Суми|Сумах|Сумщин\w*|Рівне|Рівному|Рівненщин\w*)(?![\w-])|"
                        r"(?i:(?<![\w-])(?:м\.|місто|міста|місті|з|зі|із)\s*(?:суми|сум|рівне|рівного)(?![\w-]))|"
                        r"(?i:(?<![\w-])(?:сумськ|рівненськ)\w*)")
AMBIG_CTX = (r"(?:📍|живу|мешкаю|проживаю|родом|місто моє|моє місто|локація|location)\W{0,4}(?:\w+\W{1,3}){0,2}(?:суми|рівне)(?![\w-])|"
             r"(?:суми|рівне)\s*[,/|·•]\s*(?:" + UA_CITIES + r")|(?:" + UA_CITIES + r")\w*\s*[,/|·•]\s*(?:суми|рівне)(?![\w-])")
_FLAG = re.compile(r"[\U0001F1E6-\U0001F1FF]{2}")


def by_iso(code):
    code = (code or "").upper().strip()
    return next((f"{f} {n}" for f, n, _r, iso in C if iso == code), "")


def from_text(text):
    """Країна з опису профілю чи статусу: прапорець, назва країни, або українське місто → Україна."""
    t = text or ""
    for fl in _FLAG.findall(t):
        hit = next((f"{f} {n}" for f, n, _r, _i in C if f == fl), "")
        if hit:
            return hit
    low = t.lower()
    for f, n, rx, _i in C:
        if re.search(rf"(?<![\w-])(?:{rx})", low):
            return f"{f} {n}"
    if re.search(rf"(?<![\w-])(?:{UA_CITIES})", low):
        return "🇺🇦 Україна"
    if re.search(AMBIG_CITY, t):  # «Суми», «Рівне» — місто, коли з великої літери чи з «м.», «місто», «з», «зі»; «суми грошей» — ні
        return "🇺🇦 Україна"
    if re.search(AMBIG_CTX, low):  # з контексту: «📍суми», «живу рівне», «суми / харків», «суми ❤️ україна»
        return "🇺🇦 Україна"
    return ""


def from_info(info):
    """Поля, які дають самі сайти (yt-dlp): країна каналу, місце створення допису (TikTok), локація відео (YouTube)."""
    info = info or {}
    for k in ("channel_country", "country", "location_created", "locationCreated"):
        v = info.get(k)
        if isinstance(v, str) and v.strip():
            return by_iso(v) if len(v.strip()) == 2 else from_text(v)
    v = info.get("location")
    if isinstance(v, str) and v.strip():
        return from_text(v)
    return ""


def from_page(page):
    """Профіль: країна в налаштуваннях (JSON сторінки: "country", "locationCreated", "region") або в описі (meta description)."""
    import html as _h
    for rx in (r'"country"\s*:\s*\{"simpleText"\s*:\s*"([^"]{2,40})"', r'"country"\s*:\s*"([^"]{2,40})"',
               r'"locationCreated"\s*:\s*"([A-Z]{2})"', r'"accountCountry"\s*:\s*"([^"]{2,40})"'):
        m = re.search(rx, page or "")
        if m:
            v = m.group(1)
            hit = by_iso(v) if len(v) == 2 else from_text(v)
            if hit:
                return hit
    bio = _h.unescape(" ".join(re.findall(r'<meta[^>]+(?:og:description|name="description")[^>]+content="([^"]*)"', page or "")))
    return from_text(bio[:800])
