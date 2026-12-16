import io
import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock
from uuid import UUID, uuid4
from zipfile import ZipFile

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from imageio_ffmpeg import get_ffmpeg_exe
from lxml import etree
from pptx import Presentation
from pydantic import BaseModel, Field

from model_api import MODE
from slide_layout import export_slides
from slide_models import Slide, read_markdown
from slide_render import SlideSpaceError
from structured_ai import generate_json


router = APIRouter(prefix="/micro")
MEDIA = Path(os.getenv("LESSONCRAFT_MEDIA_DIR", Path(__file__).resolve().parents[1] / ".runtime" / "media")).resolve()
OFFICE = Path(__file__).with_name("micro_office.ps1").resolve()
OFFICE_LOCK = Lock()
JOB_LOCK = Lock()
LOG = logging.getLogger(__name__)
VIDEO_POOL = ThreadPoolExecutor(max_workers=1)
ACTIVE_JOBS: set[Path] = set()
SIZE_LIMIT = 10 * 1024 * 1024


class Cue(BaseModel):
    page: int = Field(ge=1, le=30)
    narration: str = Field(default="", max_length=900)
    caption: str = Field(default="", max_length=480)
    seconds: int = Field(ge=2, le=180)


class CueList(BaseModel):
    cues: list[Cue] = Field(min_length=1, max_length=30)


class SlideSource(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    grade: str = ""
    template: str = ""
    content: str = Field(default="", max_length=60000)
    slides: list[Slide] | None = Field(default=None, max_length=30)
    legacyCover: bool | None = None


def owner_folder(owner: str) -> Path:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,96}", owner):
        raise HTTPException(404, "素材不存在")
    return MEDIA / owner / "micro"


def read_json(file: Path) -> dict:
    if not file.is_file():
        raise HTTPException(404, "素材或作品不存在")
    return json.loads(file.read_text(encoding="utf-8"))


def save_json(file: Path, data: dict):
    temp = file.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    temp.replace(file)


def save_status(file: Path, state: dict):
    # Windows 正在读取状态文件时无法用另一个文件替换它。
    with JOB_LOCK:
        save_json(file, state)


def run_office(action: str, folder: Path, timeout: int):
    if sys.platform != "win32":
        raise HTTPException(503, "本地微课需要 Windows、PowerPoint 和中文桌面语音")
    try:
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-File", str(OFFICE), "-Action", action, "-Folder", str(folder)],
            capture_output=True, timeout=timeout, check=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        message = "无法渲染 PPT，请确认本机已安装 PowerPoint 且能打开该课件" if action == "frames" else "旁白合成失败，请检查 Windows 中文桌面语音"
        raise HTTPException(422, message) from exc


def check_package(raw: bytes):
    with ZipFile(io.BytesIO(raw)) as archive:
        parts = archive.infolist()
        if sum(item.file_size for item in parts) > 100 * 1024 * 1024:
            raise HTTPException(413, "课件解压后超过 100 MB")
        if "ppt/presentation.xml" not in archive.namelist():
            raise HTTPException(422, "文件不是有效的 PPTX 课件")
        for part in parts:
            path = part.filename.lower()
            if "vbaproject" in path or path.startswith("ppt/embeddings/"):
                raise HTTPException(422, "请移除宏或嵌入对象后再导入")
            if path.endswith(".rels"):
                parser = etree.XMLParser(resolve_entities=False, no_network=True)
                for rel in etree.fromstring(archive.read(part), parser):
                    if rel.get("TargetMode") == "External" and not (rel.get("Type") or "").endswith("/hyperlink"):
                        raise HTTPException(422, "请将外部链接的图片或媒体嵌入课件后再导入")


def page_info(presentation: Presentation) -> list[dict]:
    pages = []
    for number, slide in enumerate(presentation.slides, 1):
        title_shape = slide.shapes.title
        page_text = [shape.text.strip() for shape in slide.shapes if shape.has_text_frame and shape.text.strip()]
        title = (title_shape.text.strip() if title_shape else "") or (page_text[0].splitlines()[0] if page_text else f"第 {number} 页")
        notes_frame = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
        notes = notes_frame.text.strip() if notes_frame else ""
        if notes.startswith("SlideForge\n") and "\nMIT License" in notes:
            notes = ""
        narration = (notes or "。".join(page_text))[:900]
        pages.append({
            "page": number, "title": title[:160], "text": "\n".join(page_text)[:2000],
            "narration": narration, "caption": narration[:480],
            "seconds": max(5, min(180, math.ceil(len(narration) / 3.3) + 2)),
        })
    if not 1 <= len(pages) <= 30:
        raise HTTPException(422, "每个微课可使用 1 至 30 页课件")
    return pages


