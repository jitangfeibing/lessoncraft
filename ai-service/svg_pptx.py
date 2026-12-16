"""受控 SVG 与 96 DPI PowerPoint 对象使用同一套坐标。"""

import io
import math
import re
from dataclasses import dataclass
from functools import lru_cache
from xml.etree import ElementTree as ET

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageOps
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Pt

import ppt_client
from slide_render import FONT, HEIGHT, WIDTH, glyph_width

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
XLINK_HREF = f"{{{XLINK_NS}}}href"
VIEW_BOX = f"0 0 {WIDTH} {HEIGHT}"
EMU_PER_PX = 9525
MAX_SVG_LENGTH = 250_000
XML_DECLARATIONS = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)", re.I)
XML_MARKUP = re.compile(
    r"""<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>|<[A-Za-z_][\w:.-]*(?P<attrs>(?:[^<>"']|"[^"]*"|'[^']*')*)>""",
    re.S,
)
XML_ATTRIBUTE = re.compile(r"""(?P<name>[^\s=/]+)\s*=\s*(?P<quoted>"[^"]*"|'[^']*')""")
MARKDOWN_NAMESPACE = re.compile(r"\[[^\]\r\n]+\]\(([^()\s]+)\)")
SVG_NAMESPACES = {uri.replace("http://", scheme): uri for uri in (SVG_NS, XLINK_NS)
                  for scheme in ("http://", "https://")}
MODEL_SVG_BLOCK = re.compile(r"<svg(?=[\s>]).*?</svg\s*>", re.S)
MODEL_XML_FENCE = re.compile(r"\x60{3}(?:svg|xml|html)?\s*(<.*?)\x60{3}", re.S | re.I)
SVG_TAGS = {"svg", f"{{{SVG_NS}}}svg"}
GROUP_TAGS = {"g", f"{{{SVG_NS}}}g"}

NUMBER = r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?"
LOCAL_REF = re.compile(r"url\(\s*#([\w.-]+)\s*\)")
ASSET = re.compile(r"ASSET:([a-zA-Z0-9_-]{1,64}(?:\.(?:png|jpg|jpeg|webp))?)")
PATH_COMMANDS = dict(M=2, L=2, H=1, V=1, C=6, S=4, Q=4, T=2, A=7, Z=0)
PATH_SPACING = re.compile(r"[ ,\t\r\n]*")
PATH_NUMBER = re.compile(NUMBER)
ARC_FLAG = re.compile(r"[01]")
STYLE = {
    "fill": "#000000", "stroke": "none", "stroke-width": "1",
    "font-size": "24", "font-weight": "400", "text-anchor": "start",
    "font-family": FONT, "fill-opacity": "1", "stroke-opacity": "1", "opacity": "1",
}
LINE_STYLE = {"stroke-linecap", "stroke-linejoin", "stroke-dasharray", "stroke-dashoffset"}
PRESENTATION = set(STYLE) | LINE_STYLE | {"stop-color", "stop-opacity", "clip-path", "marker-end"}
ATTRS = PRESENTATION | {"id", "transform"}
TAG_ATTRS = {
    "svg": {"viewBox", "width", "height", "version"},
    "g": set(),
    "defs": set(),
    "rect": {"x", "y", "width", "height", "rx", "ry"},
    "circle": {"cx", "cy", "r"},
    "ellipse": {"cx", "cy", "rx", "ry"},
    "line": {"x1", "y1", "x2", "y2"},
    "path": {"d"},
    "polyline": {"points"},
    "polygon": {"points"},
    "text": {"x", "y", "dx", "dy", "data-empty-text", "data-text-id"},
    "tspan": {"x", "y", "dx", "dy", "data-empty-text", "data-empty-tail", "data-text-id"},
    "image": {"x", "y", "width", "height", "href", "data-slot", "preserveAspectRatio"},
    "linearGradient": {"x1", "y1", "x2", "y2", "gradientUnits"},
    "stop": {"offset", "stop-color", "stop-opacity"},
    "clipPath": set(),
    "marker": {"viewBox", "refX", "refY", "markerWidth", "markerHeight", "orient", "markerUnits"},
    "title": set(),
    "desc": set(),
}
CHILDREN = {
    "svg": {"defs", "title", "desc"},
    "g": set(),
    "defs": {"linearGradient", "clipPath", "marker"},
    "linearGradient": {"stop"},
    "clipPath": {"rect"},
    "marker": {"path", "polygon"},
    "text": {"tspan"},
    "tspan": {"tspan"},
}
DRAWABLE = {"g", "rect", "circle", "ellipse", "line", "polyline", "polygon", "path", "text", "image"}
CHILDREN["svg"] |= DRAWABLE
CHILDREN["g"] |= DRAWABLE
FORBIDDEN = {"script", "foreignobject", "style"}


@lru_cache(maxsize=128)
def _rgb(value):
    return ImageColor.getrgb(value)[:3]


def _number(value):
    raw = value.strip()
    if not re.fullmatch(NUMBER + r"(?:px)?", raw):
        raise ValueError(f"无效的 SVG 数值 {raw[:40]}")
    number = float(raw.removesuffix("px"))
    if not math.isfinite(number) or abs(number) > 1_000_000:
        raise ValueError("SVG 数值超出支持范围")
    return number


def _n(node, key, default=0):
    return _number(node.attrib[key]) if key in node.attrib else default


def _ref(value):
    match = LOCAL_REF.fullmatch(value)
    return match[1] if match else ""


