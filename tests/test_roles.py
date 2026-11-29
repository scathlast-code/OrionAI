import roles as R


def make():
    store = {}
    hubs = {"zap": ("📓 Записник", "", [("📝 Нотатки", "m:nt", 0, 0)]), "nr": ("📰 Новинарня", "", [("🔗 UTM", "m:utm", 0, 0)])}
    return R.Roles(store.get, store.__setitem__, lambda: [1, 2], lambda: hubs)


def test_roles_perms_and_editing():
    r = make()
    assert r.role(1) == "owner" and r.role(2) == "coowner" and r.role(5) == "admin"
    r.set(6, role="user")
    assert r.can_edit(5, 6) and not r.can_edit(6, 5) and not r.can_edit(5, 1) and r.can_edit(2, 5)
    assert r.can_set_role(1, 5) and not r.can_set_role(5, 6)
    assert r.perm(6, "m:nt") == "full"
    r.cycle(6, "m:hub:zap")
    assert r.perm(6, "m:nt") == "limit"
    r.cycle(6, "m:hub:zap")
    assert r.perm(6, "m:nt:x") == "deny" and r.perm(1, "m:nt") == "full"
    r.set(6, gp=False)
    assert r.perm(6, "m:utm") == "deny" and not r.cmd_allowed(6, "utm")
    r.set(7, role="coowner")
    assert r.staff_ids() == [1, 2, 7] and r.is_staff(7)
