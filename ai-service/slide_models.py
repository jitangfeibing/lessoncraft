import json
import re
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator, model_validator
from teaching_drawing import Illustration


TEMPLATE_DIR = Path(__file__).with_name("slide_templates")
TEMPLATES = json.loads((TEMPLATE_DIR / "catalog.json").read_text(encoding="utf-8"))

LAYOUTS = {
    "concept": "概念精讲",
    "visual": "图文并茂",
    "timeline": "时间轴 / 流程",
    "cards": "多卡片并列",
    "compare": "知识对照",
    "steps": "步骤与目标",
    "experiment": "实验记录",
    "example": "例题示范",
    "practice": "互动与练习",
    "summary": "课堂小结",
    "mindmap": "思维导图",
    "infographic": "信息图",
}

ROLE_LAYOUTS = {
    "导入": "visual",
    "目标": "steps",
    "讲解": "concept",
    "活动": "steps",
    "例题": "example",
    "练习": "practice",
    "小结": "summary",
}

SlideRole = Literal["导入", "目标", "讲解", "活动", "例题", "练习", "小结"]
SlideLayout = Literal[
    "concept", "visual", "timeline", "cards", "compare",
    "steps", "experiment", "example", "practice", "summary", "mindmap", "infographic",
]
VisualKind = Literal["none", "ai_image", "diagram_circle", "upload"]


class SlideTable(BaseModel):
    headers: list[str] = Field(min_length=2, max_length=4)
    rows: list[list[str]] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def check_columns(self):
        if any(len(row) != len(self.headers) for row in self.rows):
            raise ValueError("记录表的每一行必须与表头列数一致")
        return self


class SlideCard(BaseModel):
    heading: str = Field(default="", max_length=80)
    body: str = Field(default="", max_length=260)


class SlideImageSlot(BaseModel):
    slot: str
    prompt: str = ""
    asset: str = ""
    caption: str = ""
    size: str = "1536x1024"


class Slide(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex)
    title: str = Field(min_length=1, max_length=120)
    role: str = "讲解"
    layout: str | None = None
    subtitle: str = Field(default="", max_length=160)
    focus: str = Field(default="", max_length=300)
    points: list[str] = Field(default_factory=list, max_length=10)
    tasks: list[str] = Field(default_factory=list, max_length=6)
    labels: list[str] = Field(default_factory=list, max_length=2)
    cards: list[SlideCard] = Field(default_factory=list, max_length=4)
    table: SlideTable | None = None
    diagram: str | dict | None = None
    visualKind: str = "none"
    imagePrompt: str = Field(default="", max_length=600)
    imageAsset: str = Field(default="", max_length=120)
    imageCaption: str = Field(default="", max_length=120)
    interaction: str = Field(default="", max_length=240)
    illustration: Illustration | None = None
    source: str = Field(default="", max_length=240)
    notes: str = Field(default="", max_length=1000)
    svg: str = ""
    images: list[SlideImageSlot] = Field(default_factory=list)

    @field_validator("notes", mode="before")
    @classmethod
    def join_note_lines(cls, value):
        # 模型也会把多段讲稿返回成数组，保存后统一为 PowerPoint 的多行备注。
        if isinstance(value, list) and all(isinstance(line, str) for line in value):
            return "\n".join(value)
        return value


class SlideDeck(BaseModel):
    slides: list[Slide] = Field(min_length=1, max_length=30)
    reason: str = Field(default="", max_length=300)


class OutlineItem(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex[:12])
    title: str = Field(min_length=1, max_length=120)
    role: SlideRole = "讲解"
    layout: SlideLayout = "concept"
    summary: str = Field(default="", max_length=240)
    keyPoints: list[str] = Field(default_factory=list, max_length=6)
    visualKind: VisualKind = "none"
    visualHint: str = Field(default="", max_length=240)
    interactionHint: str = Field(default="", max_length=200)


class QuestionOption(BaseModel):
    value: str
    label: str
    hint: str = ""


class PlanQuestion(BaseModel):
    key: str
    label: str
    defaultValue: str
    options: list[QuestionOption]


