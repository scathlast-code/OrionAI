"""Будує plugins/newsroom/data/greenpost_days.json — теми дня, про які GreenPost писав «сьогодні …день…», з дат дописів.
flag: exact — щороку той самий день; approx — дата коливається до 3 днів або допис один; floating — дата щороку різна."""
import collections
import datetime as dt
import gzip
import json
import re
from pathlib import Path

D = Path(__file__).resolve().parent.parent / "plugins" / "newsroom" / "data"
KIND = r"(?:Всесвітній|Міжнародний|Європейський|Всеукраїнський|Національний|Світовий)"
RE = re.compile(r"(?:^|\s)[Сс]ьогодні[^.\n]{0,40}?((?:" + KIND + r"\s+[Дд]ень|День)\s+[^.!?\n#«»\"():—–]{3,70})")
EMO = re.compile(r"[\U0001F000-\U0001FAFF☀-➿️‍]+")
BAD = re.compile(r"(?i)приніс|перед завтрашн|цей день|який день|кожен день|наступн|минул")


def clean(t):
    t = EMO.sub("", t)
    t = re.split(r"\s[-–—]\s|\s+[Аа]\s|\s+[Іі]\s+(?=[а-яії]+(?:ть|ли|ло)\b)|,", t)[0]
    return re.sub(r"\s+", " ", t).strip(" ,.-—:;!")


def main():
    rows = json.load(gzip.open(D / "greenpost_archive.json.gz", "rt"))
    tz = dt.timezone(dt.timedelta(hours=2))
    seen = collections.defaultdict(list)
    for pid, ts, title, text in rows:
        m = RE.search((text or "")[:500])
        if not m:
            continue
        t = clean(m.group(1))
        if len(t) < 8 or BAD.search(t) or len(t.split()) > 12:
            continue
        t = t[0].upper() + t[1:]
        seen[t.lower()].append((t, dt.datetime.fromtimestamp(ts, tz).date(), pid))
    out = []
    for _k, v in seen.items():
        title = collections.Counter(x[0] for x in v).most_common(1)[0][0]
        mds = [d.strftime("%m-%d") for _t, d, _p in v]
        md = collections.Counter(mds).most_common(1)[0][0]
        doy = [d.timetuple().tm_yday for _t, d, _p in v]
        spread = max(doy) - min(doy)
        years = {d.year for _t, d, _p in v}
        flag = "exact" if len(set(mds)) == 1 and len(years) > 1 else ("floating" if spread > 3 and len(years) > 1 else "approx")
        out.append({"title": title, "md": md, "flag": flag, "rule": "", "seen": sorted({str(d) for _t, d, _p in v}),
                    "posts": sorted({p for _t, _d, p in v})})
    out.sort(key=lambda d: (d["md"], d["title"]))
    (D / "greenpost_days.json").write_text(json.dumps(out, ensure_ascii=False, indent=0), "utf-8")
    print(len(out), collections.Counter(d["flag"] for d in out))


if __name__ == "__main__":
    main()