def _safe_paint(value):
    if value in {"none", "inherit", "transparent"} or _ref(value):
        return True
    try:
        _rgb(value)
        return True
    except ValueError:
        return False


def _inline_style(node, issues):
    raw = node.attrib.pop("style", "")
    for declaration in raw.split(";"):
        name, _, value = declaration.partition(":")
        name, value = name.strip().lower(), value.strip()
        if not value:
            continue
        if re.search(r"url\s*\(", value, re.I) and (name not in PRESENTATION or not _ref(value)):
            issues.append(f"<{node.tag}> 使用了无效或外部画笔")
        elif name in PRESENTATION:
            node.set(name, value)


def _font_families(value):
    families = []
    for word in value.split(","):
        word = word.strip()
        if len(word) >= 2 and word[0] == word[-1] and word[0] in "'\"":
            word = word[1:-1].strip()
        if re.fullmatch(r"[\w .-]{1,80}", word):
            families.append(word)
    return ", ".join(families) or FONT


def _repair_svg_namespaces(value):
    if "](" not in value and "https://www.w3.org/" not in value:
        return value

    def repair_attribute(match):
        name, quoted = match["name"], match["quoted"]
        if name != "xmlns" and not name.startswith("xmlns:"):
            return match[0]
        uri = quoted[1:-1]
        link = MARKDOWN_NAMESPACE.fullmatch(uri)
        canonical = SVG_NAMESPACES.get(link[1] if link else uri)
        if canonical is None or canonical == uri:
            return match[0]
        prefix = match.start("quoted") - match.start()
        return f"{match[0][:prefix]}{quoted[0]}{canonical}{quoted[-1]}"

    def repair_tag(match):
        attrs = match["attrs"]
        if not attrs or "xmlns" not in attrs:
            return match[0]
        prefix = match.start("attrs") - match.start()
        return match[0][:prefix] + XML_ATTRIBUTE.sub(repair_attribute, attrs) + ">"

    return XML_MARKUP.sub(repair_tag, value)


def _read_svg(svg):
    if XML_DECLARATIONS.search(svg):
        raise ValueError("SVG 禁止文档类型和实体声明")
    if len(svg) > MAX_SVG_LENGTH:
        raise ValueError("SVG 超出单页大小限制")
    try:
        root = ET.fromstring(_repair_svg_namespaces(svg))
    except ET.ParseError as exc:
        raise ValueError(f"SVG 格式错误：{exc}") from exc
    if root.tag not in SVG_TAGS:
        raise ValueError("根节点必须是 SVG")
    stack = [(root, 0)]
    issues = []
    nodes = 0
    while stack:
        node, depth = stack.pop()
        nodes += 1
        if nodes > 2000:
            raise ValueError("SVG 页面元素过多")
        if depth > 32:
            raise ValueError("SVG 嵌套过深")
        node.tag = node.tag.removeprefix(f"{{{SVG_NS}}}")
        allowed = ATTRS | TAG_ATTRS[node.tag]
        _inline_style(node, issues)
        if node.tag == "image":
            legacy_href = node.attrib.pop(XLINK_HREF, "")
            if legacy_href and not ASSET.fullmatch(legacy_href):
                issues.append("图片只能引用 ASSET: 资源")
            elif legacy_href and "href" not in node.attrib:
                node.set("href", legacy_href)
        for name, value in list(node.attrib.items()):
            value = value.strip()
            lower = name.lower()
            if lower == "style" or lower.startswith("on"):
                issues.append(f"<{node.tag}> 禁止 {name} 属性")
            elif name == "href" and node.tag == "image":
                if ASSET.fullmatch(value):
                    node.set(name, value)
                    continue
                else:
                    issues.append("图片只能引用 ASSET: 资源")
            elif name in {"fill", "stroke", "stop-color"} and not _safe_paint(value):
                issues.append(f"<{node.tag}> 使用了无效或外部画笔")
            elif name in {"clip-path", "marker-end"} and value != "none" and not _ref(value):
                issues.append(f"<{node.tag}> 只能引用本页定义的 {name}")
            elif lower.endswith("href"):
                issues.append(f"<{node.tag}> 禁止外部链接属性")
            elif name in allowed:
                if name == "font-family":
                    value = _font_families(value)
                elif name in {"fill", "stroke"} and value == "transparent":
                    value = "none"
                elif name in {"opacity", "fill-opacity", "stroke-opacity", "stop-opacity"} and value != "inherit":
                    value = f"{_fraction(value):g}"
                elif name in {"stroke-dasharray", "stroke-dashoffset"} and value not in {"none", "inherit"}:
                    if not re.fullmatch(r"[0-9Ee+.,%\s-]+", value):
                        node.attrib.pop(name)
                        continue
                node.set(name, value)
                continue
            node.attrib.pop(name, None)
        children = []
        for child in list(node):
            tag = child.tag.removeprefix(f"{{{SVG_NS}}}")
            if tag not in CHILDREN.get(node.tag, ()):
                kind = "禁用" if tag.lower() in FORBIDDEN else "不支持"
                issues.append(f"{kind} SVG 元素 <{tag[:50]}>")
                node.remove(child)
            else:
                children.append((child, depth + 1))
        stack.extend(reversed(children))
    explicit_viewbox = root.get("viewBox")
    if explicit_viewbox is not None:
        try:
            correct_viewbox = [_number(v) for v in re.split(r"[\s,]+", explicit_viewbox.strip())] == [0, 0, WIDTH, HEIGHT]
        except ValueError:
            correct_viewbox = False
        if not correct_viewbox:
            issues.append(f"viewBox 必须是 {VIEW_BOX}")
    root.set("viewBox", VIEW_BOX)
    root.set("xmlns", SVG_NS)
    root.attrib.pop("width", None)
    root.attrib.pop("height", None)
    return root, issues


