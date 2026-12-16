import math
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

from slide_render import HEIGHT, WIDTH, Scene, as_svg


Kind = Literal["flow", "geometry", "function"]
Ratio = Literal["16:9", "4:3", "1:1"]
Palette = Literal["textbook", "chalk", "projection"]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
WIDTHS = {"16:9": WIDTH, "4:3": 960, "1:1": 720}
COLORS = {
    "textbook": ("F7F5EE", "173A34", "187A69", "E1EEE8", "93B7A9"),
    "chalk": ("16342C", "F7F3DA", "F4D085", "234639", "608A7A"),
    "projection": ("F0F5FE", "162D50", "265CB6", "DFEBFA", "91B0D6"),
}


class Node(BaseModel):
    title: ShortText
    label: str = Field(default="", max_length=60)


class Flow(BaseModel):
    kind: Literal["flow"] = "flow"
    nodes: list[Node] = Field(min_length=2, max_length=8)


class Point(BaseModel):
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12)]
    x: float = Field(ge=-1000, le=1000)
    y: float = Field(ge=-1000, le=1000)


class Segment(BaseModel):
    start: str
    end: str
    label: str = Field(default="", max_length=30)


class Circle(BaseModel):
    center: str
    radius: float = Field(gt=0, le=1000)


class Geometry(BaseModel):
    kind: Literal["geometry"] = "geometry"
    points: list[Point] = Field(min_length=1, max_length=12)
    segments: list[Segment] = Field(default_factory=list, max_length=18)
    circles: list[Circle] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def check_labels(self):
        names = {point.label for point in self.points}
        if len(names) != len(self.points):
            raise ValueError("点名不能重复")
        if any(edge.start == edge.end or edge.start not in names or edge.end not in names for edge in self.segments):
            raise ValueError("线段端点需要使用两个不同的已有点名")
        if any(circle.center not in names for circle in self.circles):
            raise ValueError("圆心需要使用已有点名")
        return self


class FunctionPlot(BaseModel):
    kind: Literal["function"] = "function"
    function: Literal["linear", "quadratic", "abs", "sin", "reciprocal"] = "quadratic"
    a: float = Field(default=1, ge=-100, le=100)
    h: float = Field(default=0, ge=-100, le=100)
    k: float = Field(default=0, ge=-100, le=100)
    xMin: float = Field(default=-5, ge=-100, le=100)
    xMax: float = Field(default=5, ge=-100, le=100)
    yMin: float = Field(default=-5, ge=-100, le=100)
    yMax: float = Field(default=10, ge=-100, le=100)

    @model_validator(mode="after")
    def check_bounds(self):
        if self.xMax - self.xMin < .01 or self.yMax - self.yMin < .01:
            raise ValueError("坐标轴最大值需要大于最小值")
        return self


Drawing = Annotated[Flow | Geometry | FunctionPlot, Field(discriminator="kind")]


class Illustration(BaseModel):
    title: ShortText
    ratio: Ratio = "16:9"
    palette: Palette = "textbook"
    drawing: Drawing


def sample(kind: Kind) -> Illustration:
    if kind == "flow":
        return Illustration(title="光伏发电与输电", drawing=Flow(nodes=[
            Node(title="光伏组件", label="太阳能转换为直流电"),
            Node(title="逆变器", label="直流转换为交流电"),
            Node(title="升压变压器", label="示意升压至 35 kV"),
            Node(title="输电线路", label="交流电送入电网"),
        ]))
    if kind == "geometry":
        return Illustration(title="圆的半径与直径", drawing=Geometry(
            points=[Point(label="A", x=-4, y=0), Point(label="O", x=0, y=0), Point(label="B", x=4, y=0)],
            segments=[Segment(start="A", end="B", label="直径 = 2r")],
            circles=[Circle(center="O", radius=4)],
        ))
    return Illustration(title="二次函数的平移", drawing=FunctionPlot(h=1, k=-2))


def arrow(scene, start, end, color):
    scene.line(start, end, color, 3)
    angle = math.atan2(end[1] - start[1], end[0] - start[0])
    for wing in (-.55, .55):
        tip = (end[0] - 12 * math.cos(angle + wing), end[1] - 12 * math.sin(angle + wing))
        scene.line(tip, end, color, 3)


def flow_scene(scene, drawing, x, width, colors):
    _, ink, accent, tint, grid = colors
    columns = min(len(drawing.nodes), 4 if width >= 1200 else 3 if width >= 900 else 2)
    rows = math.ceil(len(drawing.nodes) / columns)
    gap = 35
    block_width = (width - 112 - gap * (columns - 1)) / columns
    block_height = min(132, (515 - gap * (rows - 1)) / rows)
    top = 156 + (515 - rows * block_height - (rows - 1) * gap) / 2
    last = None
    for index, node in enumerate(drawing.nodes):
        row, column = divmod(index, columns)
        if row % 2:
            column = columns - 1 - column
        left = x + 56 + column * (block_width + gap)
        y = top + row * (block_height + gap)
        scene.rectangle((left, y, block_width, block_height), tint, grid, 2)
        scene.rectangle((left, y, 5, block_height), accent)
        scene.text((left + 13, y + 5, block_width - 26, block_height * .48), node.title,
                   27, ink, bold=True, center=True, minimum=13, middle=True)
        scene.text((left + 13, y + block_height * .53, block_width - 26, block_height * .42), node.label,
                   19, ink, center=True, minimum=12, middle=True)
        if last:
            previous_x, previous_y = last
            if previous_y != y:
                arrow(scene, (left + block_width / 2, previous_y + block_height + 3), (left + block_width / 2, y - 4), accent)
            elif left > previous_x:
                arrow(scene, (previous_x + block_width + 4, y + block_height / 2), (left - 4, y + block_height / 2), accent)
            else:
                arrow(scene, (previous_x - 4, y + block_height / 2), (left + block_width + 4, y + block_height / 2), accent)
        last = (left, y)


