"""🖼 Обробка картинок прямо на сервері — без платних сервісів і без ключів (ідея з UDream).

• «⬆️ Upscale ×2» — збільшення вдвічі (Lanczos + легке підвищення різкості). Нових деталей не домальовує,
  зате безкоштовно й миттєво.
• «✂️ Без фону» — відділення предмета від фону (GrabCut з OpenCV, без ШІ). Найкраще — коли предмет у центрі
  й фон однорідний; на складних фото може взяти зайве — тоді чесно кажемо, чому.

Кожна помилка — ImgError з поясненням «чому» і «що зробити», щоб людина не бачила голе «не вдалося».
"""
from __future__ import annotations

import io

MAX_SIDE_UP = 2048      # більше — після ×2 вийде понад 4096 px: Telegram стисне, а пам'яті сервера шкода
MAX_SIDE_BG = 1600      # GrabCut на великих фото повільний — зменшуємо маску, а результат — у повному розмірі
MAX_PIXELS_IN = 40_000_000


class ImgError(Exception):
    def __init__(self, what, why, tip):
        super().__init__(f"{what}: {why}")
        self.what, self.why, self.tip = what, why, tip

    def html(self):
        return f"⚠️ <b>{self.what}</b>\n<i>Чому:</i> {self.why}\n<i>Що зробити:</i> {self.tip}"


def _open(data):
    from PIL import Image, UnidentifiedImageError
    if not data:
        raise ImgError("Немає картинки", "бот не отримав жодного файлу",
                       "надішліть фото (можна з підписом !bg чи !up) або дайте відповідь цією командою на фото")
    try:
        im = Image.open(io.BytesIO(bytes(data)))
        im.load()
    except (UnidentifiedImageError, OSError) as e:
        raise ImgError("Не зміг відкрити картинку", f"файл пошкоджений або формат незнайомий ({type(e).__name__})",
                       "надішліть JPG або PNG; фото з iPhone (HEIC) спершу збережіть як JPG") from e
    if im.width * im.height > MAX_PIXELS_IN:
        raise ImgError("Картинка завелика", f"{im.width}×{im.height} px — це понад 40 Мп, сервер може не витягти",
                       "зменште фото до ~4000 px по довшій стороні й надішліть знову")
    return im


def _png(im):
    out = io.BytesIO()
    im.save(out, "PNG", optimize=True)
    return out.getvalue()


def upscale2(data):
    """→ (байти PNG, підпис). Збільшує вдвічі кожну сторону."""
    from PIL import Image, ImageFilter
    im = _open(data)
    if max(im.size) > MAX_SIDE_UP:
        raise ImgError("Не став збільшувати", f"картинка вже {im.width}×{im.height} px — після ×2 буде понад 4096 px, "
                       "і Telegram усе одно її стисне", "надішліть її «📄 Файлом» — це вже найкраща якість")
    mode = "RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB"
    im = im.convert(mode)
    big = im.resize((im.width * 2, im.height * 2), Image.LANCZOS)
    big = big.filter(ImageFilter.UnsharpMask(radius=1.6, percent=60, threshold=2))
    return _png(big), f"⬆️ Upscale ×2: {im.width}×{im.height} → {big.width}×{big.height} px"


def remove_bg(data):
    """→ (байти PNG із прозорістю, підпис). Предмет шукаємо в центрі кадру."""
    import numpy as np
    try:
        import cv2
    except Exception as e:  # noqa: BLE001
        raise ImgError("Прибирання фону недоступне", "на сервері немає бібліотеки OpenCV",
                       "оновіть залежності (requirements.txt → opencv-python-headless) і перезапустіть бота") from e
    im = _open(data).convert("RGB")
    w, h = im.size
    if min(w, h) < 32:
        raise ImgError("Картинка замала", f"{w}×{h} px — тут нема чого відділяти", "надішліть більше фото")
    k = min(1.0, MAX_SIDE_BG / max(w, h))
    small = im.resize((max(1, int(w * k)), max(1, int(h * k)))) if k < 1 else im
    arr = cv2.cvtColor(np.array(small), cv2.COLOR_RGB2BGR)
    sh, sw = arr.shape[:2]
    mx, my = max(2, int(sw * 0.04)), max(2, int(sh * 0.04))
    mask = np.zeros((sh, sw), np.uint8)
    bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
    try:
        cv2.grabCut(arr, mask, (mx, my, sw - 2 * mx, sh - 2 * my), bgd, fgd, 5, cv2.GC_INIT_WITH_RECT)
    except cv2.error as e:
        raise ImgError("Не зміг відділити фон", "алгоритм не знайшов різниці між предметом і фоном",
                       "спробуйте фото, де предмет у центрі, а фон однотонний") from e
    fg = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 255, 0).astype("uint8")
    share = float(fg.mean()) / 255
    if share < 0.03:
        raise ImgError("Не знайшов предмет", "у центрі кадру майже все схоже на фон",
                       "наблизьте предмет, щоб він займав більшу частину кадру, і надішліть знову")
    if share > 0.97:
        raise ImgError("Не знайшов, де фон", "фон майже не відрізняється від предмета або предмет заповнює весь кадр",
                       "залиште навколо предмета трохи вільного місця й оберіть контрастніший фон")
    fg = cv2.GaussianBlur(fg, (5, 5), 0)
    from PIL import Image
    alpha = Image.fromarray(fg).resize((w, h), Image.LANCZOS)
    out = im.convert("RGBA")
    out.putalpha(alpha)
    bbox = alpha.point(lambda v: 255 if v > 20 else 0).getbbox()
    if bbox:
        out = out.crop(bbox)
    note = "✂️ Без фону (PNG з прозорістю)"
    if share > 0.85:
        note += "\n<i>Фон схожий на предмет — частину фону могло лишитись. Краще працює з однотонним фоном.</i>"
    return _png(out), note
