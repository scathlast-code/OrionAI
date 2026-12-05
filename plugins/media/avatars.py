"""👤 Аватарки (звичайна й новорічна — разом) і 🖼 обкладинки: готові з лого, свої, згенеровані ШІ; редагування в боті
й застосунку (✍️ редактор написів і лого), рамка кольору бренду, файли під усі мережі, 🎨 передача в Canva."""
from __future__ import annotations

import io
import logging
import zipfile

log = logging.getLogger("orion.plugins.media.avatars")

BRAND_GREEN = (39, 112, 85)    # #277055
BRAND_LIGHT = (147, 208, 155)  # #93D09B
STYLE = (", flat modern illustration, brand colours dark green #277055, light green #93D09B and white, clean background, "
         "centered subject, no text, no letters, no watermark")


def square_pad(data, px=720, pad=0.04):
    """Будь-яке зображення → квадрат px×px з білими полями (коло соцмережі не обріже краї)."""
    from PIL import Image
    im = Image.open(io.BytesIO(data)).convert("RGB")
    side = int(max(im.size) * (1 + pad))
    sq = Image.new("RGB", (side, side), (255, 255, 255))
    sq.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
    out = io.BytesIO()
    sq.resize((px, px), Image.LANCZOS).save(out, "PNG")
    return out.getvalue()


