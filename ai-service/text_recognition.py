import base64
import io
import os
import shutil
import subprocess
import tempfile
from contextlib import aclosing
from pathlib import Path
from threading import Lock

from fastapi import HTTPException
from pypdfium2 import PdfDocument
from starlette.concurrency import run_in_threadpool

import teaching_chat
from model_api import VISION_SUPPORTED


PDFIUM_LOCK = Lock()


def can_recognize() -> bool:
    return bool(VISION_SUPPORTED or os.getenv("OCR_COMMAND") or shutil.which("tesseract"))


def render_pdf_page(data: bytes, index: int) -> bytes:
    # PDFium 的渲染调用需要串行，扫描件缩放后再转交 OCR。
    with PDFIUM_LOCK, PdfDocument(data) as document:
        page = document[index]
        bitmap = page.render(scale=min(2.5, 1800 / max(page.get_size())))
        output = io.BytesIO()
        bitmap.to_pil().save(output, format="PNG")
        return output.getvalue()


def local_ocr(data: bytes, suffix: str) -> str:
    command = os.getenv("OCR_COMMAND") or shutil.which("tesseract")
    if not command:
        raise HTTPException(422, "图片文字识别需要配置支持视觉的模型或 Tesseract。也可以手动录入原文。")
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / ("scan" + suffix)
        source.write_bytes(data)
        return subprocess.check_output(
            [command, str(source), "stdout", "-l", os.getenv("OCR_LANG", "chi_sim+eng")],
            timeout=30,
        ).decode("utf-8")


async def recognize_image(data: bytes, suffix: str) -> str:
    if not VISION_SUPPORTED or os.getenv("OCR_COMMAND"):
        return await run_in_threadpool(local_ocr, data, suffix)
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(413, "请将需要模型识别的图片压缩至 5 MB 以内")
    mime = {".png": "png", ".webp": "webp"}.get(suffix, "jpeg")
    image = f"data:image/{mime};base64," + base64.b64encode(data).decode("ascii")
    reply = teaching_chat.model_reply(
        {"image": image, "thinking": False, "webSearch": False}, [],
        guide="按阅读顺序逐字转写图片中的文字并保留原有换行。看不清的字标为【待核】。直接输出原文。",
    )
    async with aclosing(reply):
        text = "".join([delta async for delta in reply if delta is not None]).strip()
    return text
