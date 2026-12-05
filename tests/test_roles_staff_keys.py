import json

from roles import Roles


def test_staff_ids_skip_nick_keys():
    store = {"roles": json.dumps({"@alexvagrant": {"role": "coowner"}, "555": {"role": "coowner"}})}
    r = Roles(store.get, store.__setitem__, lambda: [1], lambda: {})
    assert r.staff_ids() == [1, 555]  # раніше int("@alexvagrant") валив увесь список співвласників