def _parse_model_xml(value):
    try:
        return ET.fromstring(value)
    except ET.ParseError:
        return None


def _model_svg_root(value):
    root = _parse_model_xml(value)
    if root is None and (fence := MODEL_XML_FENCE.search(value)):
        root = _parse_model_xml(fence[1])
    if root is None and (block := MODEL_SVG_BLOCK.search(value)):
        root = _parse_model_xml(block[0])
    if root is None:
        return None
    if root.tag in SVG_TAGS:
        return root
    if root.tag in GROUP_TAGS:
        # 保留分组内容，只有直接包住整页的单一分组才是外壳。
        return root[0] if len(root) == 1 and root[0].tag in SVG_TAGS else root
    if root.tag.rsplit("}", 1)[-1].lower() in FORBIDDEN:
        return None
    embedded = [node for node in root.iter() if node.tag in SVG_TAGS]
    return embedded[0] if len(embedded) == 1 else None


def _has_canvas_background(root):
    pending = [(root, 0, 0)]
    while pending:
        node, x, y = pending.pop()
        try:
            dx, dy = _translation(node.get("transform", ""))
            if node.tag in {"g", "svg"}:
                pending.extend((child, x + dx, y + dy) for child in node)
            elif node.tag == "rect" and node.get("fill") not in {"none", "transparent"}:
                width = WIDTH if node.get("width", "").strip() == "100%" else _n(node, "width")
                height = HEIGHT if node.get("height", "").strip() == "100%" else _n(node, "height")
                position = (x + dx + _n(node, "x"), y + dy + _n(node, "y"))
                if (width, height) == (WIDTH, HEIGHT) and position == (0, 0):
                    node.set("width", str(WIDTH))
                    node.set("height", str(HEIGHT))
                    return True
        except ValueError:
            # 非法数值或变换原样交给质检。
            continue
    return False


def normalize_model_svg(value: str, paper: str) -> str:
    """修复模型输出的外壳，保留内部元素及属性供质检。"""
    if len(value) > MAX_SVG_LENGTH or XML_DECLARATIONS.search(value):
        return value
    value = _repair_svg_namespaces(value)
    root = _model_svg_root(value)
    if root is None:
        return value
    if root.tag in GROUP_TAGS:
        group = root
        root = ET.Element("svg")
        for child in list(group):
            if child.tag.removeprefix(f"{{{SVG_NS}}}") in {"defs", "title", "desc"}:
                group.remove(child)
                root.append(child)
        root.append(group)
    for node in root.iter():
        node.tag = node.tag.removeprefix(f"{{{SVG_NS}}}")
    root.attrib.setdefault("viewBox", VIEW_BOX)
    root.set("xmlns", SVG_NS)
    if not _has_canvas_background(root):
        try:
            dx, dy = _translation(root.get("transform", ""))
        except ValueError:
            return value
        root.insert(0, ET.Element("rect", {
            "x": f"{-dx or 0:g}", "y": f"{-dy or 0:g}", "width": str(WIDTH), "height": str(HEIGHT), "fill": f"#{paper}",
        }))
    try:
        return ET.tostring(root, encoding="unicode")
    except RecursionError:
        return value


def sanitize_svg(svg: str) -> str:
    root = _clean_root(svg)
    return ET.tostring(root, encoding="unicode")


def _clean_root(svg):
    root, issues = _read_svg(svg)
    if issues:
        raise ValueError(issues[0])
    return root


def _tokens(value, pattern):
    result = []
    end = 0
    for match in re.finditer(pattern, value):
        if value[end:match.start()].strip(" ,\t\r\n"):
            raise ValueError("不支持的 SVG 坐标或路径指令")
        result.append(match[0])
        end = match.end()
    if value[end:].strip(" ,\t\r\n"):
        raise ValueError("不支持的 SVG 坐标或路径指令")
    return result


def _translation(value):
    x = y = 0.0
    for segment in _tokens(value, r"translate\([^()]+\)"):
        values = [_number(v) for v in _tokens(segment[10:-1], NUMBER)]
        if len(values) not in (1, 2):
            raise ValueError("translate 需要一个或两个坐标")
        x += values[0]
        y += values[1] if len(values) == 2 else 0
    return x, y


def _fraction(value):
    value = value.strip()
    num = _number(value.removesuffix("%"))
    return max(0, min(1, num / 100 if value.endswith("%") else num))


def _style(node, inherited):
    style = inherited.copy()
    style.update({key: node.get(key) for key in STYLE if node.get(key) not in (None, "inherit")})
    own = node.get("opacity")
    if own not in (None, "inherit"):
        style["opacity"] = str(_fraction(inherited["opacity"]) * _fraction(own))
    return style


def _objects(parent, offset, style):
    for node in parent:
        if node.tag not in DRAWABLE:
            continue
        tx, ty = _translation(node.get("transform", ""))
        dx, dy = offset[0] + tx, offset[1] + ty
        node_style = _style(node, style)
        if node.tag == "g":
            yield from _objects(node, (dx, dy), node_style)
        else:
            yield node, dx, dy, node_style


def _visible_objects(root):
    return _objects(root, _translation(root.get("transform", "")), _style(root, STYLE))


def _point_bounds(points):
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