class SlidePlanResponse(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    grade: str = Field(default="", max_length=40)
    subject: str = Field(default="", max_length=40)
    greeting: str = Field(default="", max_length=500)
    questions: list[PlanQuestion] = Field(default_factory=list)
    outline: list[OutlineItem] = Field(min_length=1, max_length=20)
    mode: str = "model"
    llmModel: str = ""


TEMPLATE_ALIASES = {
    "forge-academic": "swiss-academic",
    "forge-chalk": "chalk-studio",
    "forge-editorial": "editorial-warm",
    "forge-nordic": "stem-blueprint",
    "classroom": "lessoncraft-fresh",
    "inquiry": "stem-blueprint",
    "example": "vibrant-workshop",
    "review": "oriental-ink",
    "学术严谨": "swiss-academic",
    "黑板粉笔": "chalk-studio",
    "人文典雅": "editorial-warm",
    "北欧灰蓝": "stem-blueprint",
    "青禾课堂": "lessoncraft-fresh",
    "深蓝探究": "stem-blueprint",
    "暖陶精讲": "vibrant-workshop",
    "绛紫梳理": "oriental-ink",
}


def get_template(value):
    if isinstance(value, str):
        value = TEMPLATE_ALIASES.get(value, value)
    return next((item for item in TEMPLATES if value in (item["id"], item["name"])), TEMPLATES[0])


def page_layout(page: Slide) -> str:
    # 旧草稿只有教学环节，恢复时为它选择对应页型。
    if page.layout:
        return page.layout
    return ROLE_LAYOUTS.get(page.role, "concept")


def slide_lines(values: list[str], *, numbered=False, start=1) -> str:
    values = [value.strip() for value in values if value.strip()]
    return "\n".join(f"{index}.  {value}" if numbered else f"•  {value}" for index, value in enumerate(values, start))


def read_markdown(content: str) -> list[Slide]:
    blocks = re.split(r"(?m)(?=^#{1,6}[ \t]+)", content.strip())
    pages = []
    for block in blocks:
        lines = [line.strip("#-* \t") for line in block.splitlines() if line.strip("#-* \t")]
        if lines:
            pages.append(Slide(title=lines[0][:120], points=lines[1:11]))
    return pages[:30]


def deck_markdown(pages: list[Slide]) -> str:
    sections = []
    for page in pages:
        lines = [f"## {page.title}"]
        if page.focus:
            lines.append(page.focus)
        if page.cards:
            lines.extend(f"- {card.heading}：{card.body}" if card.heading else f"- {card.body}" for card in page.cards)
        lines.extend(f"- {line}" for line in page.points + page.tasks)
        if page.table and page_layout(page) == "experiment":
            lines.extend(" | ".join(row) for row in [page.table.headers, *page.table.rows])
        if page.interaction:
            lines.append(f"课堂互动 · {page.interaction}")
        if page.source:
            lines.append(f"参考 · {page.source}")
        sections.append("\n".join(lines))
    return "\n\n".join(sections)


SAMPLE_TITLE = "圆的周长与面积"
SAMPLE_GRADE = "六年级"
SAMPLE_OUTLINE = """## 概念
圆的直径 d 是半径 r 的 2 倍，周长 C = πd，面积 S = πr²。
## 探究活动
用细线绕杯盖一周，拉直后测量长度，再量杯盖的直径。杯盖周长约 31.4 cm，直径 10 cm。小组用 6 分钟测量、记录并比较 C ÷ d。
## 例题和练习
直径 10 cm 的杯盖，取 π ≈ 3.14，求周长。再求半径 5 cm 的圆的周长和面积，分别标注单位。"""


def sample_slides() -> list[Slide]:
    return [
        Slide(title="半径、直径与周长", role="讲解", layout="concept", focus="C = πd",
              diagram="circle", visualKind="diagram_circle",
              points=["直径 d 穿过圆心", "半径 r 是直径的一半"],
              interaction="找找教室里哪些圆形物品可以量出直径？", source="教案 · 概念"),
        Slide(title="测量圆周", role="活动", layout="experiment", focus="分组测量 · 6 分钟",
              points=["沿杯盖外沿绕一圈细线", "拉直细线，用直尺量长度", "量直径，算 C ÷ d"],
              tasks=["换一个圆形物体测量，比较两次比值"], source="教案 · 探究活动",
              table=SlideTable(headers=["物体", "周长 / cm", "直径 / cm", "C ÷ d"],
                               rows=[["杯盖", "31.4", "10", "3.14"], ["其他圆形物", "", "", ""]])),
        Slide(title="杯盖有多长一圈", role="例题", layout="example", focus="杯盖直径 10 cm，求周长。取 π ≈ 3.14。",
              points=["已知直径 d = 10 cm", "代入 C = πd", "C ≈ 3.14 × 10 = 31.4 cm"], source="教案 · 例题和练习"),
        Slide(title="周长和面积怎么算", role="讲解", layout="compare", labels=["周长 C", "面积 S"],
              points=["沿圆的边缘量一圈", "C = πd", "用 cm 等长度单位"],
              tasks=["量圆内部覆盖的范围", "S = πr²", "用 cm² 等面积单位"], source="教案 · 概念"),
        Slide(title="独立算一算", role="练习", layout="practice", focus="圆的半径为 5 cm，求周长和面积。",
              tasks=["先写出两个公式", "取 π ≈ 3.14，写清单位"],
              notes="参考答案：周长约 31.4 cm，面积约 78.5 cm²。", source="教案 · 例题和练习"),
        Slide(title="回顾两种测量", role="小结", layout="summary", focus="先看量的是边缘还是内部。",
              points=["知道半径，可以先求出直径", "计算后用单位检查答案"]),
    ]
