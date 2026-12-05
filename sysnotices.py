"""🛰 Системні сповіщення від підключених сервісів (GitHub, Railway та інших): входи в акаунт, оплата, збої розгортання.

Звідки беруться:
  • GitHub — список сповіщень акаунта через API (змінна GITHUB_TOKEN з правом notifications), раз на 15 хв;
  • Railway — стан розгортань цього ж сервісу через публічний API (RAILWAY_API_TOKEN; id проєкту/середовища/сервісу
    Railway підставляє сам), раз на 15 хв: невдале чи аварійне розгортання — сповіщення;
  • будь-який сервіс, що вміє вебхуки (GitHub, Railway, платіжні системи…): POST на /<секрет>/sysnotice — JSON
    приймається як є, найважливіше (назва, текст, посилання) бот дістає сам.
Листи про вхід у акаунт чи оплату, що приходять лише на пошту, бот бачить, тільки якщо сервіс шле їх ще й вебхуком
або їх переслати на вебхук (наприклад, правилом пошти через Zapier/Make).
"""
from __future__ import annotations

import json
import logging
import os
import time

log = logging.getLogger("orion.sysnotices")
KEY = "sys_notices"
MAX = 300
ICON = {"github": "🐙", "railway": "🚂", "other": "🛰"}
IMPORTANT = ("sign", "login", "log in", "вхід", "увійти", "password", "пароль", "billing", "payment", "оплат", "invoice", "рахунок",
             "card", "картк", "suspend", "призупин", "security", "безпек", "2fa", "verification", "failed", "crash", "невдал", "аварі")


