from copy import deepcopy
from dataclasses import dataclass
from functools import cache
from io import BytesIO

from pptx import Presentation
from pptx.enum.dml import MSO_FILL
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.opc.constants import CONTENT_TYPE, RELATIONSHIP_TYPE
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from pptx.parts.slide import SlideLayoutPart

from slide_models import TEMPLATE_DIR, Slide, page_layout, slide_lines
from slide_render import FONT, HEIGHT, WIDTH, Box, Scene, Shape, circle_diagram


SPLIT_SLOTS = {"role": 3, "title": 4, "left_title": 8, "left": 9, "right_title": 12, "right": 13, "source": 17}
DATA_SLOTS = {"role": 3, "title": 4, "caption": 8, "right_title": 9, "right": 10, "source": 12}
ARTWORK_TYPES = {MSO_SHAPE.RECTANGLE: "rect", MSO_SHAPE.ROUNDED_RECTANGLE: "rect", MSO_SHAPE.OVAL: "ellipse"}


@dataclass(frozen=True)
class Slot:
    index: int
    box: Box
    font: str
    size: int
    color: str
    bold: bool
    center: bool
    title: bool
    middle: bool

    @property
    def placeholder_index(self):
        return 0 if self.title else self.index

    def write(self, scene: Scene, text: str, *, size: int | None = None, color: str | None = None):
        size = size or self.size
        scene.text(self.box, text, size, color or self.color, font=self.font, bold=self.bold, center=self.center,
                   minimum=min(18, size), placeholder=self.placeholder_index, middle=self.middle)


@dataclass(frozen=True)
class Frame:
    name: str
    slots: dict[str, Slot]
    artwork: tuple[Shape, ...]
    data_box: Box | None = None

    def scene(self) -> Scene:
        return Scene("", layout=self.name, artwork=self.artwork)


def coordinates(presentation, shape) -> Box:
    x = WIDTH / presentation.slide_width
    y = HEIGHT / presentation.slide_height
    return shape.left * x, shape.top * y, shape.width * x, shape.height * y


def read_slot(presentation, shape, title: bool) -> Slot:
    # 正文有单独着色的项目符号，以实际正文的文字格式为准。
    paragraph = shape.text_frame.paragraphs[0]
    run = max(paragraph.runs, key=lambda part: len(part.text.strip()))
    font = run.font
    return Slot(shape.shape_id, coordinates(presentation, shape), font.name or FONT, round(font.size.pt / 0.75),
                str(font.color.rgb), bool(font.bold), paragraph.alignment == PP_ALIGN.CENTER, title,
                shape.text_frame.vertical_anchor == MSO_ANCHOR.MIDDLE)


def read_artwork(presentation, shape) -> Shape:
    box = coordinates(presentation, shape)
    kind = ARTWORK_TYPES[shape.auto_shape_type]
    border = shape.line.fill
    stroke = str(border.fore_color.rgb) if border.type == MSO_FILL.SOLID else ""
    alpha = shape._element.xpath("./p:spPr/a:solidFill/*/a:alpha")
    opacity = int(alpha[0].get("val")) / 100000 if alpha else 1
    radius = min(box[2:]) * shape.adjustments[0] if shape.auto_shape_type == MSO_SHAPE.ROUNDED_RECTANGLE else 0
    return Shape(kind, box, str(shape.fill.fore_color.rgb), stroke, float(shape.line.width.pt / 0.75), radius, opacity)


def add_layout(slide, name: str, slots: dict[str, Slot], artwork_ids: set[int]):
    # SlideForge 把设计存为原页里的形状。将这些形状复制到命名版式，以后可以从该版式新建页面。
    source_layout = slide.slide_layout
    master = source_layout.slide_master
    element = deepcopy(source_layout._element)
    design = deepcopy(slide._element.cSld)
    element.replace(element.cSld, design)
    element.set("type", "cust")
    element.set("preserve", "1")
    design.set("name", name)
    by_shape = {slot.index: slot for slot in slots.values()}
    for shape in slide.shapes:
        if shape.shape_id in artwork_ids:
            continue
        original = design.spTree.xpath(f"./*[*/p:cNvPr/@id='{shape.shape_id}']")[0]
        slot = by_shape.get(shape.shape_id)
        if slot is None:
            design.spTree.remove(original)
            continue
        placeholder = OxmlElement("p:ph")
        placeholder.set("idx", str(slot.placeholder_index))
        placeholder.set("type", "title" if slot.title else "body")
        original.xpath("./p:nvSpPr/p:nvPr")[0].append(placeholder)
        for text in original.xpath(".//a:t"):
            text.text = ""

    package = master.part.package
    path = package.next_partname("/ppt/slideLayouts/slideLayout%d.xml")
    part = SlideLayoutPart(path, CONTENT_TYPE.PML_SLIDE_LAYOUT, package, element)
    part.relate_to(master.part, RELATIONSHIP_TYPE.SLIDE_MASTER)
    rid = master.part.relate_to(part, RELATIONSHIP_TYPE.SLIDE_LAYOUT)
    layout_ids = master._element.sldLayoutIdLst
    entry = OxmlElement("p:sldLayoutId")
    entry.set("id", str(max(int(item.get("id")) for item in layout_ids) + 1))
    entry.set(qn("r:id"), rid)
    layout_ids.append(entry)


