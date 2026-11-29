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
    def __init__(self, kv_get, kv_set, owners, hubs):
        self.kv_get, self.kv_set, self.owners, self.hubs = kv_get, kv_set, owners, hubs

    # ----- зберігання
    def _all(self):
        try:
            return json.loads(self.kv_get("roles") or "{}")
        except ValueError:
            return {}

    def rec(self, uid):
        r = self._all().get(str(uid)) or {}
        # типово — адміністратор без обмежень (як було «усім учасникам — усе»); власник може понизити й обмежити
        return {"role": r.get("role") or "admin", "rules": dict(r.get("rules") or {}), "cmds": list(r.get("cmds") or []),
                "gp": r.get("gp", True), "vis": r.get("vis") or "hide"}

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
        extra = [int(k) for k, v in self._all().items() if (v or {}).get("role") == "coowner" and int(k) not in owners]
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
        rules = r["rules"]
        best, blen = None, -1
        for pref, st in rules.items():
            if (data == pref or data.startswith(pref + ":")) and len(pref) > blen:
                best, blen = st, len(pref)
        if best is None:
            hub = self._hub_of(data)
            best = rules.get(hub) if hub else None
        return best or "full"

    def section_state(self, uid, code):
        r = self.rec(uid)
        if not r["gp"] and any(code == p or code.startswith(p + ":") for p in GP_PREFIXES):
            return "deny"
        return r["rules"].get(code, "full")

    def cycle(self, uid, code):
        r = self.rec(uid)
        st = NEXT[r["rules"].get(code, "full")]
        if st == "full":
            r["rules"].pop(code, None)
        else:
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
        return cmd not in r["cmds"]

    def toggle_cmd(self, uid, cmd):
        r = self.rec(uid)
        if cmd in r["cmds"]:
            r["cmds"].remove(cmd)
        else:
            r["cmds"].append(cmd)
        self.save(uid, r)
        return cmd not in r["cmds"]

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