def _curve_points(points):
    # 按控制多边形长度采样，长连线和短弧线使用不同密度。
    length = sum(math.dist(a, b) for a, b in zip(points, points[1:]))
    steps = max(6, min(80, math.ceil(length / 8)))
    degree = len(points) - 1
    for step in range(1, steps + 1):
        t = step / steps
        weights = [math.comb(degree, i) * t**i * (1-t)**(degree-i) for i in range(degree + 1)]
        yield tuple(sum(weight * p[axis] for weight, p in zip(weights, points)) for axis in (0, 1))


def _arc_points(start, end, rx, ry, rotation, large_arc, sweep):
    if start == end:
        return []
    rx, ry = abs(rx), abs(ry)
    if not rx or not ry:
        return [end]

    # 将端点转到椭圆的局部坐标，再按 SVG 2 附录 B 求椭圆中心和弧段角度。
    phi = math.radians(rotation % 360)
    cos_phi, sin_phi = math.cos(phi), math.sin(phi)
    half_x, half_y = ((start[i] - end[i]) / 2 for i in (0, 1))
    local_x = (cos_phi * half_x + sin_phi * half_y) / rx
    local_y = (-sin_phi * half_x + cos_phi * half_y) / ry
    distance = math.hypot(local_x, local_y)
    if not math.isfinite(distance):
        raise ValueError("SVG 数值超出支持范围")
    if not distance:
        return [end]
    unit_x, unit_y = local_x / distance, local_y / distance
    radius_scale = max(1, distance)
    rx, ry = rx * radius_scale, ry * radius_scale
    if not math.isfinite(4 * (rx + ry)):
        raise ValueError("SVG 数值超出支持范围")
    distance = min(1, distance)
    offset = math.sqrt(1 - distance**2)
    center_distance = -offset if large_arc == sweep else offset
    center_unit_x, center_unit_y = center_distance * unit_y, -center_distance * unit_x
    start_angle = math.atan2(unit_y * distance - center_unit_y, unit_x * distance - center_unit_x)
    span = 2 * math.asin(distance)
    if large_arc:
        span = math.tau - span
    direction = 1 if sweep else -1

    ax, bx = rx * cos_phi, -ry * sin_phi
    ay, by = rx * sin_phi, ry * cos_phi
    center_x = (start[0] + end[0]) / 2 + ax * center_unit_x + bx * center_unit_y
    center_y = (start[1] + end[1]) / 2 + ay * center_unit_x + by * center_unit_y
    steps = max(6, math.ceil(min(80, max(rx, ry) * span / 8)))
    offsets = {span * step / steps for step in range(1, steps)}
    # 把弧段上的横纵极值也写入折线，边界检查不会漏掉采样点之间的峰值。
    for a, b in ((ax, bx), (ay, by)):
        extreme = math.atan2(b, a)
        for angle in (extreme, extreme + math.pi):
            position = ((angle - start_angle) * direction) % math.tau
            if 0 < position < span:
                offsets.add(position)
    points = []
    for position in sorted(offsets):
        angle = start_angle + direction * position
        cosine, sine = math.cos(angle), math.sin(angle)
        points.append((center_x + ax * cosine + bx * sine, center_y + ay * cosine + by * sine))
    points.append(end)
    return points


def _path_parameters(value, index, op):
    values = []
    for parameter in range(PATH_COMMANDS[op]):
        index = PATH_SPACING.match(value, index).end()
        # 弧线标志各占一位，标志间及第二个标志后的坐标可以紧贴。
        pattern = ARC_FLAG if op == "A" and parameter in (3, 4) else PATH_NUMBER
        token = pattern.match(value, index)
        if token is None:
            raise ValueError("路径必须以 M 起始且具有完整坐标")
        values.append(_number(token[0]))
        index = token.end()
    return values, index


def _path_parts(value):
    parts = []
    points = []
    current = (0.0, 0.0)
    command = ""
    previous_op = ""
    previous_control = current
    index = 0
    segments = 0
    while (index := PATH_SPACING.match(value, index).end()) < len(value):
        if value[index].isalpha():
            command = value[index]
            index += 1
        op = command.upper()
        if op not in PATH_COMMANDS:
            raise ValueError(f"不支持的路径指令 {command or '(空)'}")
        if op != "M" and not points:
            raise ValueError("路径必须以 M 起始且具有完整坐标")
        values, index = _path_parameters(value, index, op)
        segments += 1
        if segments > 800:
            raise ValueError("路径节点过多")
        relative = command.islower()
        x, y = current
        if op == "Z":
            current = points[0]
            if len(points) > 1:
                parts.append((points, True))
            points = [current]
            command = ""
        elif op == "H":
            current = x + values[0] if relative else values[0], y
            points.append(current)
        elif op == "V":
            current = x, y + values[0] if relative else values[0]
            points.append(current)
        elif op == "A":
            end_x, end_y = values[-2:]
            end = (x + end_x, y + end_y) if relative else (end_x, end_y)
            points.extend(_arc_points(current, end, *values[:5]))
            current = end
        else:
            coords = list(zip(values[::2], values[1::2]))
            if relative:
                coords = [(cx + x, cy + y) for cx, cy in coords]
            current = coords[-1]
            if op == "M":
                if len(points) > 1:
                    parts.append((points, False))
                points = [current]
                command = "l" if relative else "L"
            elif op == "L":
                points.append(current)
            else:
                if op in {"S", "T"}:
                    family = {"C", "S"} if op == "S" else {"Q", "T"}
                    control = (x, y)
                    if previous_op in family:
                        control = (2 * x - previous_control[0], 2 * y - previous_control[1])
                    coords.insert(0, control)
                previous_control = coords[-2]
                points.extend(_curve_points([points[-1], *coords]))
        previous_op = op
    if len(points) > 1:
        parts.append((points, False))
    if not parts:
        raise ValueError("路径没有可绘制线段")
    return parts


