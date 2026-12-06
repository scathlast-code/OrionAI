import personal_memory as PM


def test_learn_remember_and_forget():
    m, note = PM.learn(None, "Запам'ятай, що я веду канал GreenPost")
    assert m and "GreenPost" in m["facts"][0] and note
    m2, _ = PM.learn(m, "забудь про GreenPost")
    assert m2 is not None and m2["facts"] == []


def test_rule_goes_to_rules():
    m, _ = PM.learn(None, "запамʼятай: завжди відповідай українською без води")
    assert m["rules"] and not m["facts"]


def test_off_means_no_prompt_and_no_learning():
    m = PM.norm({"on": False, "facts": ["x y z w"]})
    assert PM.prompt_block(m) == ""
    assert PM.learn(m, "запам'ятай що я люблю ліс")[0] is None


def test_plain_message_not_learned():
    assert PM.learn(None, "Що таке ліс?")[0] is None


def test_prompt_block_picks_relevant_facts():
    facts = [f"факт номер {i} про різне" for i in range(30)] + ["улюблене дерево дуб"]
    blk = PM.prompt_block({"facts": facts, "core": "редактор"}, "яке дерево посадити")
    assert "дуб" in blk and "редактор" in blk and blk.count("•") <= 12


def test_non_personal_remember_is_left_to_notes():
    assert PM.learn(None, "запам'ятай номер квитанції 12345")[0] is None
    assert PM.learn(None, "запам'ятай, що мій кіт — Мурчик")[0] is not None
