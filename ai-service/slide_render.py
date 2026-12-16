import io
import re
from dataclasses import dataclass, field
from unicodedata import east_asian_width
from xml.etree.ElementTree import Element, SubElement, tostring

from PIL import Image
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

from ppt_client import asset_data_uri, asset_path


WIDTH, HEIGHT = 1280, 720
FONT = "Microsoft YaHei"
Box = tuple[float, float, float, float]


class SlideSpaceError(ValueError):
    pass


@dataclass(frozen=True)
class Text:
    box: Box
    lines: list[str]
    size: int
    color: str
    bold: bool
    center: bool
    font: str = FONT
    placeholder: int | None = None
    middle: bool = False

    @property
    def leading(self):
        return self.size * 1.34


@dataclass(frozen=True)
class Shape:
    kind: str
    box: Box
    fill: str = ""
    stroke: str = ""
    weight: float = 1
    radius: float = 0
    opacity: float = 1


@dataclass(frozen=True)
class Table:
    box: Box
    cells: list[list[Text]]
    fills: list[str]
    grid: str


@dataclass(frozen=True)
class ImageBox:
    box: Box
    asset: str
    radius: float = 14
    fill: str = "EEF3EF"
    stroke: str = "D4E0D8"
    ink: str = "4D665B"
    placeholder_text: str = "课堂视觉配图区"


def glyph_width(char: str) -> float:
    if east_asian_width(char) in {"F", "W"}:
        return 1.04
    if char in "MW@%×≈÷∠":
        return 0.98
    if char in " ilI.,:!|'":
        return 0.4
    return 0.69


def wrap_lines(value: str, limit: float, bold: bool) -> list[str]:
    lines = []
    if bold:
        limit *= 0.95
    limit = max(limit, 2.0)
    for paragraph in value.splitlines():
        current = ""
        width = 0.0
        # 汉字可逐字换行，英文和数字优先以词为单位换行。
        for token in re.findall(r"[!-~]+|[^!-~]", paragraph):
            token_width = sum(map(glyph_width, token))
            pieces = token if token_width > limit else (token,)
            for part in pieces:
                part_width = sum(map(glyph_width, part))
                if current and width + part_width > limit:
                    lines.append(current.rstrip())
                    current, width = "", 0.0
                if not current and part.isspace():
                    continue
                current += part
                width += part_width
        lines.append(current.rstrip())
    return lines or [""]


