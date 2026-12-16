"""题库共用的 Word 文档读取、媒体过滤与题目元数据。"""

import hashlib
import io
import json
import posixpath
import re
import unicodedata
from collections import Counter
from pathlib import Path
from urllib.parse import unquote
from zipfile import ZipFile

from lxml import etree as ET
from PIL import Image

from mtef_latex import mtef_to_latex, omml_to_latex

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
IMAGE = re.compile(r"!\[配图\]\(([a-f0-9]{64}\.(?:png|jpg))\)")
WATERMARK_HASH_PREFIXES = (
    "ab8e14b3a9bcb80ee2939690",
    "9dcaa6c955c4aa487e113e54",
    "8f958c184455a16b2543ce54",
)
ERROR = re.compile(r"⟦错误(\d+)⟧")
CHINESE = "一二三四五六七八九十"
WATERMARK = re.compile("zxxk|学科网", re.I)


def _val(node, name, default=""):
    child = node.find(W + name)
    return child.get(W + "val", default) if child is not None else default


class _Numbering:
    def __init__(self, root):
        self.levels = {}
        self.counts = {}
        definitions = {a.get(W + "abstractNumId"): a for a in root.findall(W + "abstractNum")}
        for num in root.findall(W + "num"):
            abstract = definitions.get(_val(num, "abstractNumId"))
            if abstract is None:
                continue
            for level in abstract.findall(W + "lvl"):
                index = level.get(W + "ilvl", "0")
                override = num.find(f"{W}lvlOverride[@{W}ilvl='{index}']")
                start = _val(level, "start", "1")
                if override is not None:
                    if override.find(W + "lvl") is not None:
                        level = override.find(W + "lvl")
                    start = _val(override, "startOverride", _val(level, "start", start))
                self.levels[num.get(W + "numId"), int(index)] = (
                    int(start), _val(level, "numFmt", "decimal"), _val(level, "lvlText", "%1."))

    def prefix(self, props):
        num = _val(props, "numId")
        level = int(_val(props, "ilvl", "0"))
        key = num, level
        if key not in self.levels or num == "0":
            return ""
        start, fmt, pattern = self.levels[key]
        self.counts[key] = self.counts.get(key, start - 1) + 1
        for deeper in range(level + 1, 9):
            self.counts.pop((num, deeper), None)
        if fmt in ("bullet", "none"):
            return ""

        def label(match):
            ref = num, int(match[1]) - 1
            initial, style, _ = self.levels.get(ref, (1, "decimal", ""))
            value = self.counts.get(ref, initial)
            if style.startswith("chineseCounting") and 0 < value < 100:
                tens, ones = divmod(value, 10)
                return ((CHINESE[tens-1] if tens > 1 else "") + ("十" if tens else "")
                        + (CHINESE[ones-1] if ones else ""))
            if style in ("upperLetter", "lowerLetter") and 1 <= value <= 26:
                return chr(ord("A" if style == "upperLetter" else "a") + value - 1)
            return str(value)

        return re.sub(r"%([1-9])", label, pattern)


def _frame_rows(body):
    """转换版试卷把同一行拆成几个并列文本框，按左栏的实际行距归并右栏。"""
    rows = []
    previous = None
    left = None
    bottom = 0
    for node in body:
        frame = node.find(f"{W}pPr/{W}framePr")
        spacing = node.find(f"{W}pPr/{W}spacing")
        pos = (frame.get(W + "x", ""), frame.get(W + "y", "")) if frame is not None else None
        if (not pos or not all(s.isdigit() for s in pos) or spacing is None
                or spacing.get(W + "lineRule") != "exact"):
            for _, row in rows:
                yield from row
            rows.clear()
            previous = None
            yield node
            continue
        x, y = map(int, pos)
        if pos == previous:
            top = bottom + int(spacing.get(W + "before", 0))
        else:
            top = y
        bottom = top + int(spacing.get(W + "line", 0))
        previous = pos
        if rows and x > int(left[0]):
            # 允许不同字号的栏顶存在少量偏移（Word 坐标单位为 1/20 磅）。
            row = next((r for height, r in rows if abs(height - top) <= 30), None)
            if row:
                row.append(node)
                continue
        if rows and pos != left:
            for _, row in rows:
                yield from row
            rows.clear()
        left = pos
        rows.append((top, [node]))
    for _, row in rows:
        yield from row