def geometry_scene(scene, drawing, x, width, colors):
    _, ink, accent, tint, grid = colors
    points = {point.label:point for point in drawing.points}
    bounds = [(p.x, p.y) for p in points.values()]
    for circle in drawing.circles:
        p = points[circle.center]
        bounds.extend([(p.x-circle.radius, p.y-circle.radius), (p.x+circle.radius, p.y+circle.radius)])
    xs, ys = zip(*bounds)
    middle_x, middle_y = (min(xs)+max(xs))/2, (min(ys)+max(ys))/2
    scale = min((width - 230) / max(1, max(xs)-min(xs)), 390 / max(1, max(ys)-min(ys)))

    def position(label):
        p = points[label]
        return x + width / 2 + (p.x - middle_x) * scale, 407 - (p.y - middle_y) * scale

    for circle in drawing.circles:
        px, py = position(circle.center)
        r = circle.radius * scale
        scene.ellipse((px-r, py-r, 2*r, 2*r), tint, accent, 3)
    for segment in drawing.segments:
        start, end = position(segment.start), position(segment.end)
        scene.line(start, end, grid, 4)
        cx, cy = (start[0]+end[0])/2, (start[1]+end[1])/2
        label_x = max(x + 30, min(x + width - 266, cx - 118))
        scene.text((label_x, cy - 47, 236, 38), segment.label, 22, ink, center=True, minimum=13)
    for point in points.values():
        px, py = position(point.label)
        scene.ellipse((px-4, py-4, 8, 8), accent)
        scene.text((px + 10, py + 6, min(128, x + width - 25 - px), 32), point.label, 23, ink,
                   bold=True, minimum=12)


def formula(plot):
    inner = "x" if plot.h == 0 else f"(x {-plot.h:+g})"
    function = {"linear":inner, "quadratic":inner + "²", "abs":f"|{inner}|",
                "sin":f"sin({inner})", "reciprocal":f"1/{inner}"}[plot.function]
    return f"y = {plot.a:g}·{function} {plot.k:+g}"


def plot_scene(scene, plot, x, width, colors):
    paper, ink, accent, tint, grid = colors
    left, top, w, h = x+104, 203, width-190, 414
    span_x, span_y = plot.xMax - plot.xMin, plot.yMax - plot.yMin
    scene.rectangle((left, top, w, h), tint, grid, 2)
    scene.text((left, 153, w, 42), formula(plot), 27, accent, bold=True, minimum=17)
    for tick in range(6):
        px, py = left+w*tick/5, top+h*tick/5
        scene.line((px, top), (px, top+h), grid)
        scene.line((left, py), (left+w, py), grid)
        scene.text((px-39, top+h+8, 78, 29), f"{plot.xMin+span_x*tick/5:g}", 16, ink, center=True, minimum=12)
        scene.text((left-62, py-11, 57, 27), f"{plot.yMax-span_y*tick/5:g}", 16, ink, center=True, minimum=12)
    if plot.xMin <= 0 <= plot.xMax:
        px = left - plot.xMin / span_x * w
        arrow(scene, (px, top+h), (px, top-7), ink)
    if plot.yMin <= 0 <= plot.yMax:
        py = top + plot.yMax / span_y * h
        arrow(scene, (left, py), (left+w+7, py), ink)
    scene.text((left+w+16, top+h+2, 30, 30), "x", 19, ink)
    scene.text((left-62, top-40, 57, 27), "y", 19, ink, center=True)
    functions = {"linear":lambda t:t, "quadratic":lambda t:t*t, "abs":abs, "sin":math.sin,
                 "reciprocal":lambda t:1/t}
    previous = None
    for index in range(161):
        t = plot.xMin + span_x * index / 160 - plot.h
        if t == 0 and plot.function == "reciprocal":
            previous = None
            continue
        result = plot.a * functions[plot.function](t) + plot.k
        if result < plot.yMin or result > plot.yMax:
            previous = None
            continue
        current = left + w * index / 160, top + h * (plot.yMax-result) / span_y
        if previous and (plot.function != "reciprocal" or t*previous[1] > 0):
            scene.line(previous[0], current, accent, 4)
        previous = current, t


def illustration_scene(spec: Illustration, *, on_slide=False) -> Scene:
    width = WIDTHS[spec.ratio]
    x = (WIDTH - width) / 2 if on_slide else 0
    colors = COLORS[spec.palette]
    paper, ink, accent, _, _ = colors
    scene = Scene(paper)
    scene.rectangle((x+54, 57, 6, 65), accent)
    scene.text((x+76, 52, width-130, 78), spec.title, 42, ink, bold=True, minimum=20, middle=True)
    scene.line((x+54, 136), (x+width-54, 136), accent, 2)
    draw = {"flow":flow_scene, "geometry":geometry_scene, "function":plot_scene}[spec.drawing.kind]
    draw(scene, spec.drawing, x, width, colors)
    return scene


def illustration_svg(spec: Illustration) -> str:
    return as_svg(illustration_scene(spec), WIDTHS[spec.ratio], HEIGHT)