def _geometry(node):
    tag = node.tag
    if tag in {"path", "polyline", "polygon"}:
        if tag == "path":
            parts = _path_parts(node.get("d", ""))
        else:
            coords = [_number(v) for v in _tokens(node.get("points", ""), NUMBER)]
            if len(coords) % 2 or len(coords) < (6 if tag == "polygon" else 4):
                raise ValueError("点坐标不完整")
            parts = [(list(zip(coords[::2], coords[1::2])), tag == "polygon")]
        return _point_bounds(p for points, _ in parts for p in points), parts
    if tag == "line":
        endpoints = [(_n(node, "x1"), _n(node, "y1")), (_n(node, "x2"), _n(node, "y2"))]
        return _point_bounds(endpoints), endpoints
    if tag in {"circle", "ellipse"}:
        x, y = _n(node, "cx"), _n(node, "cy")
        if tag == "circle":
            rx = ry = _n(node, "r")
        else:
            rx, ry = _n(node, "rx"), _n(node, "ry")
        return (x - rx, y - ry, x + rx, y + ry), None
    x, y = _n(node, "x"), _n(node, "y")
    return (x, y, x + _n(node, "width"), y + _n(node, "height")), None


def _outside(bounds, dx=0, dy=0):
    left, top, right, bottom = bounds
    epsilon = 1e-6
    return (left + dx < -epsilon or top + dy < -epsilon
            or right + dx > WIDTH + 10 or bottom + dy > HEIGHT + 10)


def _font_size(style):
    size = _number(style["font-size"])
    if not 0 < size <= 720:
        raise ValueError("SVG 字号必须在 0 到 720 px 之间")
    return size


def _bold(style):
    weight = style["font-weight"]
    return weight in {"bold", "bolder"} or (weight.isdecimal() and int(weight) >= 600)


def _text_delta(node, key, size):
    value = node.get(key, "0")
    return _number(value[:-2]) * size if value.endswith("em") else _number(value)


@dataclass
class TextRow:
    x: float
    y: float
    anchor: str
    runs: list

    def bounds(self):
        widths = [sum(map(glyph_width, text)) * _font_size(style) * (1.04 if _bold(style) else 1)
                  for text, style in self.runs]
        size = max(_font_size(style) for _, style in self.runs)
        width = sum(widths)
        offset = {"middle": width / 2, "end": width}.get(self.anchor, 0)
        return self.x - offset, self.y - size * 0.84, self.x - offset + width, self.y + size * 0.19


def _text_rows(node, style):
    origin_x = _n(node, "x")
    current = TextRow(origin_x + _text_delta(node, "dx", _font_size(style)),
                      _n(node, "y") + _text_delta(node, "dy", _font_size(style)),
                      style["text-anchor"], [])
    rows = [current]

    def add_text(value, inherited):
        if not value or not value.strip():
            if value and current.runs and not re.search(r"[\r\n]", value):
                current.runs.append((" ", inherited))
            return
        part = re.sub(r"\s+", " ", value)
        if not current.runs:
            part = part.lstrip()
        current.runs.append((part, inherited))

    def visit(element, inherited):
        nonlocal current
        add_text(element.text, inherited)
        for span in element:
            span_style = _style(span, inherited)
            size = _font_size(span_style)
            sx, sy = _translation(span.get("transform", ""))
            dx, dy = _text_delta(span, "dx", size) + sx, _text_delta(span, "dy", size) + sy
            if "x" in span.attrib or "y" in span.attrib or dx or dy:
                if "x" in span.attrib:
                    x = _n(span, "x")
                elif dy or "y" in span.attrib:
                    x = origin_x
                else:
                    x = current.bounds()[2] if current.runs else current.x
                current = TextRow(x + dx, _n(span, "y", current.y) + dy, span_style["text-anchor"], [])
                rows.append(current)
            visit(span, span_style)
            add_text(span.tail, inherited)

    visit(node, style)
    for row in rows:
        while row.runs:
            value, run_style = row.runs[-1]
            if value.rstrip():
                row.runs[-1] = (value.rstrip(), run_style)
                break
            row.runs.pop()
    return [row for row in rows if row.runs]


def _text_slots(root):
    def visit(node):
        if (node.text or "").strip() or node.get("data-empty-text"):
            yield node, "text"
        for span in node:
            yield from visit(span)
            if (span.tail or "").strip() or span.get("data-empty-tail"):
                yield span, "tail"

    return (slot for text in root.iter("text") for slot in visit(text))


def extract_svg_texts(svg: str) -> list[dict]:
    root = _clean_root(svg)
    return [
        {"id": f"t{index}", "index": index, "text": getattr(node, key)}
        for index, (node, key) in enumerate(_text_slots(root))
        if (getattr(node, key) or "").strip()
    ]


def patch_svg_texts(svg: str, patches: dict[str, str]) -> str:
    root = _clean_root(svg)
    for index, (node, key) in enumerate(list(_text_slots(root))):
        name = f"t{index}"
        if name in patches or str(index) in patches:
            value = patches.get(name, patches.get(str(index)))
            setattr(node, key, value)
            if value.strip():
                node.attrib.pop(f"data-empty-{key}", None)
            else:
                node.set(f"data-empty-{key}", "1")
    return ET.tostring(root, encoding="unicode")