def prepare_deck(owner: str, raw: bytes, title: str) -> dict:
    try:
        check_package(raw)
        pages = page_info(Presentation(io.BytesIO(raw)))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "课件读取失败，请用 PowerPoint 另存为 PPTX 后重试") from exc
    root = owner_folder(owner)
    root.mkdir(parents=True, exist_ok=True)
    deck = uuid4()
    with tempfile.TemporaryDirectory(prefix="import-", dir=root) as temp:
        folder = Path(temp)
        (folder / "source.pptx").write_bytes(raw)
        with OFFICE_LOCK:
            run_office("frames", folder, 40)
        if any(not (folder / f"page-{item['page']}.png").is_file() for item in pages):
            raise HTTPException(422, "部分课件页面未能渲染")
        manifest = {"deckId": str(deck), "title": title or pages[0]["title"], "pages": pages}
        save_json(folder / "deck.json", manifest)
        target = root / str(deck)
        target.mkdir()
        for item in folder.glob("page-*.png"):
            item.replace(target / item.name)
        (folder / "deck.json").replace(target / "deck.json")
    return manifest


@router.post("/{owner}/decks")
def import_ppt(owner: str, file: UploadFile = File(...)):
    name = Path(file.filename or "")
    if name.suffix.lower() != ".pptx":
        raise HTTPException(415, "请选择 PPTX 课件")
    raw = file.file.read(SIZE_LIMIT + 1)
    if len(raw) > SIZE_LIMIT:
        raise HTTPException(413, "课件文件上限 10 MB")
    return prepare_deck(owner, raw, "")


@router.post("/{owner}/decks/from-slides")
def import_slides(owner: str, source: SlideSource):
    pages = source.slides if source.slides is not None else read_markdown(source.content)
    if not pages:
        raise HTTPException(422, "请先生成课件")
    output = io.BytesIO()
    try:
        export_slides(output, source.title, source.template, pages, source.grade, legacy_cover=source.legacyCover)
    except SlideSpaceError as exc:
        raise HTTPException(422, str(exc)) from exc
    return prepare_deck(owner, output.getvalue(), source.title)


@router.get("/{owner}/decks/{deck_id}/frames/{page}")
def frame(owner: str, deck_id: UUID, page: int):
    folder = owner_folder(owner) / str(deck_id)
    file = folder / f"page-{page}.png"
    if not file.is_file():
        raise HTTPException(404, "该课件页面不存在")
    return FileResponse(file, media_type="image/png")


@router.post("/{owner}/decks/{deck_id}/narration")
async def suggest_narration(owner: str, deck_id: UUID):
    deck = read_json(owner_folder(owner) / str(deck_id) / "deck.json")
    if MODE == "demo":
        return {"cues": CueList(cues=deck["pages"]).cues}
    try:
        draft = await generate_json({"title": deck["title"], "pages": deck["pages"]}, (
            "根据课件现有文字和备注为每页生成教学旁白。保留页码顺序，口语简洁。"
            "caption 为该页重要的简短字幕，seconds 按每秒约 3 个中文字估计并留停顿。"
        ), CueList)
        validate_cues(draft, deck)
    except Exception as exc:
        raise HTTPException(502, "暂时无法生成逐页旁白，请检查模型服务或直接编辑") from exc
    return draft


def validate_cues(draft: CueList, deck: dict):
    available = {item["page"] for item in deck["pages"]}
    pages = {cue.page for cue in draft.cues}
    if len(pages) != len(draft.cues) or not pages <= available:
        raise HTTPException(422, "请选择该课件存在的页面，每页只使用一次")
    if sum(cue.seconds for cue in draft.cues) > 1800:
        raise HTTPException(422, "微课总时长最多 30 分钟")


def ffmpeg(folder: Path, args: list[str], timeout: int):
    subprocess.run(
        [get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *args],
        cwd=folder, capture_output=True, check=True, timeout=timeout,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )


def subtitle_file(folder: Path, cue: Cue):
    text = re.sub(r"[{}<>]", "", cue.caption.strip())
    if not text:
        return ""
    lines = textwrap.wrap(" ".join(text.split()), width=28, break_long_words=True)
    groups = [lines[i:i+2] for i in range(0, len(lines), 2)]

    def timestamp(sec: float) -> str:
        ms = round(sec * 1000)
        return f"00:{ms // 60000:02}:{ms // 1000 % 60:02},{ms % 1000:03}"

    blocks = []
    for i, group in enumerate(groups):
        start = timestamp(i * cue.seconds / len(groups))
        end = timestamp((i + 1) * cue.seconds / len(groups))
        blocks.append(f"{i+1}\n{start} --> {end}\n" + "\n".join(group))
    (folder / "caption.srt").write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
    return ",subtitles=caption.srt:force_style='FontName=Microsoft YaHei,FontSize=19,MarginV=20'"


def render_job(folder: Path, deck: Path, request: CueList, state: dict):
    status = folder / "status.json"
    try:
        save_status(status, {**state, "status": "running"})
        with tempfile.TemporaryDirectory(prefix="render-", dir=folder) as directory:
            paths = Path(directory)
            spoken = [cue.model_dump() for cue in request.cues if cue.narration.strip()]
            if spoken:
                save_json(paths / "cues.json", spoken)
                run_office("voice", paths, 180)
            segments = []
            for index, cue in enumerate(request.cues, 1):
                voice = paths / f"voice-{cue.page}.wav"
                audio = ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono"]
                if voice.is_file():
                    with wave.open(str(voice), "rb") as wav:
                        duration = wav.getnframes() / wav.getframerate()
                    if duration > cue.seconds + 0.1:
                        raise HTTPException(422, f"第 {cue.page} 页旁白约 {math.ceil(duration)} 秒，请延长时长或缩短文案")
                    audio = ["-i", str(voice)]
                video_filter = ("scale=1280:720:force_original_aspect_ratio=decrease,"
                                "pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1") + subtitle_file(paths, cue)
                segment = f"segment-{index}.mp4"
                ffmpeg(paths, [
                    "-loop", "1", "-framerate", "24", "-i", str(deck / f"page-{cue.page}.png"), *audio,
                    "-t", str(cue.seconds), "-vf", video_filter, "-af", "apad",
                    "-c:v", "libx264", "-tune", "stillimage", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-ar", "44100", "-ac", "1", segment,
                ], 180)
                segments.append(f"file '{segment}'")
                save_status(status, {**state, "status": "running", "rendered": index})
            (paths / "segments.txt").write_text("\n".join(segments) + "\n", encoding="ascii")
            ffmpeg(paths, ["-f", "concat", "-safe", "1", "-i", "segments.txt", "-c", "copy",
                           "-movflags", "+faststart", "lesson.mp4"], 120)
            (paths / "lesson.mp4").replace(folder / "lesson.mp4")
        save_status(status, {**state, "status": "done", "rendered": len(request.cues)})
    except HTTPException as exc:
        save_status(status, {**state, "status": "failed", "message": exc.detail})
    except Exception as exc:
        LOG.error("微课合成失败，任务 %s，异常 %s", state["jobId"], type(exc).__name__)
        save_status(status, {**state, "status": "failed", "message": "视频合成失败，请检查本机视频依赖和磁盘空间后重试"})
    finally:
        with JOB_LOCK:
            ACTIVE_JOBS.discard(folder)


@router.post("/{owner}/decks/{deck_id}/jobs", status_code=202)
def create_job(owner: str, deck_id: UUID, request: CueList):
    root = owner_folder(owner)
    source = root / str(deck_id)
    deck = read_json(source / "deck.json")
    validate_cues(request, deck)
    job = uuid4()
    folder = root / "jobs" / str(job)
    folder.mkdir(parents=True)
    state = {"jobId": str(job), "status": "queued", "pages": len(request.cues),
             "duration": sum(cue.seconds for cue in request.cues)}
    with JOB_LOCK:
        save_json(folder / "status.json", state)
        ACTIVE_JOBS.add(folder)
    VIDEO_POOL.submit(render_job, folder, source, request, state)
    return state


@router.get("/{owner}/jobs/{job_id}")
def job_status(owner: str, job_id: UUID):
    folder = owner_folder(owner) / "jobs" / str(job_id)
    with JOB_LOCK:
        state = read_json(folder / "status.json")
        if state["status"] in {"queued", "running"} and folder not in ACTIVE_JOBS:
            state = {**state, "status": "failed", "message": "服务重启终止了本次合成，请从草稿重试"}
        return state


@router.get("/{owner}/jobs/{job_id}/file")
def video(owner: str, job_id: UUID):
    file = owner_folder(owner) / "jobs" / str(job_id) / "lesson.mp4"
    if not file.is_file():
        raise HTTPException(404, "视频尚未生成")
    return FileResponse(file, media_type="video/mp4")