@cache
def load_template(master: str, cover_slots: tuple[tuple[str, int], ...]):
    ppt = Presentation(TEMPLATE_DIR / master)
    frames = {}
    # 上游四套原档共用第 5 页对照结构和第 9 页数据结构。
    for key, name, page_index, slot_ids in (
        ("cover", "SlideForge · 封面", 0, dict(cover_slots)),
        ("split", "SlideForge · 双栏", 4, SPLIT_SLOTS),
        ("compare", "SlideForge · 对照", 4, {**SPLIT_SLOTS, "versus": 15}),
        ("data", "SlideForge · 数据解读", 8, DATA_SLOTS),
    ):
        slide = ppt.slides[page_index]
        shapes = {shape.shape_id: shape for shape in slide.shapes}
        artwork = {
            shape_id: read_artwork(ppt, shape) for shape_id, shape in shapes.items()
            if shape.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and not shape.text.strip()
            and (key != "split" or shape_id != 14)
        }
        slots = {field: read_slot(ppt, shapes[shape_id], field == "title") for field, shape_id in slot_ids.items()}
        data_box = None
        if key == "data":
            x, y, width, height = coordinates(ppt, shapes[7])
            data_box = (x, y, width, min(height, slots["caption"].box[1] - y - 10))
        add_layout(slide, name, slots, set(artwork))
        frames[key] = Frame(name, slots, tuple(artwork.values()), data_box)

    for sample in list(ppt.slides._sldIdLst):
        ppt.slides._sldIdLst.remove(sample)
        ppt.part.drop_rel(sample.rId)
    buffer = BytesIO()
    ppt.save(buffer)
    return buffer.getvalue(), frames


def native_template(template: dict):
    return load_template(template["master"], tuple(template["coverSlots"].items()))


def cover_scene(template: dict, title: str, grade: str) -> Scene:
    frame = native_template(template)[1]["cover"]
    scene = frame.scene()
    frame.slots["title"].write(scene, title or "教学课件")
    frame.slots["subtitle"].write(scene, grade)
    if "section" in frame.slots:
        frame.slots["section"].write(scene, "教学课件", color=template.get("coverSectionInk"))
    return scene


def combine(*parts: str) -> str:
    return "\n".join(part for part in parts if part.strip())


def column_content(page: Slide, layout: str):
    focus, points, tasks = page.focus, slide_lines(page.points), slide_lines(page.tasks)
    if layout == "compare":
        left, right = (page.labels + ["", ""])[:2]
        return (left, combine(focus, points)), (right, tasks)
    if layout == "example":
        return ("例题", combine(focus, tasks)), ("解题步骤", slide_lines(page.points, numbered=True))
    if layout == "practice":
        return ("题目与要求", combine(focus, points, tasks)), ("演算区", "")
    if layout == "summary":
        return ("本课结论", focus or points), ("回顾与练习", combine(points if focus else "", tasks))
    if layout in {"steps", "experiment"}:
        cut = len(page.points) if page.tasks else (len(page.points) + 1) // 2
        left = combine(focus, slide_lines(page.points[:cut], numbered=True))
        return ("操作步骤", left), ("课堂任务" if tasks else "后续步骤",
                                    tasks or slide_lines(page.points[cut:], numbered=True, start=cut + 1))
    if page.diagram:
        return ("概念", combine(focus, points, tasks)), ("图示", "")
    return ("核心概念", focus or points), ("要点与任务", combine(points if focus else "", tasks))


def page_scene(template: dict, page: Slide) -> Scene:
    layout = page_layout(page)
    key = "data" if layout == "experiment" and page.table else "compare" if layout == "compare" else "split"
    frame = native_template(template)[1][key]
    scene, slots = frame.scene(), frame.slots
    slots["role"].write(scene, page.role)
    slots["title"].write(scene, page.title)
    slots["source"].write(scene, f"参考 · {page.source}" if page.source else "")
    if key == "data":
        slots["caption"].write(scene, page.focus or "实验记录")
        slots["right_title"].write(scene, "操作与讨论")
        slots["right"].write(scene, combine(slide_lines(page.points, numbered=True), slide_lines(page.tasks)), size=23)
        scene.table(frame.data_box, [page.table.headers, *page.table.rows], template["colors"])
        return scene

    left, right = column_content(page, layout)
    special_right = layout == "practice" or (layout == "concept" and page.diagram)
    for side, (heading, content) in (("left", left), ("right", right)):
        slots[f"{side}_title"].write(scene, heading if content or (side == "right" and special_right) else "")
        slots[side].write(scene, content, size=30)
    if key == "compare":
        slots["versus"].write(scene, "VS")
    x, y, width, height = slots["right"].box
    if layout == "concept" and page.diagram:
        size = min(width, height) - 18
        circle_diagram(scene, x + (width - size) / 2, y + 4, size, template["colors"])
    if layout == "practice":
        for offset in (0.25, 0.55, 0.85):
            scene.line((x, y + height * offset), (x + width, y + height * offset), template["colors"]["accent"])
    return scene
