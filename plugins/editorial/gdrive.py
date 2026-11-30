"""✏️ Правка файлу звіту (.pptx у Google Диску) через сервісний акаунт — лише за командою людини в боті.
Ключ — у змінній Railway GOOGLE_SERVICE_ACCOUNT_JSON; файл треба поділити з адресою сервісного акаунта як «Редактор»."""
from __future__ import annotations

import io
import json
import re
import time
import zipfile
from html import escape as xesc

import httpx

_tok = {"v": "", "exp": 0}


async def token(client):
    from plugins.newsroom import gsheets as G
    if _tok["v"] and _tok["exp"] > time.time() + 60:
        return _tok["v"]
    c = G.creds()
    if not c:
        raise RuntimeError("немає GOOGLE_SERVICE_ACCOUNT_JSON у змінних Railway")
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    now = int(time.time())
    head = G._b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    body = G._b64(json.dumps({"iss": c["client_email"], "scope": "https://www.googleapis.com/auth/drive",
                              "aud": "https://oauth2.googleapis.com/token", "iat": now, "exp": now + 3600}).encode())
    key = serialization.load_pem_private_key(c["private_key"].encode(), password=None)
    sig = G._b64(key.sign(f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256()))
    r = await client.post("https://oauth2.googleapis.com/token",
                          data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": f"{head}.{body}.{sig}"})
    r.raise_for_status()
    _tok.update(v=r.json()["access_token"], exp=now + 3500)
    return _tok["v"]


async def download(fid):
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as cl:
        t = await token(cl)
        r = await cl.get(f"https://www.googleapis.com/drive/v3/files/{fid}", params={"alt": "media", "supportsAllDrives": "true"},
                         headers={"Authorization": f"Bearer {t}"})
        if r.status_code == 404:
            raise RuntimeError("сервісний акаунт не бачить файл — поділіться файлом з його адресою як «Редактор»")
        r.raise_for_status()
        return r.content


async def upload(fid, data):
    async with httpx.AsyncClient(timeout=120) as cl:
        t = await token(cl)
        r = await cl.patch(f"https://www.googleapis.com/upload/drive/v3/files/{fid}",
                           params={"uploadType": "media", "supportsAllDrives": "true"},
                           headers={"Authorization": f"Bearer {t}",
                                    "Content-Type": "application/vnd.openxmlformats-officedocument.presentationml.presentation"},
                           content=data)
        if r.status_code in (403, 404):
            raise RuntimeError("немає права редагувати файл — поділіться ним з адресою сервісного акаунта як «Редактор»")
        r.raise_for_status()


def slide_names(z):
    return sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=lambda n: int(re.findall(r"\d+", n)[0]))


def set_paragraphs(data: bytes, changes: dict) -> bytes:
    """changes: {номер непорожнього абзацу (як у parse_pptx, наскрізно по слайдах): новий текст} -> нові байти .pptx.
    Формат першого фрагмента абзацу зберігається; решта фрагментів абзацу очищується."""
    src = zipfile.ZipFile(io.BytesIO(data))
    names = slide_names(src)
    idx = [0]
    new_xml = {}

    def fix(m):
        para = m.group(0)
        texts = re.findall(r"<a:t>(.*?)</a:t>", para, re.S)
        if not "".join(texts).strip():
            return para
        k = idx[0]
        idx[0] += 1
        if k not in changes:
            return para
        first = [True]

        def rt(mm):
            if first[0]:
                first[0] = False
                return "<a:t>" + xesc(str(changes[k]), quote=False) + "</a:t>"
            return "<a:t></a:t>"
        return re.sub(r"<a:t>.*?</a:t>", rt, para, flags=re.S)

    for n in names:
        xml = src.read(n).decode("utf-8")
        new_xml[n] = re.sub(r"<a:p>.*?</a:p>", fix, xml, flags=re.S)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for it in src.infolist():
            dst.writestr(it, new_xml[it.filename].encode("utf-8") if it.filename in new_xml else src.read(it.filename))
    return out.getvalue()
