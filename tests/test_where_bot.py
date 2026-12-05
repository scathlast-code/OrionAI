"""👁 Де бот бере участь: звірка з Telegram — роль, кількість людей, чи бачить усе; вийшов — позначається."""
import asyncio
import sqlite3
from types import SimpleNamespace as N

from community import Community


class FakeBot:
    id = 99

    def __init__(self, chats):
        self.chats = chats  # id -> (title, type, status)

    async def get_me(self):
        return N(id=99, can_read_all_group_messages=False)

    async def get_chat(self, cid):
        if cid not in self.chats:
            raise RuntimeError("chat not found")
        t, k, _s = self.chats[cid]
        return N(title=t, type=k, username=None, invite_link=None)

    async def get_chat_member(self, cid, uid):
        if cid not in self.chats:
            raise RuntimeError("Forbidden")
        st = self.chats[cid][2]
        return N(status=st, can_delete_messages=st == "administrator")

    async def get_chat_member_count(self, cid):
        return 12


def test_verify_and_screen(tmp_path):
    db = lambda: (lambda c: (setattr(c, "row_factory", sqlite3.Row), c)[1])(sqlite3.connect(tmp_path / "b.db"))
    cm = Community(db, lambda: [1])
    cm.bot = FakeBot({-1001: ("Контент Грін Пост", "supergroup", "member"), -1002: ("GreenPost", "channel", "administrator")})
    cm.register("tg", -1003, "Старий чат", "group")  # бота там уже немає
    cm.extra_ids = lambda: [-1001]  # редакційний чат, якого реєстр ще не знав
    asyncio.run(cm.verify_all())
    cm.extra_ids = lambda: [-1001, -1002]
    asyncio.run(cm.verify_all())
    text, rows = cm.scr_where()
    assert "Контент Грін Пост" in text and "учасник" in text and "👤 12" in text and "бачить лише команди" in text
    assert "GreenPost" in text and "адмін" in text
    assert "Колись був" in text and "Старий чат" in text
    assert rows[0][0][1] == "m:cm:whv"
