import re

from fastapi import APIRouter, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ppt_client import (
    asset_path, generate_image, image_status, llm_status, relay_error, save_uploaded_image,
)
from slide_design import (
    chat_edit_deck, chat_outline, generate_deck, generate_deck_v2, plan_slides, retry_slide_page, revise_slide_v2,
)
from slide_jobs import slide_jobs
from slide_layout import cover_scene, page_scene, template_previews
from slide_models import (
    LAYOUTS, ROLE_LAYOUTS, SAMPLE_GRADE, SAMPLE_OUTLINE, SAMPLE_TITLE, TEMPLATES,
    Slide, get_template,
)
from slide_render import as_svg
from svg_pptx import extract_svg_texts, hydrate_svg_for_preview, patch_svg_texts


router = APIRouter(prefix="/slides")


class SlidePreview(BaseModel):
    template: str = ""
    title: str = ""
    grade: str = ""
    coverAsset: str = ""
    page: Slide | None = None


class SlideImageRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=600)
    size: str = "1024x1024"


class SlideTextPatch(BaseModel):
    svg: str = ""
    page: Slide | None = None
    patches: dict[str, str] = Field(default_factory=dict)


class SlidePageRetry(BaseModel):
    page: Slide
    pageIndex: int = Field(default=0, ge=0, lt=30)
    themeId: str = ""
    title: str = ""
    grade: str = ""
    slot: str = Field(default="", max_length=64)


@router.get("/templates")
def templates():
    llm_info = llm_status()
    img_info = image_status()
    items = []
    for template in TEMPLATES:
        previews = template_previews(template)
        public = {key: template[key] for key in (
            "id", "name", "category", "description", "visualMotif", "imageStyle", "cover", "colors", "styleGuide",
        )}
        items.append({**public, "preview": previews[0], "previews": previews})
    return {
        "templates": items,
        "defaultTemplate": TEMPLATES[0]["id"],
        "layouts": LAYOUTS,
        "roleLayouts": ROLE_LAYOUTS,
        "sample": {"title": SAMPLE_TITLE, "grade": SAMPLE_GRADE, "outline": SAMPLE_OUTLINE},
        "capabilities": {
            "pptRelayReady": llm_info["ready"],
            "pptLlmModel": llm_info["model"],
            "pptImageReady": img_info["ready"],
            "pptImageModel": img_info["model"],
        },
    }


@router.post("/preview")
def preview(req: SlidePreview):
    template = get_template(req.template)
    try:
        if req.page and req.page.svg.strip():
            return {"svg": hydrate_svg_for_preview(req.page.svg)}
        if req.page and req.page.layout == "cover":
            return {"svg": as_svg(cover_scene(template, req.page.title, req.grade, cover_asset=req.page.imageAsset))}
        scene = (
            page_scene(template, req.page)
            if req.page
            else cover_scene(template, req.title, req.grade, cover_asset=req.coverAsset)
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"svg": as_svg(scene)}


@router.post("/plan")
async def plan(data: dict):
    try:
        return await plan_slides(data)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, f"大纲构思失败：{exc}") from exc


@router.post("/generate-deck")
async def create_deck(data: dict):
    try:
        # 旧工作台单独展示封面和正文表单，继续接收结构化页。
        if (isinstance(data.get("outline"), list) and "outlineMarkdown" not in data and "themeId" not in data
                and not data.get("uploadedImages")):
            return await generate_deck(data)
        return await run_in_threadpool(generate_deck_v2, data)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, f"课件生成失败：{exc}") from exc


@router.post("/chat-outline")
def outline_chat(data: dict):
    return chat_outline(data)


@router.post("/chat-edit")
def deck_chat(data: dict):
    return chat_edit_deck(data)


@router.post("/generate-jobs", status_code=202)
def create_generation_job(data: dict, x_slide_owner: str = Header(default="")):
    job = slide_jobs.create(data, x_slide_owner)
    if job is None:
        raise HTTPException(503, "课件生成任务已满，请稍后再试")
    return job


@router.get("/generate-jobs/{job_id}")
def generation_job(job_id: str, x_slide_owner: str = Header(default="")):
    if not re.fullmatch(r"[a-f0-9]{12,32}", job_id):
        raise HTTPException(404, "课件生成任务不存在")
    job = slide_jobs.get(job_id, x_slide_owner)
    if job is None:
        raise HTTPException(404, "课件生成任务不存在或已过期")
    return job


@router.post("/retry-page")
def retry_page(req: SlidePageRetry):
    try:
        return retry_slide_page(req.model_dump(exclude={"page"}), req.page, req.pageIndex, req.slot)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, f"单页重试失败：{relay_error(exc)}") from exc


@router.post("/patch-text")
def patch_text(req: SlideTextPatch):
    source = req.svg or (req.page.svg if req.page else "")
    if not source.strip():
        raise HTTPException(422, "请提供要编辑的 SVG")
    try:
        svg = patch_svg_texts(source, req.patches)
        result = {"svg": svg, "texts": extract_svg_texts(svg)}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if req.page:
        result["page"] = req.page.model_copy(update={"svg": svg}).model_dump()
    return result


@router.post("/revise")
async def revise(data: dict):
    try:
        return await revise_slide_v2(data)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, f"单页优化失败：{exc}") from exc


@router.post("/image")
async def create_image(req: SlideImageRequest):
    try:
        asset = await run_in_threadpool(generate_image, req.prompt, size=req.size)
        return {"asset": asset, "prompt": req.prompt, "model": image_status()["model"]}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, f"配图生成失败：{relay_error(exc)}") from exc


@router.post("/upload-image")
async def upload_image(file: UploadFile = File(...)):
    data = file.file.read(5 * 1024 * 1024 + 1)
    try:
        asset = save_uploaded_image(data)
        return {"asset": asset, "name": file.filename or asset}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/assets/{asset}")
def get_asset(asset: str):
    try:
        path = asset_path(asset)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    return FileResponse(path)