def _overlap(a, b):
    width = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    height = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return width * height > 0.55 * min((a[2] - a[0]) * (a[3] - a[1]),
                                      (b[2] - b[0]) * (b[3] - b[1]))


def check_svg_quality(svg: str) -> list[str]:
    try:
        root, issues = _read_svg(svg)
        gradients = _definitions(root, "linearGradient")
        clips = _definitions(root, "clipPath")
        for identifier, gradient in gradients.items():
            try:
                _gradient_angle(gradient)
                if not _gradient_stops(gradient):
                    issues.append(f"渐变 {identifier} 缺少有效止点")
            except ValueError as exc:
                issues.append(f"渐变 {identifier}：{exc}")
        for identifier, clip in clips.items():
            rect = clip.find("rect")
            try:
                if rect is None or _n(rect, "width") <= 0 or _n(rect, "height") <= 0:
                    issues.append(f"裁剪 {identifier} 必须包含有效的矩形")
                else:
                    _geometry(rect)
                    _radius(rect, _n(rect, "width"), _n(rect, "height"))
            except ValueError as exc:
                issues.append(f"裁剪 {identifier}：{exc}")
        rows = []
        objects = list(_visible_objects(root))
        if not objects:
            issues.append("SVG 没有可绘制内容")
        for node, dx, dy, style in objects:
            label = node.get("id") or node.tag
            try:
                _number(style["stroke-width"])
                _fraction(style["fill-opacity"])
                _fraction(style["stroke-opacity"])
                for key in ("fill", "stroke"):
                    if (identifier := _ref(style[key])) and identifier not in gradients:
                        issues.append(f"<{label}> 引用了未定义的渐变 {identifier}")
                if (clip := _ref(node.get("clip-path", ""))) and (node.tag != "image" or clip not in clips):
                    issues.append(f"<{label}> 只有图片可以引用本页的矩形裁剪 {clip}")
                if node.tag == "text":
                    text_rows = _text_rows(node, style)
                    if not text_rows and not any(
                        any(k in span.attrib for k in ("data-empty-text", "data-empty-tail")) for span in node.iter()
                    ):
                        issues.append("SVG 含空文字元素")
                    for row in text_rows:
                        if not any(_fraction(run_style["opacity"]) and (
                            run_style["fill"] != "none" and _fraction(run_style["fill-opacity"])
                        ) for _, run_style in row.runs):
                            continue
                        if len(rows) >= 250:
                            return [*issues, "SVG 页面文字行数过多"]
                        text = "".join(value for value, _ in row.runs)[:28]
                        box = tuple(v + (dx if i % 2 == 0 else dy) for i, v in enumerate(row.bounds()))
                        if _outside(box):
                            issues.append(f"文字「{text}」超出画布")
                        for other_text, other_box in rows:
                            if _overlap(box, other_box):
                                issues.append(f"文字「{text}」与「{other_text}」大面积重叠")
                                break
                        rows.append((text, box))
                    continue
                bounds, _ = _geometry(node)
                if bounds[0] > bounds[2] or bounds[1] > bounds[3]:
                    issues.append(f"<{label}> 的宽高不能为负数")
                elif _outside(bounds, dx, dy):
                    issues.append(f"<{label}> 坐标超出画布")
                if (node.tag == "image" and node.get("href")
                        and (bounds[0] == bounds[2] or bounds[1] == bounds[3] or not _fraction(style["opacity"]))):
                    issues.append("图片槽必须有正尺寸且可见")
                if node.tag in {"rect", "image"}:
                    _n(node, "rx")
                    _n(node, "ry")
            except ValueError as exc:
                issues.append(f"<{label}> {exc}")
        if not rows:
            issues.append("没有可编辑的教学文字")
        return list(dict.fromkeys(issues))
    except ValueError as exc:
        return [str(exc)]


def _definitions(root, tag):
    return {node.get("id"): node for defs in root.iter("defs") for node in defs
            if node.tag == tag and node.get("id")}


def _placeholder(node, clips):
    attrs = {key: node.get(key, "0") for key in ("x", "y", "width", "height")}
    clip = clips.get(_ref(node.get("clip-path", "")))
    clip_rect = clip.find("rect") if clip is not None else None
    if clip_rect is not None:
        attrs["rx"] = clip_rect.get("rx", clip_rect.get("ry", "14"))
    else:
        attrs["rx"] = "14"
    for key in ("id", "transform", "opacity"):
        if key in node.attrib:
            attrs[key] = node.get(key)
    return ET.Element("rect", {**attrs, "fill": "#E9EFEE", "stroke": "#BCCDC9", "stroke-width": "1.5"})


def hydrate_svg_for_preview(svg: str) -> str:
    root = _clean_root(svg)
    parents = {node: parent for parent in root.iter() for node in parent}
    slots = list(_text_slots(root))
    for node in root.iter():
        node.attrib.pop("data-text-id", None)
    for index, (node, key) in enumerate(slots):
        value = getattr(node, key)
        if not (value or "").strip():
            continue
        target = node
        # 给混排文字的每个可编辑片段独立的点击区域，保留原有行坐标和样式。
        if key == "tail":
            parent = parents[node]
            target = ET.Element("tspan")
            parent.insert(list(parent).index(node) + 1, target)
            node.tail = None
            target.text = value
        elif len(node):
            target = ET.Element("tspan")
            node.insert(0, target)
            node.text = None
            target.text = value
        target.set("data-text-id", f"t{index}")
    clips = _definitions(root, "clipPath")
    for parent in root.iter():
        for i, node in enumerate(list(parent)):
            if node.tag != "image":
                continue
            uri = ppt_client.asset_data_uri(node.get("href", "").removeprefix("ASSET:"))
            if uri:
                node.set("href", uri)
                node.set("preserveAspectRatio", "xMidYMid slice")
            else:
                parent.remove(node)
                parent.insert(i, _placeholder(node, clips))
    return ET.tostring(root, encoding="unicode")


