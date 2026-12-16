import hashlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import quiz_media


def picture(fmt):
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "blue").save(buf, fmt)
    return buf.getvalue()


class QuizMediaTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.images = Path(temp.name) / "images"
        self.enterContext(patch.object(quiz_media, "IMAGES", self.images))
        app = FastAPI()
        app.include_router(quiz_media.router)
        self.client = TestClient(app)

    def upload(self, data, name="figure.png"):
        return self.client.post("/quiz/media/upload", files={"file": (name, data)})

    def test_upload_and_read(self):
        for fmt, ext in (("PNG", "png"), ("JPEG", "jpg"), ("WEBP", "webp")):
            with self.subTest(fmt=fmt):
                data = picture(fmt)
                asset = hashlib.sha256(data).hexdigest()[:24] + "." + ext
                result = self.upload(data, "a." + ext)
                url = "/quiz/media/images/" + asset
                self.assertEqual(result.json(), {"asset": asset, "url": "/api" + url})
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.content, data)
                self.assertEqual(response.headers["content-type"], "image/" + fmt.lower())

    def test_deduplicate_by_content(self):
        data = picture("PNG")
        self.assertEqual(self.upload(data).json(), self.upload(data, "other.png").json())
        self.assertEqual(len(list(self.images.iterdir())), 1)

    def test_reject_invalid_images(self):
        for data in (b"not a picture", picture("GIF"), picture("PNG")[:40]):
            self.assertEqual(self.upload(data).status_code, 415)
        self.assertFalse(self.images.exists())

    def test_reject_traversal_and_missing_files(self):
        self.images.mkdir()
        (self.images.parent / "outside.png").write_bytes(picture("PNG"))
        for name in ("..%5Coutside.png", "..%2Foutside.png", "x.svg", "x.png%00"):
            self.assertIn(self.client.get("/quiz/media/images/" + name).status_code, (400, 404))
        self.assertEqual(self.client.get("/quiz/media/images/missing.png").status_code, 404)
