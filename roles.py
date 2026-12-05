"""👑 Ролі й доступи: власник, співвласник, адміністратор, користувач.

- Власник (перший у ALLOWED_USERS) і співвласники — усі права, без жодних обмежень; лише їм приходять заявки,
  сповіщення про чужі дії тощо.
- Адміністратор — керує ботом (налаштування, новинарня…), але кожен розділ, команду й команду «GreenPost» можна закрити
  чи обмежити. Користувач — звичайні можливості, теж з обмеженнями.
- Розділ: 🚫 закритий (кнопка прихована або «🔒 немає доступу»), ⚠️ обмежений (лише перегляд, з попередженням), ✅ повний.
- Команда «🌱 GreenPost»: новинарня, редакція, UTM, збір текстів і їхні команди — разом, одним перемикачем.

Зберігається в kv "roles": {uid: {"role", "rules": {префікс: deny|limit}, "cmds": [закриті команди], "gp": bool, "vis": hide|lock}}.
"""
from __future__ import annotations

import json

ROLES = {"owner": "👑 Власник", "coowner": "👑 Співвласник", "admin": "🛡 Адміністратор", "user": "👤 Користувач"}
GP_PREFIXES = ("m:hub:nr", "m:pl:news", "m:pl:red", "m:utm", "m:col")
GP_COMMANDS = {"utm", "positions", "derzhposady", "positions_scope"}
STATE_ICON = {"full": "✅", "limit": "⚠️", "deny": "🚫"}
NEXT = {"full": "limit", "limit": "deny", "deny": "full"}