def _emu(value):
    return round(value * EMU_PER_PX)


def _add_alpha(color, opacity):
    if opacity < 1:
        alpha = OxmlElement("a:alpha")
        alpha.set("val", str(round(opacity * 100_000)))
        color._color._xClr.append(alpha)


def _gradient_stops(gradient):
    stops = []
    for stop in gradient.findall("stop"):
        paint = stop.get("stop-color", "#000000")
        try:
            offset = max(stops[-1][0] if stops else 0, _fraction(stop.get("offset", "0")))
            stops.append((offset, _rgb(paint),
                          _fraction(stop.get("stop-opacity", "1"))))
        except ValueError:
            continue
    return (stops[0], stops[-1]) if stops else ()


def _gradient_angle(gradient):
    def coord(key, default):
        value = gradient.get(key, default)
        return _number(value[:-1]) / 100 if value.endswith("%") else _number(value)

    dx = coord("x2", "100%") - coord("x1", "0%")
    dy = coord("y2", "0%") - coord("y1", "0%")
    return math.degrees(math.atan2(-dy, dx)) % 360


def _solid_color(value, gradients):
    gradient = gradients.get(_ref(value))
    if gradient is not None and (stops := _gradient_stops(gradient)):
        return stops[0][1]
    try:
        return _rgb(value)
    except ValueError:
        return (0, 0, 0)


def _apply_fill(fill, paint, opacity, gradients):
    if paint == "none":
        fill.background()
        return
    gradient = gradients.get(_ref(paint))
    stops = _gradient_stops(gradient) if gradient is not None else ()
    if stops and stops[0] != stops[-1]:
        fill.gradient()
        fill.gradient_angle = _gradient_angle(gradient)
        for target, (offset, color, alpha) in zip(fill.gradient_stops, stops):
            target.position = offset
            target.color.rgb = RGBColor(*color)
            _add_alpha(target.color, alpha * opacity)
    else:
        fill.solid()
        fill.fore_color.rgb = RGBColor(*_solid_color(paint, gradients))
        _add_alpha(fill.fore_color, opacity * (stops[0][2] if stops else 1))


def _apply_stroke(shape, style, gradients):
    stroke = style["stroke"]
    width = _number(style["stroke-width"])
    if stroke == "none" or width <= 0:
        shape.line.fill.background()
    else:
        shape.line.width = _emu(width)
        shape.line.color.rgb = RGBColor(*_solid_color(stroke, gradients))
        _add_alpha(shape.line.color, _fraction(style["opacity"]) * _fraction(style["stroke-opacity"]))


def _add_text(slide, row, dx, dy, gradients):
    left, top, right, bottom = row.bounds()
    size = max(_font_size(style) for _, style in row.runs)
    padding = size * 0.25
    width = right - left + padding
    left -= {"middle": padding / 2, "end": padding}.get(row.anchor, 0)
    shape = slide.shapes.add_textbox(_emu(left + dx), _emu(top + dy),
                                    _emu(width), _emu(bottom - top + padding))
    frame = shape.text_frame
    frame.margin_top = frame.margin_bottom = frame.margin_left = frame.margin_right = 0
    frame.word_wrap = False
    frame.auto_size = MSO_AUTO_SIZE.NONE
    paragraph = frame.paragraphs[0]
    paragraph.alignment = {"middle": PP_ALIGN.CENTER, "end": PP_ALIGN.RIGHT}.get(row.anchor, PP_ALIGN.LEFT)
    paragraph.space_before = paragraph.space_after = Pt(0)
    for content, style in row.runs:
        run = paragraph.add_run()
        run.text = content
        font = run.font
        typeface = style["font-family"].split(",")[0]
        if typeface in {"sans-serif", "serif", "monospace", "system-ui"}:
            typeface = FONT
        font.name = typeface
        font.size = Pt(_font_size(style) * 0.75)
        font.bold = _bold(style)
        properties = run._r.get_or_add_rPr()
        east_asian = OxmlElement("a:ea")
        east_asian.set("typeface", typeface)
        properties.append(east_asian)
        _apply_fill(font.fill, style["fill"], _fraction(style["opacity"]) * _fraction(style["fill-opacity"]),
                    gradients)


def _radius(node, width, height):
    rx = _n(node, "rx", _n(node, "ry"))
    ry = _n(node, "ry", rx)
    return max(0, min(rx, width / 2)), max(0, min(ry, height / 2))


def _add_box(slide, box, radius=(0, 0), oval=False):
    x, y, right, bottom = box
    width, height = right - x, bottom - y
    rounded = min(radius) > 0
    kind = MSO_SHAPE.OVAL if oval else (MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE)
    shape = slide.shapes.add_shape(kind, _emu(x), _emu(y), _emu(width), _emu(height))
    if rounded and not oval:
        shape.adjustments[0] = min(radius) / min(width, height)
    return shape


