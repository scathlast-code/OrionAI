"""Серія репостів: один «ок» і лічильник у тому самому повідомленні, а не «ок» після кожного.
bot.py важкий для імпорту в тестах, тому беремо лише потрібні визначення з його вихідного коду."""
import ast
import asyncio
import pathlib
import time

SRC = pathlib.Path(__file__).resolve().parents[1] / "bot.py"


def _load():
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    keep = [n for n in tree.body if (isinstance(n, ast.Assign) and any(getattr(t, "id", "") in ("FWD_BURST", "FWD_GAP") for t in n.targets))
            or (isinstance(n, (ast.AsyncFunctionDef, ast.FunctionDef)) and n.name in ("_ack_forward", "_burst_edit"))]
    ns = {"asyncio": asyncio, "time": time, "log": __import__("logging").getLogger("t")}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(SRC), "exec"), ns)
    return ns


class Msg:
    def __init__(self, log):
        self.log = log

    async def reply_text(self, text, **kw):
        sent = Sent(text, self.log)
        self.log.append(("reply", text))
        return sent


class Sent:
    def __init__(self, text, log):
        self.text, self.log = text, log

    async def edit_text(self, text):
        self.text = text
        self.log.append(("edit", text))


def test_burst_gives_one_ok_and_a_counter():
    ns = _load()
    log = []
    msg = Msg(log)

    async def run():
        for _ in range(5):
            await ns["_ack_forward"](7, msg)
        await asyncio.sleep(4)  # останнє значення лічильника дописується з затримкою
    asyncio.run(run())
    replies = [t for k, t in log if k == "reply"]
    assert replies == ["ок"], log
    assert log[-1] == ("edit", "ок · репостів: 5"), log


def test_new_burst_after_gap_gets_new_ok():
    ns = _load()
    log = []
    msg = Msg(log)
    ns["FWD_BURST"][9] = {"msg": None, "n": 3, "t": time.time() - 1000, "edit": 0, "pending": False}

    async def run():
        await ns["_ack_forward"](9, msg)
    asyncio.run(run())
    assert [t for k, t in log if k == "reply"] == ["ок"]