class Notices:
    def __init__(self, kv_get, kv_set):
        self.kv_get, self.kv_set = kv_get, kv_set

    def all(self):
        try:
            return json.loads(self.kv_get(KEY) or "[]")
        except ValueError:
            return []

    def _save(self, items):
        self.kv_set(KEY, json.dumps(items[-MAX:], ensure_ascii=False))

    def add(self, source, title, text="", url="", ref=""):
        """Нове сповіщення (повтор того самого ref — не дублюємо). -> True, якщо додано."""
        items = self.all()
        ref = ref or f"{source}:{title}:{text[:80]}"
        if any(x.get("ref") == ref for x in items):
            return False
        low = f"{title} {text}".lower()
        nid = max([int(time.time() * 1000)] + [int(x["id"]) + 1 for x in items])  # унікальний навіть для двох за одну мілісекунду
        items.append({"id": nid, "at": time.time(), "source": source, "title": str(title)[:200],
                      "text": str(text)[:1000], "url": str(url)[:500], "ref": ref, "read": False,
                      "imp": any(w in low for w in IMPORTANT)})
        self._save(items)
        return True

    def unread(self):
        """Непрочитані, крім відкладених «нагадати пізніше», чий час ще не настав."""
        now = time.time()
        return [x for x in self.all() if not x.get("read") and (x.get("snooze") or 0) <= now]

    def snoozed(self):
        now = time.time()
        return [x for x in self.all() if not x.get("read") and (x.get("snooze") or 0) > now]

    def get(self, nid):
        return next((x for x in self.all() if str(x["id"]) == str(nid)), None)

    def _upd(self, nid, **kw):
        items = self.all()
        for x in items:
            if nid is None or str(x["id"]) == str(nid):
                x.update(kw)
        self._save(items)

    def mark_read(self, nid=None):
        """✅ Прочитано — одне (nid) або всі."""
        self._upd(nid, read=True, snooze=0)

    def snooze(self, nid, secs):
        """⏰ Нагадати пізніше: сховати до часу, тоді знову стане непрочитаним (і бот нагадає)."""
        self._upd(nid, snooze=time.time() + secs, reminded=False)

    def due_reminders(self):
        """Відкладені, чий час настав і про які ще не нагадували, — позначаємо нагаданими й повертаємо."""
        items, now, out = self.all(), time.time(), []
        for x in items:
            if not x.get("read") and x.get("snooze") and x["snooze"] <= now and not x.get("reminded"):
                x["reminded"] = True
                out.append(x)
        if out:
            self._save(items)
        return out

    def greet_line(self):
        """Рядок для привітання: є нові системні сповіщення — сказати, від кого і чи є важливі."""
        un = self.unread()
        if not un:
            return ""
        src = sorted({x["source"] for x in un})
        imp = sum(1 for x in un if x.get("imp"))
        names = ", ".join({"github": "GitHub", "railway": "Railway"}.get(s, s) for s in src)
        return f"🛰 Нових системних сповіщень: {len(un)} ({names})" + (f", із них важливих: {imp}" if imp else "") + " — ⚙️ Налаштування → 🛰 Системні сповіщення."

    # ------------------------------------------------------------ вебхук: будь-який JSON
    def from_webhook(self, payload, headers=None):
        """Розбирає вебхук GitHub, Railway чи довільний {source,title,text,url}. -> додано чи ні."""
        h = {k.lower(): v for k, v in (headers or {}).items()}
        p = payload if isinstance(payload, dict) else {"text": str(payload)}
        if h.get("x-github-event"):
            ev = h["x-github-event"]
            repo = (p.get("repository") or {}).get("full_name", "")
            act = p.get("action", "")
            title = f"GitHub · {ev}" + (f" · {act}" if act else "") + (f" · {repo}" if repo else "")
            body = ((p.get("alert") or {}).get("summary") or (p.get("issue") or {}).get("title") or (p.get("pull_request") or {}).get("title")
                    or (p.get("head_commit") or {}).get("message") or "")
            url = ((p.get("alert") or {}).get("html_url") or (p.get("issue") or {}).get("html_url") or (p.get("pull_request") or {}).get("html_url")
                   or (p.get("repository") or {}).get("html_url") or "")
            return self.add("github", title, body, url, ref=h.get("x-github-delivery", ""))
        if "railway" in json.dumps(p)[:3000].lower() or p.get("type", "").upper().startswith(("DEPLOY", "VOLUME", "ALERT")):
            typ = p.get("type") or "подія"
            st = p.get("status") or (p.get("deployment") or {}).get("status") or ""
            svc = (p.get("service") or {}).get("name") or ""
            title = f"Railway · {typ}" + (f" · {st}" if st else "") + (f" · {svc}" if svc else "")
            return self.add("railway", title, p.get("message") or p.get("details") or "", p.get("url") or "", ref=str(p.get("id") or ""))
        src = str(p.get("source") or "other").lower()[:30]
        return self.add(src, p.get("title") or p.get("subject") or "Сповіщення", p.get("text") or p.get("message") or p.get("body") or "",
                        p.get("url") or "", ref=str(p.get("id") or ""))

    # ------------------------------------------------------------ опитування API
    async def poll_github(self, client):
        tok = os.environ.get("GITHUB_TOKEN", "")
        if not tok:
            return 0
        r = await client.get("https://api.github.com/notifications", headers={"Authorization": f"Bearer {tok}",
                                                                               "Accept": "application/vnd.github+json"}, timeout=20)
        if r.status_code != 200:
            log.info("github notifications: %s", r.status_code)
            return 0
        n = 0
        for it in r.json()[:50]:
            subj = it.get("subject") or {}
            repo = (it.get("repository") or {}).get("full_name", "")
            url = (it.get("repository") or {}).get("html_url", "")
            n += self.add("github", f"GitHub · {subj.get('type', '')} · {repo}", f"{subj.get('title', '')} ({it.get('reason', '')})", url,
                          ref=f"gh:{it.get('id')}:{it.get('updated_at')}")
        return n

    async def poll_railway(self, client):
        tok = os.environ.get("RAILWAY_API_TOKEN", "")
        sid, eid, pid = (os.environ.get(k, "") for k in ("RAILWAY_SERVICE_ID", "RAILWAY_ENVIRONMENT_ID", "RAILWAY_PROJECT_ID"))
        if not (tok and sid and eid):
            return 0
        q = ("query d($input: DeploymentListInput!) { deployments(input: $input, first: 5) "
             "{ edges { node { id status createdAt } } } }")
        r = await client.post("https://backboard.railway.com/graphql/v2", timeout=20, headers={"Authorization": f"Bearer {tok}"},
                              json={"query": q, "variables": {"input": {"serviceId": sid, "environmentId": eid, **({"projectId": pid} if pid else {})}}})
        if r.status_code != 200:
            log.info("railway api: %s", r.status_code)
            return 0
        n = 0
        for e in (((r.json().get("data") or {}).get("deployments") or {}).get("edges") or []):
            d = e.get("node") or {}
            if str(d.get("status", "")).upper() in ("FAILED", "CRASHED"):
                n += self.add("railway", f"Railway · розгортання {d['status']}", f"Розгортання {d.get('id', '')[:8]} від {d.get('createdAt', '')[:16]}",
                              "https://railway.com/dashboard", ref=f"rw:{d.get('id')}:{d.get('status')}")
        return n