def fit_text(
    box: Box,
    value: str,
    size: int,
    color: str,
    bold: bool = False,
    center: bool = False,
    minimum: int = 14,
    *,
    font: str = FONT,
    placeholder: int | None = None,
    middle: bool = False,
    strict: bool = False,
) -> Text:
    # 预览与 PPTX 使用同一份换行结果，正文不会伸进邻栏。
    value = "\n".join("".join(char for char in line if char.isprintable()) for line in value.splitlines()).strip()
    floor = max(11, minimum) if not strict else minimum
    for font_size in range(size, floor - 1, -1):
        lines = wrap_lines(value, max(2.0, (box[2] - 4) / font_size), bold)
        text = Text(box, lines, font_size, color, bold, center, font, placeholder, middle)
        if text.leading * len(lines) <= box[3]:
            return text
    if strict:
        raise SlideSpaceError(f"「{value[:28]}」超出当前页型空间，请缩短这段内容")
    # 非严格模式下降至最小字号并安全截断，保证画布预览绝不中断。
    lines = wrap_lines(value, max(2.0, (box[2] - 4) / floor), bold)
    max_lines = max(1, int(box[3] // (floor * 1.34)))
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        if len(lines[-1]) > 1:
            lines[-1] = lines[-1][:-1] + "…"
    return Text(box, lines, floor, color, bold, center, font, placeholder, middle)


@dataclass
class Scene:
    background: str
    elements: list[Text | Shape | Table | ImageBox] = field(default_factory=list)
    layout: str = ""
    artwork: tuple[Shape, ...] = ()

    def text(
        self,
        box: Box,
        value: str,
        size: int,
        color: str,
        *,
        bold: bool = False,
        center: bool = False,
        minimum: int = 14,
        font: str = FONT,
        placeholder: int | None = None,
        middle: bool = False,
    ):
        if value and value.strip():
            self.elements.append(
                fit_text(
                    box,
                    value,
                    size,
                    color,
                    bold,
                    center,
                    minimum,
                    font=font,
                    placeholder=placeholder,
                    middle=middle,
                )
            )

    def rectangle(self, box: Box, fill: str, stroke: str = "", weight: float = 1, radius: float = 0, opacity: float = 1):
        self.elements.append(Shape("rect", box, fill, stroke, weight, radius, opacity))

    def rounded_rect(self, box: Box, fill: str, stroke: str = "", weight: float = 1, radius: float = 14, opacity: float = 1):
        self.elements.append(Shape("rect", box, fill, stroke, weight, radius, opacity))

    def ellipse(self, box: Box, fill: str, stroke: str = "", weight: float = 1, opacity: float = 1):
        self.elements.append(Shape("ellipse", box, fill, stroke, weight, 0, opacity))

    def line(self, start, end, stroke: str, weight: float = 1):
        self.elements.append(Shape("line", (*start, *end), stroke=stroke, weight=weight))

    def image(
        self,
        box: Box,
        asset: str,
        radius: float = 14,
        *,
        fill: str = "EEF3EF",
        stroke: str = "D4E0D8",
        ink: str = "4D665B",
        placeholder_text: str = "可在右侧栏生成或上传配图",
    ):
        self.elements.append(ImageBox(box, asset or "", radius, fill, stroke, ink, placeholder_text))

    def table(self, box: Box, values: list[list[str]], colors: dict):
        x, y, width, height = box
        col_width, row_height = width / len(values[0]), height / len(values)
        cells = []
        for row, values_row in enumerate(values):
            cells.append([
                fit_text(
                    (x + column * col_width + 8, y + row * row_height + 4, col_width - 16, row_height - 8),
                    value,
                    22,
                    colors.get("headerInk", "FFFFFF") if row == 0 else colors["ink"],
                    row == 0,
                    True,
                    13,
                )
                for column, value in enumerate(values_row)
            ])
        row_bg = colors.get("row") or colors.get("surface") or "FFFFFF"
        fills = [colors["accent"]] + [colors["tint"] if row % 2 else row_bg for row in range(1, len(values))]
        self.elements.append(Table(box, cells, fills, colors["accent"]))


def circle_diagram(scene: Scene, x: float, y: float, size: float, colors: dict):
    accent, ink = colors["accent"], colors["ink"]
    cx, cy = x + size / 2, y + size / 2
    scale = size / 292
    scene.ellipse((x, y, size, size), colors["tint"], accent, 3)
    scene.line((cx, y), (cx, y + size), accent, 3)
    scene.line((cx, cy), (x + size, cy), ink, 4)
    scene.ellipse((cx - 6, cy - 6, 12, 12), ink)
    for dx, dy, width, height, label, text_size, color in (
        (47, 86, 91, 40, "直径 d", 24, accent),
        (160, 97, 126, 39, "半径 r", 24, ink),
        (82, 157, 58, 36, "圆心", 22, ink),
    ):
        scene.text(
            (x + dx * scale, y + dy * scale, width * scale, height * scale),
            label,
            round(text_size * scale),
            color,
            minimum=13,
        )


def svg_rectangle(root, box: Box, fill: str, radius: float = 0):
    x, y, width, height = box
    attrs = {"x": str(x), "y": str(y), "width": str(width), "height": str(height), "fill": f"#{fill}" if fill else "none"}
    if radius > 0:
        attrs["rx"] = str(radius)
    return SubElement(root, "rect", attrib=attrs)


def svg_text(root, text: Text, *, middle: bool = False):
    x, y, width, height = text.box
    top = y + (height - text.leading * len(text.lines)) / 2 if middle or text.middle else y
    for index, line in enumerate(text.lines):
        if not line.strip():
            continue
        node = SubElement(
            root,
            "text",
            x=str(x + width / 2 if text.center else x),
            y=str(top + text.size + index * text.leading),
            fill=f"#{text.color}",
            attrib={
                "font-family": f"{text.font}, Microsoft YaHei, PingFang SC, Noto Sans CJK SC, sans-serif",
                "font-weight": "700" if text.bold else "400",
                "font-size": str(text.size),
                "text-anchor": "middle" if text.center else "start",
            },
        )
        node.text = line


def as_svg(scene: Scene, width=WIDTH, height=HEIGHT, *, asset_refs=False, paths=None) -> str:
    root = Element("svg", xmlns="http://www.w3.org/2000/svg", viewBox=f"0 0 {width} {height}")
    defs = SubElement(root, "defs")
    if scene.background:
        svg_rectangle(root, (0, 0, width, height), scene.background)
    clip_seq = 0
    paths = paths or {}
    for index, element in enumerate((*scene.artwork, *scene.elements)):
        root.extend(paths.get(index, ()))
        if isinstance(element, Text):
            svg_text(root, element)
        elif isinstance(element, ImageBox):
            x, y, bw, bh = element.box
            uri = ""
            if element.asset:
                uri = f"ASSET:{element.asset}" if asset_refs else asset_data_uri(element.asset)
            if uri:
                clip_seq += 1
                clip_id = f"img-clip-{clip_seq}"
                clip = SubElement(defs, "clipPath", id=clip_id)
                SubElement(clip, "rect", x=str(x), y=str(y), width=str(bw), height=str(bh), rx=str(element.radius))
                SubElement(
                    root,
                    "image",
                    x=str(x),
                    y=str(y),
                    width=str(bw),
                    height=str(bh),
                    href=uri,
                    attrib={"preserveAspectRatio": "xMidYMid slice", "clip-path": f"url(#{clip_id})"},
                )
                if element.stroke:
                    SubElement(
                        root,
                        "rect",
                        x=str(x),
                        y=str(y),
                        width=str(bw),
                        height=str(bh),
                        rx=str(element.radius),
                        fill="none",
                        stroke=f"#{element.stroke}",
                        attrib={"stroke-width": "1.5"},
                    )
            else:
                card = svg_rectangle(root, element.box, element.fill, element.radius)
                if element.stroke:
                    card.set("stroke", f"#{element.stroke}")
                    card.set("stroke-width", "1.5")
                    card.set("stroke-dasharray", "7 5")
                cx, cy = x + bw / 2, y + bh / 2 - 18
                SubElement(root, "circle", cx=str(cx - 24), cy=str(cy - 10), r="14", fill=f"#{element.stroke or 'C7D6CD'}")
                SubElement(
                    root,
                    "polygon",
                    points=f"{cx - 64},{cy + 34} {cx - 12},{cy - 8} {cx + 22},{cy + 20} {cx + 42},{cy + 4} {cx + 68},{cy + 34}",
                    fill=f"#{element.stroke or 'C7D6CD'}",
                )
                label = fit_text((x + 24, cy + 52, bw - 48, 44), element.placeholder_text, 20, element.ink, center=True)
                svg_text(root, label)
        elif isinstance(element, Table):
            x, y, bw, bh = element.box
            row_height = bh / len(element.cells)
            for row_index, row in enumerate(element.cells):
                col_width = bw / len(row)
                for col_index, cell in enumerate(row):
                    rect = svg_rectangle(
                        root,
                        (x + col_index * col_width, y + row_index * row_height, col_width, row_height),
                        element.fills[row_index],
                    )
                    rect.set("stroke", f"#{element.grid}")
                    rect.set("stroke-width", "0.7")
                    svg_text(root, cell, middle=True)
        else:
            x, y, bw, bh = element.box
            style = {"fill": f"#{element.fill}" if element.fill else "none", "stroke-width": str(element.weight)}
            if element.opacity != 1:
                style["fill-opacity"] = str(element.opacity)
            if element.stroke:
                style["stroke"] = f"#{element.stroke}"
            if element.kind == "line":
                SubElement(root, "line", x1=str(x), y1=str(y), x2=str(bw), y2=str(bh), attrib=style)
            elif element.kind == "ellipse":
                SubElement(
                    root,
                    "ellipse",
                    cx=str(x + bw / 2),
                    cy=str(y + bh / 2),
                    rx=str(bw / 2),
                    ry=str(bh / 2),
                    attrib=style,
                )
            else:
                SubElement(root, "rect", x=str(x), y=str(y), width=str(bw), height=str(bh), rx=str(element.radius), attrib=style)
    root.extend(paths.get(len(scene.artwork) + len(scene.elements), ()))
    return tostring(root, encoding="unicode")


def pptx_size(value: float):
    return Inches(value / 96)


def fill_color(fill, color: str):
    if color:
        fill.solid()
        fill.fore_color.rgb = RGBColor.from_string(color)
    else:
        fill.background()


def pptx_text(frame, text: Text, margin: float = 0, *, middle: bool = False):
    frame.clear()
    frame.margin_left = frame.margin_right = pptx_size(margin)
    frame.margin_top = frame.margin_bottom = 0
    frame.word_wrap = False
    frame.auto_size = MSO_AUTO_SIZE.NONE
    frame.vertical_anchor = MSO_ANCHOR.MIDDLE if middle or text.middle else MSO_ANCHOR.TOP
    for index, line in enumerate(text.lines):
        paragraph = frame.add_paragraph() if index else frame.paragraphs[0]
        paragraph.text = line
        paragraph.space_before = paragraph.space_after = Pt(0)
        paragraph.line_spacing = Pt(text.leading * 0.75)
        paragraph.alignment = PP_ALIGN.CENTER if text.center else PP_ALIGN.LEFT
        if text.placeholder is not None:
            style = paragraph._p.get_or_add_pPr()
            style.set("marL", "0")
            style.set("indent", "0")
            style.insert_element_before(OxmlElement("a:buNone"), "a:tabLst", "a:defRPr", "a:extLst")
        paragraph.font.name = text.font
        paragraph.font.size = Pt(text.size * 0.75)
        paragraph.font.bold = text.bold
        paragraph.font.color.rgb = RGBColor.from_string(text.color)


def table_border(cell, color: str):
    # PowerPoint 原生单元格边线需要写入 DrawingML，空白记录格也要能看清。
    properties = cell._tc.get_or_add_tcPr()
    for index, side in enumerate(("L", "R", "T", "B")):
        line = OxmlElement(f"a:ln{side}")
        line.set("w", str(int(pptx_size(0.7))))
        solid = OxmlElement("a:solidFill")
        rgb = OxmlElement("a:srgbClr")
        rgb.set("val", color)
        solid.append(rgb)
        line.append(solid)
        properties.insert(index, line)


def _crop_fill_png(path, target_w: float, target_h: float) -> io.BytesIO:
    with Image.open(path) as img:
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGB")
        src_w, src_h = img.size
        target_ratio = target_w / max(target_h, 1)
        src_ratio = src_w / max(src_h, 1)
        if src_ratio > target_ratio:
            new_w = max(1, round(src_h * target_ratio))
            left = (src_w - new_w) // 2
            img = img.crop((left, 0, left + new_w, src_h))
        elif src_ratio < target_ratio:
            new_h = max(1, round(src_w / target_ratio))
            top = (src_h - new_h) // 2
            img = img.crop((0, top, src_w, top + new_h))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)
        return buf


def draw_pptx(slide, scene: Scene):
    if scene.background:
        fill_color(slide.background.fill, scene.background)
    for element in (*scene.artwork, *scene.elements):
        dimensions = tuple(map(pptx_size, element.box))
        if isinstance(element, Text):
            shape = slide.shapes.add_textbox(*dimensions) if element.placeholder is None else slide.placeholders[element.placeholder]
            pptx_text(shape.text_frame, element)
        elif isinstance(element, ImageBox):
            try:
                path = asset_path(element.asset) if element.asset else None
            except Exception:
                path = None
            if path is not None:
                stream = _crop_fill_png(path, element.box[2], element.box[3])
                slide.shapes.add_picture(stream, *dimensions)
            else:
                shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, *dimensions)
                shape.shadow.inherit = False
                fill_color(shape.fill, element.fill)
                fill_color(shape.line.fill, element.stroke)
                shape.line.width = Pt(1)
                shape.adjustments[0] = min(0.2, element.radius / max(min(element.box[2], element.box[3]), 1))
                note = fit_text(element.box, element.placeholder_text, 20, element.ink, center=True, middle=True)
                pptx_text(shape.text_frame, note, margin=12, middle=True)
        elif isinstance(element, Table):
            table = slide.shapes.add_table(len(element.cells), len(element.cells[0]), *dimensions).table
            table.first_row = table.horz_banding = False
            for row_index, row in enumerate(element.cells):
                for col_index, text in enumerate(row):
                    cell = table.cell(row_index, col_index)
                    cell.margin_left = cell.margin_right = pptx_size(8)
                    cell.margin_top = cell.margin_bottom = 0
                    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                    fill_color(cell.fill, element.fills[row_index])
                    table_border(cell, element.grid)
                    pptx_text(cell.text_frame, text, margin=8, middle=True)
        else:
            if element.kind == "line":
                shape = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, *dimensions)
            else:
                if element.kind == "ellipse":
                    shape_type = MSO_SHAPE.OVAL
                elif element.radius > 0:
                    shape_type = MSO_SHAPE.ROUNDED_RECTANGLE
                else:
                    shape_type = MSO_SHAPE.RECTANGLE
                shape = slide.shapes.add_shape(shape_type, *dimensions)
                if shape_type == MSO_SHAPE.ROUNDED_RECTANGLE:
                    short_edge = max(min(element.box[2], element.box[3]), 1)
                    shape.adjustments[0] = min(0.45, element.radius / short_edge)
                fill_color(shape.fill, element.fill)
            shape.shadow.inherit = False
            fill_color(shape.line.fill, element.stroke)
            if element.stroke:
                shape.line.width = Pt(element.weight * 0.75)
