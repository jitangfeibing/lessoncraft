import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import quiz_media
import svg_rasterizer as raster


SVG = '<svg viewBox="0 0 400 240"><rect x="100" y="50" width="200" height="140" fill="red"/></svg>'


class RasterTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(quiz_media, "IMAGES", self.folder))

    def test_clean(self):
        clean = raster.sanitize_svg('''<svg width="320px" height="120" viewBox="0 0 -1 0" onload="bad()">
          <script>bad()</script><iframe/><foreignObject><text>bad()</text></foreignObject>
          <image href="https://bad"/><style>@import "http://bad"</style>
          <path onclick="bad()" style="stroke:blue;fill:url(https://bad)" d="M1 2L3 4" marker-end="url(#end)"/>
          <text fill="javascript:bad()" font-family="bad">中文</text></svg>''')
        for danger in ("bad", "script", "onload", "onclick", "foreignObject", "iframe", "javascript:"):
            self.assertNotIn(danger, clean)
        root = ET.fromstring(clean)
        self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")
        self.assertEqual(list(map(float, root.get("viewBox").split())), [0, 0, 320, 120])
        self.assertEqual(root.get("font-family"), "Microsoft YaHei, SimHei, sans-serif")
        self.assertEqual(root[0].get("fill"), "white")
        self.assertEqual(root[1].get("marker-end"), "url(#end)")
        self.assertEqual(root[1].get("stroke"), "blue")
        for bad in ("<svg>", "<html/>", '<!DOCTYPE svg><svg/>', '<svg viewBox="0 0 99999 99999"/>'):
            with self.assertRaises(raster.SvgRenderError):
                raster.sanitize_svg(bad)

    def check_png(self, output):
        self.assertEqual((416, 296), (output["width"], output["height"]))
        self.assertEqual(self.folder / output["asset"], Path(output["path"]))
        with Image.open(output["path"]) as image:
            self.assertEqual(image.format, "PNG")
            self.assertEqual(image.getpixel((100, 100)), (255, 0, 0))

    @patch.object(raster, "_browser", return_value="msedge")
    def test_crop_hash_and_scale(self, _):
        def screenshot(command, **kwargs):
            self.assertIn("--disable-crash-reporter", command)
            self.assertIn("--noerrdialogs", command)
            self.assertIn("--force-device-scale-factor=2", command)
            self.assertIn("--window-size=400,240", command)
            path = next(arg.split("=", 1)[1] for arg in command if arg.startswith("--screenshot="))
            image = Image.new("RGB", (800, 480), "white")
            ImageDraw.Draw(image).rectangle((200, 100, 599, 379), fill="red")
            image.save(path)

        with patch.object(subprocess, "run", side_effect=screenshot):
            output = raster.render_svg(SVG)
            self.check_png(output)
            self.assertEqual(output, raster.render_svg(SVG))
            self.assertEqual(1, len(list(self.folder.iterdir())))

    def test_missing_and_timeout(self):
        with patch.object(raster, "_browser", return_value=None), self.assertRaisesRegex(raster.SvgRenderError, "Edge"):
            raster.render_svg(SVG)
        with patch.object(raster, "_browser", return_value="msedge"), \
                patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("msedge", 15)), \
                self.assertRaisesRegex(raster.SvgRenderError, "超时"):
            raster.render_svg(SVG)

    @unittest.skipUnless(raster._browser(), "未安装 Edge 或 Chrome")
    @unittest.skipUnless(os.getenv("LESSONCRAFT_TEST_BROWSER") == "1", "真实浏览器测试需设置 LESSONCRAFT_TEST_BROWSER=1")
    def test_browser(self):
        self.check_png(raster.render_svg(SVG))