class _Document:
    def __init__(self, archive, media_dir):
        self.zip = archive
        self.media = Path(media_dir) if media_dir else None
        self.stats = Counter()
        self.errors = []
        self.targets = {}
        self.image_names = {}
        self.wide_images = set()
        self.decorations = set()
        self.filtered = Counter()
        self.excluded = set()
        self.numbering = _Numbering(self.xml("word/numbering.xml")) if "word/numbering.xml" in archive.namelist() else None
        rels = "word/_rels/document.xml.rels"
        if rels in archive.namelist():
            for rel in self.xml(rels):
                if rel.get("TargetMode") != "External":
                    path = posixpath.join("/word", unquote(rel.get("Target")))
                    self.targets[rel.get("Id")] = posixpath.normpath(path).lstrip("/")

    def xml(self, name):
        return ET.fromstring(self.zip.read(name), ET.XMLParser(resolve_entities=False, no_network=True))

    def error(self, message):
        self.errors.append(message)
        return f"⟦错误{len(self.errors) - 1}⟧"

    def formula(self, kind, result):
        text, warnings = result
        self.stats[kind] += 1
        if warnings:
            self.stats[kind + "Failed"] += 1
            return self.error("；".join(warnings))
        return "$" + text + "$"

    def embedded(self, node):
        is_ole = node.tag.endswith("}OLEObject")
        if node.tag.endswith("}imagedata") and WATERMARK.search(node.get("{urn:schemas-microsoft-com:office:office}title", "")):
            self.filtered["description"] += 1
            return ""
        path = self.targets.get(node.get(R + "id") or node.get(R + "embed"))
        if not is_ole and path in self.image_names:
            name = self.image_names[path]
            if not name:
                self.filtered["hashOrStrip"] += 1
            return f"![配图]({name})" if name else ""
        try:
            data = self.zip.read(path)
        except KeyError:
            if is_ole:
                return self.formula("ole", ("", ["缺少公式嵌入文件"]))
            return self.error("缺少配图文件")
        if is_ole:
            return self.formula("ole", mtef_to_latex(data))
        if path.lower().endswith(".wmf") and b"MathType" in data:
            return self.formula("wmf", mtef_to_latex(data, wmf=True))
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            ext = ".png"
        elif data.startswith(b"\xff\xd8\xff"):
            ext = ".jpg"
        else:
            return self.error(f"未支持的图片 {path}")
        name = hashlib.sha256(data).hexdigest() + ext
        if name.startswith(WATERMARK_HASH_PREFIXES):
            name = ""
        else:
            try:
                with Image.open(io.BytesIO(data)) as image:
                    width, height = image.size
            except (OSError, ValueError, Image.DecompressionBombError):
                width, height = 0, 0
            if 220 <= width <= 265 and 22 <= height <= 34:
                name = ""
            elif width > 100:
                self.wide_images.add(name)
            if 0 < width <= 100 and 0 < height <= 100:
                self.decorations.add(name)
        if not name:
            self.filtered["hashOrStrip"] += 1
        self.image_names[path] = name
        return f"![配图]({name})" if name else ""

    def filter_repeated(self, groups):
        # 每题只计一次，题干和解析引用同一图片不算跨题重复。
        groups = list(groups)
        counts = Counter()
        for lines in groups:
            counts.update(self.wide_images.intersection(IMAGE.findall("\n".join(lines))))
        self.excluded = {name for name, count in counts.items() if count >= 3}
        if self.excluded:
            for lines in groups:
                lines[:] = [s for line in lines if (s := self._remove(line, self.excluded, "repeated"))]

    def _remove(self, line, names, reason):
        def keep(match):
            if match[1] not in names:
                return match[0]
            self.filtered[reason] += 1
            return ""
        return IMAGE.sub(keep, line).strip()

    def save_images(self):
        if self.media is None:
            return
        for path, name in self.image_names.items():
            if name and name not in self.excluded and not (self.media / name).exists():
                self.media.mkdir(parents=True, exist_ok=True)
                (self.media / name).write_bytes(self.zip.read(path))

    def inline(self, node):
        tag = ET.QName(node).localname
        if tag.endswith("Pr") or tag in ("del", "instrText"):
            return ""
        if tag == "t":
            return node.text or ""
        if tag == "tab":
            return "\t"
        if tag in ("br", "cr"):
            return "\n"
        if tag == "oMath":
            return self.formula("omml", omml_to_latex(node))
        if tag in ("inline", "anchor", "drawing"):
            prop = node.find("{*}docPr")
            if prop is not None and any(WATERMARK.search(prop.get(key, "")) for key in ("descr", "name")):
                self.filtered["description"] += 1
                return ""
        if tag in ("object", "pict", "AlternateContent"):
            ole = node.find(".//{*}OLEObject")
            if ole is not None:
                return self.embedded(ole)
            if tag == "AlternateContent":
                return self.inline(node[0])
        if tag in ("OLEObject", "blip", "imagedata"):
            return self.embedded(node)
        text = "".join(self.inline(child) for child in node)
        if tag == "r" and text:
            align = node.find(f"{W}rPr/{W}vertAlign")
            if align is not None and align.get(W + "val") in ("superscript", "subscript"):
                mark = "^" if align.get(W + "val") == "superscript" else "_"
                return "$" + mark + "{" + text + "}$"
        return text

    def table(self, node):
        rows = []
        for row in node.findall(W + "tr"):
            cells = []
            for cell in row.findall(W + "tc"):
                value = "<br>".join(self.inline(p).strip() for p in cell.findall(W + "p"))
                cells.append(value.replace("|", r"\|").replace("\n", "<br>"))
            rows.append(cells)
        width = max(map(len, rows), default=0)
        if not width:
            return ""
        rows.insert(1, ["---"] * width)
        return "\n".join("| " + " | ".join(row + [""] * (width - len(row))) + " |" for row in rows)

    def _advert_fragments(self, line):
        # 广告段后常紧跟空白背景和文字碎片，只移除这两类，保留可能紧邻的正文图。
        names = set(IMAGE.findall(line))
        fragments = set()
        for path, name in self.image_names.items():
            if name not in names:
                continue
            try:
                with Image.open(io.BytesIO(self.zip.read(path))) as image:
                    if image.height <= 12 or (image.width * image.height < 4_000_000
                                              and image.convert("L").getextrema() == (255, 255)):
                        fragments.add(name)
            except (OSError, ValueError, Image.DecompressionBombError):
                continue
        return fragments

    def blocks(self, *, align_frames=False):
        body = self.xml("word/document.xml").find(W + "body")
        used = set()
        intro = True
        advert = False
        for node in _frame_rows(body) if align_frames else body:
            if node.tag == W + "tbl":
                table = self.table(node)
                used.update(IMAGE.findall(table))
                yield table, False
            elif node.tag == W + "p":
                props = node.find(f"{W}pPr/{W}numPr")
                numbered = props is not None
                prefix = self.numbering.prefix(props) if numbered and self.numbering else ""
                for line in (prefix + self.inline(node)).splitlines():
                    line = line.strip()
                    text = IMAGE.sub("", line).strip()
                    if text.startswith(("更多资料添加微信号", "淘宝搜索店铺：")):
                        advert = True
                        continue
                    if advert and not text and IMAGE.search(line):
                        line = self._remove(line, self._advert_fragments(line), "advert")
                        if not line:
                            continue
                    advert = False
                    if intro and re.match(r"^(?:\d+[、.．]|[一二三四五六七八九十]+、|[（(【]|阅读)", text):
                        intro = False
                    if intro and (not text or re.search(r"试卷|年级|单元|第.+套|测试|考试|期[中末]|语文|数学|专题", text)):
                        line = self._remove(line, self.decorations, "title")
                    if line:
                        used.update(IMAGE.findall(line))
                        yield line, numbered
                        numbered = False
        self.image_names = {k: v for k, v in self.image_names.items() if v in used}


