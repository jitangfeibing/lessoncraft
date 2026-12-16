from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from model_api import MODE
from slide_render import SlideSpaceError
from structured_ai import generate_json
from teaching_drawing import Flow, FunctionPlot, Geometry, Illustration, Kind, Palette, Ratio, illustration_svg, sample


router = APIRouter(prefix="/illustrations")
DRAWINGS = {"flow":Flow, "geometry":Geometry, "function":FunctionPlot}


class DrawingRequest(BaseModel):
    title: str = Field(min_length=1, max_length=60)
    kind: Kind
    prompt: str = Field(default="", max_length=1800)
    ratio: Ratio = "16:9"
    palette: Palette = "textbook"


class RefinedPrompt(BaseModel):
    prompt: str = Field(min_length=1, max_length=1800)


@router.post("/refine")
async def refine(request: DrawingRequest):
    if MODE == "demo":
        return {"prompt": request.prompt or f"以「{request.title}」为主题，标出课堂需要说明的对象和数值。"}
    try:
        return await generate_json(request.model_dump(), (
            "把老师的配图要求改写成可核对的中文指令。保持给定的标签、单位和数值。"
            "流程图写步骤及方向，几何图写点名和关系，函数图写公式与坐标范围。遇到不明确的数值，提示老师补充。"
        ), RefinedPrompt)
    except Exception as exc:
        raise HTTPException(502, "暂时无法润色配图要求") from exc


@router.post("/generate")
async def generate(request: DrawingRequest):
    if MODE == "demo":
        spec = sample(request.kind)
        if request.title != spec.title:
            raise HTTPException(422, "离线模式可使用对应图型的示例，也可以直接编辑示例数据")
        illustration = Illustration(title=request.title, ratio=request.ratio, palette=request.palette, drawing=spec.drawing)
    else:
        try:
            drawing = await generate_json(request.model_dump(), (
                "生成符合教师要求的结构化教学图。完整保留必须出现的文字和数值，计量单位写规范。"
                "流程序列的节点按箭头顺序排列。几何点坐标应满足题设关系，线段和圆引用已有点名。"
                "函数图是 y=a·f(x-h)+k，linear 为 x，quadratic 为 x²，abs 为 |x|，sin 为正弦，"
                "reciprocal 为 1/x。选择能展示要求中关键点的坐标轴范围。"
            ), DRAWINGS[request.kind])
            illustration = Illustration(title=request.title, ratio=request.ratio, palette=request.palette, drawing=drawing)
        except Exception as exc:
            raise HTTPException(502, "配图结构生成失败，请检查要求或模型连接后重试") from exc
    return preview(illustration)


@router.get("/sample/{kind}")
def get_sample(kind: Kind):
    return preview(sample(kind))


@router.post("/preview")
def preview(illustration: Illustration):
    try:
        return {"illustration":illustration, "svg":illustration_svg(illustration), "mode":MODE}
    except SlideSpaceError as exc:
        raise HTTPException(422, str(exc)) from exc