def ring(data, color=BRAND_GREEN, width=0.045):
    """Кільце кольору бренду по краю кола аватарки."""
    from PIL import Image, ImageDraw
    im = Image.open(io.BytesIO(data)).convert("RGB")
    w = max(4, int(im.width * width))
    d = ImageDraw.Draw(im)
    d.ellipse((w // 2, w // 2, im.width - w // 2 - 1, im.height - w // 2 - 1), outline=color, width=w)
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def resized(data, px):
    from PIL import Image
    out = io.BytesIO()
    Image.open(io.BytesIO(data)).convert("RGB").resize((px, px), Image.LANCZOS).save(out, "PNG")
    return out.getvalue()


class AvatarUI:
    def av_state(self, chat):
        st = self.__dict__.setdefault("_av", {})
        return st.setdefault(chat, {"variant": "base", "src": None, "ring": 0, "img": None})

    def av_image(self, chat):
        from .maker import make_avatar
        s = self.av_state(chat)
        base = s["src"] or make_avatar(s["variant"], 720)
        return ring(base, BRAND_GREEN if s["variant"] != "ny" else (178, 34, 34)) if s["ring"] else base

    def av_screen(self, chat, note=""):
        s = self.av_state(chat)
        on = lambda k: "● " if (s["variant"] == k and not s["src"]) else ""  # noqa: E731
        src = ("ваше фото" if s["src"] == s.get("own") else "згенерована ШІ") if s["src"] else \
            ("новорічна з лого" if s["variant"] == "ny" else "звичайна з лого")
        t = ("👤 <b>Аватарки</b>\n\nОснова: <b>" + src + "</b>" + (" · кільце кольору бренду" if s["ring"] else "")
             + "\n\nОберіть основу (звичайну чи новорічну з лого, своє фото або згенеруйте нову), змініть її — "
               "у редакторі (текст, лого, шаблони — і в боті, і в застосунку) чи в Canva — і заберіть файли під усі мережі: "
               "Facebook 720×720 · X 400×400 · TikTok 720×720 · Tumblr 512×512." + (f"\n\n{note}" if note else ""))
        rows = [[(on("base") + "🌿 Звичайна", self.cb("av", "v", "base")), (on("ny") + "🎄 Новорічна", self.cb("av", "v", "ny"))],
                [("📤 Своє фото", self.cb("av", "own")), ("🎨 Згенерувати нову", self.cb("av", "gen"))],
                [("✍️ Текст і лого на аватарку", self.cb("av", "ed")), (("✅" if s["ring"] else "⬜") + " Кільце бренду", self.cb("av", "ring"))],
                [("👁 Показати аватарку", self.cb("av", "show")), ("📦 Аватарки для всіх мереж", self.cb("av", "zip"))],
                [("🎨 Аватарку в Canva", self.cb("av", "canva"))],
                [("🖼 Обкладинки", self.cb("cov")), ("« Створити", "m:hub:cr")]]
        return t, rows

    async def av_send(self, chat, caption="👤 Аватарка"):
        img = self.av_image(chat)
        t, rows = self.av_screen(chat)
        m = await self.host.bot().send_photo(chat, io.BytesIO(img), caption=caption, reply_markup=self.host.extra["kb"](rows))
        return m

    async def av_file(self, msg):
        """📤 своє фото як основа аватарки."""
        f = msg.photo[-1] if msg.photo else (msg.document if msg.document and (msg.document.mime_type or "").startswith("image/") else None)
        if not f:
            await msg.reply_text("Потрібне фото (або картинка файлом).")
            return True
        data = bytes(await (await f.get_file()).download_as_bytearray())
        s = self.av_state(msg.chat_id)
        s["src"] = s["own"] = square_pad(data)
        await self.av_send(msg.chat_id, "👤 Ваше фото як аватарка (з полями, щоб коло не обрізало)")
        return True

    async def av_generate(self, chat, prompt, cover=False):
        import media as core
        w, h = (1640, 624) if cover else (1024, 1024)
        data, _pid, _err = await core.generate_image(prompt.strip() + STYLE, w, h)
        return data

    async def to_canva(self, chat, data, name):
        """🎨 Файл — у Canva (вивантаження за посиланням на сервер бота). → текст для людини."""
        import canva
        if not (canva.configured() and canva.connected()):
            return "🎨 Canva не підключено: 🔗 Сервіси → Canva. Поки — заберіть файл і завантажте в Canva вручну."
        from pathlib import Path
        import tempfile
        base = (self.host.extra.get("public_base") or (lambda: ""))() or ""
        tmp = Path(tempfile.mkdtemp()) / name
        tmp.write_bytes(data)
        served = self.keep(tmp)
        if not (base and served):
            return "🎨 Не вдалося дати Canva посилання на файл (немає публічної адреси бота)."
        url = base.rstrip("/") + served["url"]
        tools = {t.name for t in await canva.list_tools()}
        for tool, args in (("upload-asset-from-url", {"url": url, "name": name}), ("import-design-from-url", {"url": url, "name": name})):
            if tool in tools:
                try:
                    text, urls = await canva.call_tool(tool, args)
                    link = next((u for u in urls if "canva.com" in u), "")
                    return "🎨 Передав у Canva" + (f": {link}" if link else " — шукайте у «Завантаженнях» Canva.")
                except Exception as exc:  # noqa: BLE001
                    log.info("canva %s", tool, exc_info=True)
                    last = str(exc)[:150]
        return "🎨 Canva не прийняла файл" + (f": {last}" if "last" in locals() else " — немає інструмента вивантаження.")

    async def av_route(self, chat, x, y):
        from .maker import AVATARS
        s = self.av_state(chat)
        if x == "v" and y in ("base", "ny"):
            s["variant"], s["src"] = y, None
            await self.av_send(chat, "👤 Аватарка GreenPost" + (" · новорічна" if y == "ny" else ""))
            return None, None
        if x == "own":
            self.armed[chat] = "avimg"
            return None, ("📤 Надішліть фото — зроблю з нього аватарку (квадрат з полями, щоб коло соцмережі не обрізало).",
                          [[("« Аватарки", self.cb("av"))]])
        if x == "gen":
            self.ask(chat, "avgen", None)
            return None, ("🎨 Опишіть, що має бути на аватарці (напр. «зелена планета в долонях», «сніжинка з листя»). "
                          "Бот згенерує картинку у фірмових кольорах GreenPost.", [[("« Аватарки", self.cb("av"))]])
        if x == "ring":
            s["ring"] = 0 if s["ring"] else 1
            await self.av_send(chat, "👤 Аватарка" + (" з кільцем бренду" if s["ring"] else ""))
            return None, None
        if x == "show":
            await self.av_send(chat)
            return None, None
        if x == "zip":
            img = self.av_image(chat)
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                for k, (_n, px) in AVATARS.items():
                    z.writestr(f"greenpost-avatar-{k}-{px}.png", resized(img, px))
            await self.host.bot().send_document(chat, io.BytesIO(buf.getvalue()), filename="greenpost-avatars.zip",
                                                caption="📦 Facebook 720×720 · X 400×400 · TikTok 720×720 · Tumblr 512×512 (PNG)")
            return "📦 Надіслав", None
        if x == "ed":  # ✍️ той самий редактор написів і лого, що для фото (працює і в боті, і в застосунку)
            m = await self.host.bot().send_photo(chat, io.BytesIO(self.av_image(chat)), caption="✍️ Аватарка — у редактор")
            ph = m.photo[-1]
            self.cap_new(chat, ("file", ph.file_id, "avatar.png", ph.file_size or 0, m.message_id, "photo"))
            return None, self.cap_screen(chat)
        if x == "canva":
            return await self.to_canva(chat, self.av_image(chat), "greenpost-avatar.png"), None
        return None, self.av_screen(chat)

    async def av_gen_text(self, chat, text):
        s = self.av_state(chat)
        try:
            data = await self.av_generate(chat, text)
        except Exception as exc:  # noqa: BLE001
            return f"⚠️ Не вдалося згенерувати: {str(exc)[:150]}", self.av_screen(chat)
        s["src"] = square_pad(data)
        await self.av_send(chat, "🎨 Нова аватарка (ШІ). Можна змінити в редакторі, додати кільце чи перенести в Canva.")
        return "🎨 Готово", None

    async def cov_gen_text(self, chat, text):
        try:
            data = await self.av_generate(chat, text, cover=True)
        except Exception as exc:  # noqa: BLE001
            return f"⚠️ Не вдалося згенерувати фон: {str(exc)[:150]}", self.cov_screen(chat)
        self.cov_state(chat)["bg"] = data
        await self.cov_send(chat, "🎨 Фон згенеровано ШІ.")
        return "🎨 Готово", None