def infer_grade(text):
    normalized = str(text).translate(str.maketrans("789", "七八九"))
    for old, new in zip("一二三", "七八九"):
        normalized = normalized.replace("初" + old, new + "年级")
    match = re.search(r"([七八九])(?:年级)?(?:数学|语文)?\s*[（(]?([上下])", normalized)
    return match[1] + "年级" + match[2] if match else ""


def _metadata(path, title, grade, subject):
    category = "课时"
    for text in (title, path.stem, *reversed(path.parts[:-1])):
        found = re.search("期末|期中|月考|单元|第[一二三四五六七八九十0-9]+章|专题|专项|课时", text)
        if found:
            category = found[0].replace("专题", "专项")
            if category.startswith("第"):
                category = "单元"
            break
    return dict(subject=subject, grade=grade or infer_grade(str(path) + title),
                paperCategory=category, paperTitle=title or path.stem)


def _clean_tag(point):
    point = re.sub(r"[（(]\s*(?:本专题\s*)?共\s*\d+\s*页\s*[)）]", "", point).strip()
    # 仅去掉分级编号，保留「-1的相反数」等数学内容。
    point = re.sub(r"^(?:(?:第\s*[一二三四五六七八九十\d]+\s*(?:章|单元)|[-—–]?\s*\d+(?:[.．]\d+)+)[、\s.．:：]*)+", "", point)
    return point


def _clean_points(points):
    return list(dict.fromkeys(filter(None, map(_clean_tag, points))))


def _fingerprint(stem, options):
    parts = [re.sub(r"\s+", "", unicodedata.normalize("NFKC", s)) for s in [stem, *options]]
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()