def _rounded_mask(draw, box, rx, ry, alpha):
    if not min(rx, ry):
        draw.rectangle(box, fill=alpha)
        return
    if rx == ry:
        draw.rounded_rectangle(box, rx, fill=alpha)
        return
    x, y, right, bottom = box
    if x + rx <= right - rx:
        draw.rectangle((x + rx, y, right - rx, bottom), fill=alpha)
    if y + ry <= bottom - ry:
        draw.rectangle((x, y + ry, right, bottom - ry), fill=alpha)
    for cx, cy, angle in ((x, y, 180), (right - 2 * rx, y, 270),
                          (right - 2 * rx, bottom - 2 * ry, 0), (x, bottom - 2 * ry, 90)):
        draw.pieslice((cx, cy, cx + 2 * rx, cy + 2 * ry), angle, angle + 90, fill=alpha)


def _picture(node, box, clip, opacity):
    path = ppt_client.asset_path(node.get("href", "").removeprefix("ASSET:"))
    x, y, right, bottom = box
    width, height = right - x, bottom - y
    with Image.open(path) as original:
        image = ImageOps.exif_transpose(original).convert("RGBA")
    factor = min(2, 2560 / max(width, height))
    size = max(1, round(width * factor)), max(1, round(height * factor))
    image = ImageOps.fit(image, size, Image.Resampling.LANCZOS)
    if clip is not None or opacity < 1:
        mask = Image.new("L", size)
        draw = ImageDraw.Draw(mask)
        alpha = round(opacity * 255)
        clip_rect = clip.find("rect") if clip is not None else None
        if clip_rect is not None:
            # 裁剪坐标使用 SVG 用户坐标，图片在组内平移前先生成遮罩。
            cx, cy, cr, cb = _geometry(clip_rect)[0]
            ix, iy = _n(node, "x"), _n(node, "y")
            coords = tuple(round(value * factor) for value in (cx - ix, cy - iy, cr - ix, cb - iy))
            rx, ry = _radius(clip_rect, cr - cx, cb - cy)
            _rounded_mask(draw, coords, round(rx * factor), round(ry * factor), alpha)
        else:
            draw.rectangle((0, 0, *size), fill=alpha)
        image.putalpha(ImageChops.multiply(image.getchannel("A"), mask))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    buffer.seek(0)
    return buffer


def _freeform(slide, parts, dx, dy, fill):
    first = parts[0][0][0]
    builder = slide.shapes.build_freeform(*first, scale=EMU_PER_PX)
    for index, (points, closed) in enumerate(parts):
        if index:
            builder.move_to(*points[0])
        builder.add_line_segments(points[1:], close=closed or fill != "none")
    return builder.convert_to_shape(_emu(dx), _emu(dy))


def compile_svg_to_slide(presentation, svg: str, notes: str = ""):
    root = _clean_root(svg)
    presentation.slide_width, presentation.slide_height = _emu(WIDTH), _emu(HEIGHT)
    blank = next((item for item in presentation.slide_layouts if item.name.lower() in {"blank", "空白"}),
                 presentation.slide_layouts[-1])
    slide = presentation.slides.add_slide(blank)
    gradients = _definitions(root, "linearGradient")
    clips = _definitions(root, "clipPath")
    background_written = False

    for node, dx, dy, style in _visible_objects(root):
        paint = style["fill"]
        opacity = _fraction(style["opacity"])
        fill_opacity = opacity * _fraction(style["fill-opacity"])
        tag = node.tag
        if tag == "text":
            for row in _text_rows(node, style):
                _add_text(slide, row, dx, dy, gradients)
            continue

        bounds, points = _geometry(node)
        x, y, right, bottom = box = tuple(v + (dx if i % 2 == 0 else dy) for i, v in enumerate(bounds))
        width, height = right - x, bottom - y

        if tag == "image" and width > 0 and height > 0:
            clip = clips.get(_ref(node.get("clip-path", "")))
            try:
                picture = _picture(node, box, clip, opacity)
            except (OSError, ValueError, Image.DecompressionBombError):
                node = _placeholder(node, clips)
                tag = "rect"
                paint = node.get("fill")
                style.update({"stroke": node.get("stroke"), "stroke-width": node.get("stroke-width")})
            else:
                slide.shapes.add_picture(picture, _emu(x), _emu(y), _emu(width), _emu(height))
                continue

        if tag == "line":
            (x1, y1), (x2, y2) = points
            shape = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, _emu(x1 + dx), _emu(y1 + dy),
                                               _emu(x2 + dx), _emu(y2 + dy))
        elif tag in {"path", "polyline", "polygon"}:
            shape = _freeform(slide, points, dx, dy, paint)
        elif width > 0 and height > 0 and tag in {"rect", "circle", "ellipse"}:
            radius = _radius(node, width, height) if tag == "rect" else (0, 0)
            if (tag == "rect" and not background_written and box == (0, 0, WIDTH, HEIGHT)
                    and paint != "none" and not any(radius)):
                _apply_fill(slide.background.fill, paint, fill_opacity, gradients)
                background_written = True
                if style["stroke"] == "none":
                    continue
                paint = "none"
            shape = _add_box(slide, box, radius, oval=tag != "rect")
        else:
            continue

        if tag != "line":
            _apply_fill(shape.fill, paint, fill_opacity, gradients)
        _apply_stroke(shape, style, gradients)
        if tag in {"line", "path", "polyline"} and _ref(node.get("marker-end", "")):
            arrow = OxmlElement("a:tailEnd")
            arrow.set("type", "triangle")
            shape._element.spPr.get_or_add_ln().append(arrow)

    if notes:
        slide.notes_slide.notes_text_frame.text = notes
    return slide
