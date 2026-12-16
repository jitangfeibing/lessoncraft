import hashlib
import io
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import FileResponse
from PIL import Image

router = APIRouter(prefix="/quiz/media")
MEDIA = Path(os.getenv("LESSONCRAFT_MEDIA_DIR", Path(__file__).resolve().parents[1] / ".runtime" / "media"))
IMAGES = (MEDIA / "quiz" / "images").resolve()
ASSET = re.compile(r"[A-Za-z0-9._-]+\.(?:png|jpg|jpeg|webp)")
FORMATS = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}


@router.post("/upload")
def upload(file: UploadFile):
    data = file.file.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "配图不能超过 10 MB")
    try:
        with Image.open(io.BytesIO(data), formats=list(FORMATS)) as image:
            ext = FORMATS[image.format]
            image.verify()
        with Image.open(io.BytesIO(data), formats=list(FORMATS)) as image:
            image.load()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise HTTPException(415, "请上传有效的 PNG、JPEG 或 WebP 图片") from exc

    asset = f"{hashlib.sha256(data).hexdigest()[:24]}.{ext}"
    IMAGES.mkdir(parents=True, exist_ok=True)
    target = IMAGES / asset
    if not target.is_file():
        with NamedTemporaryFile(dir=IMAGES, delete=False) as temp:
            temp.write(data)
        try:
            os.replace(temp.name, target)
        finally:
            Path(temp.name).unlink(missing_ok=True)
    return {"asset": asset, "url": f"/api/quiz/media/images/{asset}"}


@router.get("/images/{asset}")
def read_image(asset: str):
    if not ASSET.fullmatch(asset):
        raise HTTPException(400, "配图名称无效")
    path = (IMAGES / asset).resolve()
    if path.parent != IMAGES or not path.is_file():
        raise HTTPException(404, "配图不存在")
    # Windows 的 MIME 注册表可能没有 WebP。
    subtype = "jpeg" if path.suffix == ".jpg" else path.suffix[1:]
    return FileResponse(path, media_type=f"image/{subtype}")
