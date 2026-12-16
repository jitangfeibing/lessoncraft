"""将不可信 SVG 转为白底、双倍分辨率的 PNG。"""

import base64
import io
import math
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from fastapi import HTTPException, UploadFile
from PIL import Image, ImageChops

import quiz_media


class SvgRenderError(ValueError):
    pass


TAGS = set("""g defs rect circle ellipse line path polygon polyline text tspan marker
              clipPath linearGradient radialGradient stop pattern title desc""".split())
STYLE = set("""fill fill-rule fill-opacity stroke stroke-width stroke-opacity stroke-linejoin
               stroke-linecap stroke-dasharray stroke-dashoffset opacity font-size font-weight
               font-style text-anchor dominant-baseline alignment-baseline letter-spacing
               marker-start marker-mid marker-end clip-path stop-color stop-opacity color""".split())
ATTRS = STYLE | set("""id transform x y dx dy x1 y1 x2 y2 cx cy r rx ry width height d points
                       refX refY markerWidth markerHeight markerUnits orient viewBox offset
                       gradientUnits gradientTransform patternUnits patternTransform""".split())


def _viewbox(root):
    try:
        values = list(map(float, re.split(r"[\s,]+", root.get("viewBox", "").strip())))
        if len(values) == 4 and all(map(math.isfinite, values)) and min(values[2:]) > 0:
            return values
    except ValueError:
        pass

    def dimension(key, default):
        value = root.get(key, "").strip().removesuffix("px")
        if re.fullmatch(r"\d{1,5}(?:\.\d+)?", value):
            return float(value) or default
        return default

    return [0, 0, dimension("width", 640), dimension("height", 360)]


def sanitize_svg(svg: str) -> str:
    if len(svg) > 250_000 or re.search(r"<!\s*(?:DOCTYPE|ENTITY)", svg, re.I):
        raise SvgRenderError("SVG 过大或包含不允许的文档声明")
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as exc:
        raise SvgRenderError(f"SVG 格式错误：{exc}") from exc
    if root.tag.split("}")[-1] != "svg":
        raise SvgRenderError("缺少 SVG 根元素")
    x, y, w, h = _viewbox(root)
    if max(w, h) > 4096 or w * h > 4_000_000:
        raise SvgRenderError("SVG 画布过大，请缩小 viewBox")

    def clean(node, depth):
        if depth > 64:
            raise SvgRenderError("SVG 嵌套过深")
        node.tag = node.tag.split("}")[-1]
        attrs = node.attrib
        for part in attrs.pop("style", "").split(";"):
            key, _, value = part.partition(":")
            if key.strip() in STYLE:
                attrs[key.strip()] = value.strip()
        node.attrib = {key: value for key, value in attrs.items() if key in ATTRS and (
            re.fullmatch(r"url\(\s*#[\w.-]+\s*\)", value) or
            (re.fullmatch(r"[\w\s.,%#()+\-]*", value) and "url" not in value.lower())
        )}
        for child in list(node):
            if child.tag.split("}")[-1] in TAGS:
                clean(child, depth + 1)
            else:
                node.remove(child)

    clean(root, 0)
    root.attrib.update(xmlns="http://www.w3.org/2000/svg", width=str(math.ceil(w)), height=str(math.ceil(h)),
                       viewBox=" ".join(map(str, (x, y, w, h))))
    root.set("font-family", "Microsoft YaHei, SimHei, sans-serif")
    root.insert(0, ET.Element("rect", x=str(x), y=str(y), width=str(w), height=str(h), fill="white", stroke="none"))
    return ET.tostring(root, encoding="unicode")


def _browser():
    for folder in ("Program Files (x86)", "Program Files"):
        path = Path("C:/") / folder / "Microsoft/Edge/Application/msedge.exe"
        if path.is_file():
            return str(path)
    return shutil.which("msedge") or shutil.which("chrome")


def render_svg(svg: str) -> dict:
    clean = sanitize_svg(svg)
    browser = _browser()
    if not browser:
        raise SvgRenderError("未找到可用于绘图的 Edge 或 Chrome")
    root = ET.fromstring(clean)
    width, height = int(root.get("width")), int(root.get("height"))
    try:
        with TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            page = Path(folder) / "diagram.html"
            screenshot = Path(folder) / "diagram.png"
            # 以独立图片加载，避免 SVG 作为可执行页面运行。
            data = base64.b64encode(clean.encode()).decode()
            page.write_text('<body style="margin:0;overflow:hidden"><img src="data:image/svg+xml;base64,'
                            + data + '">', encoding="ascii")
            subprocess.run([browser, "--headless=new", "--no-first-run", "--no-default-browser-check",
                            "--disable-crash-reporter", "--disable-breakpad", "--noerrdialogs",
                            "--disable-background-networking", "--hide-scrollbars", "--force-device-scale-factor=2",
                            f"--user-data-dir={folder}/profile", f"--window-size={width},{height}",
                            f"--screenshot={screenshot}", page.as_uri()], check=True, timeout=15,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            with Image.open(screenshot) as image:
                if image.width < width * 2 or image.height < height * 2:
                    raise SvgRenderError("浏览器截图未覆盖双倍分辨率画布")
                image = image.crop((0, 0, width * 2, height * 2)).convert("RGB")
            bounds = ImageChops.invert(image).getbbox()
            if not bounds:
                raise SvgRenderError("SVG 渲染为空白，请检查图形坐标和颜色")
            left, top, right, bottom = bounds
            image = image.crop((max(0, left-8), max(0, top-8), min(image.width, right+8), min(image.height, bottom+8)))
            stream = io.BytesIO()
            image.save(stream, "PNG", dpi=(192, 192))
            stream.seek(0)
            asset = quiz_media.upload(UploadFile(file=stream))["asset"]
            return dict(asset=asset, width=image.width, height=image.height, path=str(quiz_media.IMAGES / asset))
    except subprocess.TimeoutExpired as exc:
        raise SvgRenderError("浏览器渲染 SVG 超时") from exc
    except subprocess.CalledProcessError as exc:
        raise SvgRenderError(f"浏览器渲染 SVG 失败，退出码 {exc.returncode}") from exc
    except HTTPException as exc:
        raise SvgRenderError(str(exc.detail)) from exc
    except OSError as exc:
        raise SvgRenderError(f"浏览器启动、截图或保存失败：{exc.strerror or type(exc).__name__}") from exc