class Roles:
    def __init__(self, kv_get, kv_set, owners, hubs, teams=None):
        self.kv_get, self.kv_set, self.owners, self.hubs = kv_get, kv_set, owners, hubs
        self.teams = teams or (lambda uid: [])  # uid -> ключі команд («team0», …): правила цілої команди

    # ----- зберігання
    def _all(self):
        try:
            return json.loads(self.kv_get("roles") or "{}")
        except ValueError:
            return {}

    def rec(self, uid):
        r = self._all().get(str(uid)) or {}
        # типово — адміністратор без обмежень (як було «усім учасникам — усе»); власник може понизити й обмежити
        out = {"role": r.get("role") or "admin", "rules": dict(r.get("rules") or {}), "cmds": list(r.get("cmds") or []),
               "gp": r.get("gp", True), "vis": r.get("vis") or "hide"}
        if "teams" in r:  # 👥 команди людини (меню «Доступ» групує за ними)
            out["teams"] = list(r["teams"])
        return out

    def save(self, uid, rec):
        d = self._all()
        d[str(uid)] = rec
        self.kv_set("roles", json.dumps(d, ensure_ascii=False))

    def set(self, uid, **kw):
        r = self.rec(uid)
        r.update(kw)
        self.save(uid, r)
        return r

    # ----- ролі
    def role(self, uid):
        if isinstance(uid, str) and uid.strip().isdigit():  # ID з бази бувають рядками — співвласник має бути співвласником у будь-якому вигляді
            uid = int(uid.strip())
        owners = list(self.owners())
        if owners and uid == owners[0]:
            return "owner"
        if uid in owners:
            return "coowner"
        return self.rec(uid)["role"]

    def is_staff(self, uid):
        """Власник або співвласник — повні права, сповіщення, заявки."""
        return self.role(uid) in ("owner", "coowner")

    def staff_ids(self):
        owners = list(self.owners())
        # ключ може бути й @ніком (співвласника призначено заздалегідь, ID ще невідомий) — такий тут пропускаємо, а не падаємо
        extra = [int(k) for k, v in self._all().items() if (v or {}).get("role") == "coowner" and str(k).isdigit() and int(k) not in owners]
        return owners + extra

    # ----- розділи
    def sections(self):
        """[(код, назва, рівень)] — розділи й їхні частини, у порядку меню."""
        import re
        out = []
        for key, (title, _intro, parts) in self.hubs().items():
            out.append((f"m:hub:{key}", re.sub(r"<[^>]+>", "", title), 0))
            for head, data, _n, _m in parts:
                if not data.startswith("help:"):
                    out.append((data, re.sub(r"<[^>]+>", "", head), 1))
        seen, uniq = set(), []
        for s in out:
            if s[0] not in seen:
                seen.add(s[0])
                uniq.append(s)
        return uniq

    TOP_EXTRA = (("m:today", "🌅 Сьогодні"), ("m:dl", "💬 Розмови з ШІ"))

    def children(self, code=""):
        """[(код, назва)] — що всередині розділу: головне меню → розділи → частини → окремі функції (з підказок кнопок)."""
        import re
        import button_hints
        if not code:
            out = list(self.TOP_EXTRA)
            for key, (title, _i, _p) in self.hubs().items():
                out.append((f"m:hub:{key}", re.sub(r"<[^>]+>", "", title)))
            return out
        if code.startswith("m:hub:"):
            parts = (self.hubs().get(code[6:]) or ("", "", []))[2]
            return [(d, re.sub(r"<[^>]+>", "", h)) for h, d, _n, _m in parts if not d.startswith("help:")]
        out, seen = [], set()
        for d, hint in button_hints.H.items():
            if d != code and d.startswith(code + ":") and not re.search(r":\d", d) and d not in seen and len(d) <= 44:
                rest = d[len(code) + 1:]
                if ":" in rest and any(x[0] == code + ":" + rest.split(":")[0] for x in out):
                    continue  # глибші — всередині свого підпункту
                seen.add(d)
                out.append((d, hint.split(":")[0].split(" — ")[0][:38]))
        return out[:40]

    def parent(self, code):
        if not code or code.startswith("m:hub:") or code in dict(self.TOP_EXTRA):
            return ""
        hub = self._hub_of(code)
        for key, (_t, _i, parts) in self.hubs().items():
            if any(d == code for _h, d, _n, _m in parts):
                return f"m:hub:{key}"
        p = code.rsplit(":", 1)[0]
        return p if p.count(":") >= 1 and p != "m" else (hub or "")

    def _hub_of(self, data):
        for key, (_t, _i, parts) in self.hubs().items():
            for _h, d, _n, _m in parts:
                if data == d or data.startswith(d + ":"):
                    return f"m:hub:{key}"
        return None

    def perm(self, uid, data):
        """-> full | limit | deny для кнопки data."""
        if not uid or self.is_staff(uid) or not data:
            return "full"
        r = self.rec(uid)
        if not r["gp"] and any(data == p or data.startswith(p + ":") for p in GP_PREFIXES):
            return "deny"
        best = self._match(r["rules"], data)
        if best is None and not str(uid).startswith("team"):  # 👥 своє правило людини важливіше; інакше — правила її команд (найсуворіше)
            order = {"full": 0, "limit": 1, "deny": 2}
            for tk in self.teams(uid):
                st = self._match(self.rec(tk)["rules"], data)
                if st and (best is None or order[st] > order[best]):
                    best = st
        return best or "full"

    def _match(self, rules, data):
        best, blen = None, -1
        for pref, st in rules.items():
            if (data == pref or data.startswith(pref + ":")) and len(pref) > blen:
                best, blen = st, len(pref)
        if best is None:
            hub = self._hub_of(data)
            best = rules.get(hub) if hub else None
        return best

    def section_state(self, uid, code):
        """Власний стан пункту; якщо не задано — успадкований від розділу (показується як у розділу)."""
        r = self.rec(uid)
        if code in r["rules"]:
            return r["rules"][code]
        return self.perm(uid, code)

    def cycle(self, uid, code):
        """✅ → ⚠️ → 🚫 → ✅ від того, що людина бачить зараз; збіг з успадкованим — окреме правило не потрібне."""
        st = NEXT[self.section_state(uid, code)]
        r = self.rec(uid)
        r["rules"].pop(code, None)
        self.save(uid, r)
        inherited = self.perm(uid, code)
        if st != inherited:
            r["rules"][code] = st
            self.save(uid, r)
        return st

    # ----- команди
    def cmd_allowed(self, uid, cmd):
        if not uid or self.is_staff(uid):
            return True
        r = self.rec(uid)
        cmd = (cmd or "").lower()
        if not r["gp"] and cmd in GP_COMMANDS:
            return False
        if not str(uid).startswith("team") and any(cmd in self.rec(tk)["cmds"] for tk in self.teams(uid)):
            return False  # 👥 закрито для всієї команди
        return cmd not in r["cmds"]

    def toggle_cmd(self, uid, cmd):
        r = self.rec(uid)
        if cmd in r["cmds"]:
            r["cmds"].remove(cmd)
        else:
            r["cmds"].append(cmd)
        self.save(uid, r)
        return cmd not in r["cmds"]

    def move(self, old_key, uid):
        """Права, призначені заздалегідь (за @ніком чи ID до схвалення), переходять до людини."""
        d = self._all()
        rec = d.pop(str(old_key).lower(), None) or d.pop(str(old_key), None)
        if rec and str(uid) not in d:
            d[str(uid)] = rec
            self.kv_set("roles", json.dumps(d, ensure_ascii=False))

    def can_edit(self, editor, target):
        """Хто кого може обмежувати: власник і співвласники — усіх, крім власника; адміністратори — лише користувачів."""
        if not editor or editor == target:
            return False
        er, tr = self.role(editor), self.role(target)
        if tr == "owner":
            return False
        if er in ("owner", "coowner"):
            return True
        return er == "admin" and tr == "user"

    def can_set_role(self, editor, target):
        """Ролі змінюють лише власник і співвласники."""
        return self.is_staff(editor) and self.role(target) != "owner" and editor != target

    def summary(self, uid):
        r = self.rec(uid)
        role = self.role(uid)
        if role in ("owner", "coowner"):
            return f"{ROLES[role]} · усі права"
        deny = sum(1 for v in r["rules"].values() if v == "deny")
        lim = sum(1 for v in r["rules"].values() if v == "limit")
        return (f"{ROLES[role]} · 🌱 GreenPost: {'так' if r['gp'] else 'ні'} · закрито розділів {deny}, обмежено {lim}"
                + (f", команд закрито {len(r['cmds'])}" if r["cmds"] else ""))
