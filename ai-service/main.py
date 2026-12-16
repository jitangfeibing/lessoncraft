import asyncio
import io
import json
import re
from contextlib import aclosing, nullcontext
from datetime import date, datetime
from pathlib import Path
from typing import Literal
from zipfile import ZipFile

from docx import Document
from docx.table import Table
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from openpyxl import Workbook, load_workbook
from pydantic import BaseModel, Field, field_validator
from pypdf import PdfReader
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

import teaching_chat
from docx_render import render_docx
from essay_review import assess_essay, essay_document, make_rubric
from illustration_api import router as illustration_router
from lesson_design import generate_lesson
from micro_video import router as micro_router
from quiz_blueprint import parse_paper
from quiz_design import (BankQuestion, LongText, QuestionType, enrich_question_explanation, fill_gap_questions,
                         generate_quiz, generate_variant, quiz_document)
from quiz_media import router as quiz_media_router
from quiz_render import render_quiz_paper_docx
from slide_api import router as slide_router
from slide_design import draft_slides
from slide_layout import export_slides
from slide_models import Slide, read_markdown
from slide_render import SlideSpaceError
from teaching_knowledge import KnowledgeContext, KnowledgeDocument, KnowledgeTurn
from model_api import MODE, MODEL, VISION_SUPPORTED
from school_dsh import SchoolTools, bind_knowledge, router as school_agent_router
from text_recognition import can_recognize, recognize_image, render_pdf_page

app = FastAPI(title="课工坊 AI 服务")
app.include_router(school_agent_router)
app.include_router(slide_router)
app.include_router(micro_router)
app.include_router(illustration_router)
app.include_router(quiz_media_router)
app.post("/quiz/parse-paper")(parse_paper)
COMMENT_GUIDE = "根据本学期可用的成绩、奖惩、课堂表现和教师观察起草评语。评价要具体且便于修改，以本轮材料为依据。"
STUDY_REPORT_GUIDE = (
    "根据已给出的成绩记录写 2 到 3 条可执行的学习建议，可建议复盘试卷以核实薄弱点。"
    "只写建议列表，不复述报告、不推断排名或成绩趋势、不编造错题和学习习惯。"
)
class Task(BaseModel):
    kind: str
    data: dict = Field(default_factory=dict)
    history: list[dict] = Field(default_factory=list)
    knowledgeDocuments: list[KnowledgeDocument] | None = None


class Export(BaseModel):
    title: str
    content: str = ""
    headers: list[str] = Field(default_factory=list)
    rows: list[list] = Field(default_factory=list)
    template: str = ""
    grade: str = ""
    slides: list[Slide] | None = Field(default=None, max_length=30)
    legacyCover: bool | None = None


class DialogueStream(Task):
    kind: Literal["chat", "study-report"]
    school: SchoolTools | None = None
    knowledgeContext: KnowledgeContext = Field(default_factory=KnowledgeContext)


@app.get("/health")
def health():
    return {"status": "ok", "mode": MODE, "model": MODEL if MODE == "model" else "离线演示",
            "schoolAgent": "dsh" if MODE == "model" else MODE,
            "chatCapabilities": teaching_chat.capabilities(),
            "models": [{"id": "primary", "name": MODEL, "vision": VISION_SUPPORTED}] if MODE == "model" else []}


async def generate_comment(data: dict) -> str:
    if MODE == "model":
        reply = teaching_chat.model_reply({**data, "thinking": False, "webSearch": False}, [], guide=COMMENT_GUIDE)
        async with aclosing(reply):
            return "".join([delta async for delta in reply if delta is not None]).strip()
    records = data.get("records", {})
    grades = records.get("grades", [])
    evidence = f"在{grades[0]['subject']}学习中，已有可供回顾的阶段成绩。" if grades else "目前可用成绩记录较少。"
    positives = "、".join(row["detail"] for row in records.get("awards", []) if row.get("type") == "奖励" and row.get("detail"))
    if positives:
        evidence += f"本学期获得了「{positives}」。"
    behavior = "、".join(row["detail"] for row in records.get("behavior", []) if row.get("detail"))
    if behavior:
        evidence += f"本学期的课堂观察包括「{behavior}」。"
    if data.get("notes"):
        evidence += f"教师补充观察为「{data['notes']}」。"
    return evidence + "下一阶段可以为每门学科定一个具体的小目标，每周回顾一次完成情况。"


@app.post("/generate")
async def generate(task: Task, request: Request):
    if task.kind not in {"lesson", "slides", "rubric", "essay", "quiz", "comment"}:
        raise HTTPException(422, "未知任务")
    try:
        if task.kind == "lesson":
            content = await generate_lesson(task.data, task.history, task.knowledgeDocuments, request.scope["server"][1])
        elif task.kind == "slides":
            return await draft_slides(task.data, task.history)
        elif task.kind == "rubric":
            return await make_rubric(task.data)
        elif task.kind == "essay":
            return await assess_essay(task.data)
        elif task.kind == "quiz":
            return await generate_quiz(task.data, task.knowledgeDocuments)
        else:
            content = await generate_comment(task.data)
        if not isinstance(content, str) or not content.strip():
            raise ValueError("empty result")
        return {"content": content, "mode": MODE}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, "生成失败，请检查输入或模型连接") from exc


@app.post("/essay/draft")
def validate_essay_draft(data: dict):
    return essay_document(data)


@app.post("/quiz/draft")
def validate_quiz_draft(data: dict):
    return quiz_document(data)


class MathRequest(BaseModel):
    question: dict
    instruction: str = Field(default="", max_length=1000)
    mode: str = "variant"

    @field_validator("question")
    @classmethod
    def validate_original(cls, value):
        BankQuestion.model_validate(value)
        return value


class VariantSource(BankQuestion):
    # 原卷可能没有答案，生成的新题仍须通过 Question 的完整校验。
    answers: list[LongText] = Field(default_factory=list, max_length=100)


class VariantRequest(MathRequest):
    @field_validator("question")
    @classmethod
    def validate_original(cls, value):
        VariantSource.model_validate(value)
        return value


class GapRequest(BaseModel):
    subject: str = "初中数学"
    grade: str = ""
    knowledgePoints: list[str] = Field(default_factory=list)
    type: QuestionType
    count: int = Field(ge=1, le=20)
    difficulty: str = "基础"
    score: int = Field(gt=0)
    sampleQuestions: list[BankQuestion] = Field(default_factory=list, max_length=3)
    notes: str = Field(default="", max_length=2000)


class PaperRequest(BaseModel):
    paper: dict
    studentVersion: bool = True
    includeStemInTeacher: bool = True


@app.post("/quiz/variant")
async def math_variant(req: VariantRequest):
    question = await generate_variant(req.question, req.instruction, req.mode)
    return {"question": question, "mode": MODE, "applied": MODE == "model"}


@app.post("/quiz/enrich")
async def math_enrich(req: MathRequest):
    question = await enrich_question_explanation(req.question)
    return {"question": question, "mode": MODE, "applied": MODE == "model"}


@app.post("/quiz/fill-gaps")
async def math_fill(req: GapRequest):
    items = await fill_gap_questions(req.subject, req.grade, req.knowledgePoints, req.type,
                                     req.count, req.difficulty, req.score, req.sampleQuestions, req.notes)
    return {"questions": items, "mode": MODE}


@app.post("/quiz/render-docx")
def math_render(req: PaperRequest):
    try:
        content = render_quiz_paper_docx(req.paper, req.studentVersion, req.includeStemInTeacher)
    except (KeyError, ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(422, "请检查试卷分组、分值和题目内容") from exc
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@app.post("/agent", response_model=None)
def agent(task: DialogueStream, request: Request):
    events = asyncio.Queue()
    knowledge = None
    if task.kind == "chat":
        teaching_chat.validate_request(task.data)
        if task.knowledgeDocuments is not None:
            if MODE == "model" and task.school is None:
                raise HTTPException(422, "资料问答需要登录会话")
            knowledge = KnowledgeTurn(task.knowledgeDocuments, task.knowledgeContext)
        deltas = teaching_chat.answer_deltas(task.data, task.history, knowledge,
                                             school=task.school, service_port=request.scope["server"][1], events=events)
    else:
        deltas = study_report_deltas(task.data)

    def event(**data):
        return "data: " + json.dumps(data, ensure_ascii=False) + "\n\n"

    async def chunks():
        try:
            if MODE == "demo" and task.school is not None:
                yield event(offline=True)
            loop = asyncio.get_running_loop()

            def on_stage(stage):
                # MCP 回调在工作线程执行，与模型正文共用本轮队列。
                loop.call_soon_threadsafe(events.put_nowait, stage)

            registration = bind_knowledge(task.school.ticket, knowledge, on_stage=on_stage) if task.school else nullcontext()
            answer = []
            with registration:
                async with aclosing(deltas):
                    async for delta in deltas:
                        if isinstance(delta, dict):
                            yield event(**delta)
                            continue
                        if knowledge is not None and delta is not None:
                            answer.append(delta)
                        yield ": waiting\n\n" if delta is None else event(delta=delta)
            references = []
            if knowledge is not None:
                citations, references = knowledge.citations("".join(answer))
                if citations:
                    yield event(delta=citations)
            yield event(done=True, mode=MODE, knowledgeReferences=references)
        except Exception:
            yield event(error="模型响应中断，请检查模型服务后重试")

    body = chunks()

    async def close_stream():
        await body.aclose()

    return StreamingResponse(body, media_type="text/event-stream", background=BackgroundTask(close_stream))


async def study_report_deltas(data: dict):
    yield data["summary"]
    evidence = data["evidence"]
    if not evidence:
        return
    yield "\n\n### 学习建议\n\n"
    if MODE == "demo":
        yield "- 和教师一起复盘最近一次试卷，按知识点记录失分原因。\n- 从一个失分较多的知识点开始练习，下一次同类测验后再比较结果。"
        return
    reply = teaching_chat.model_reply({"grades": evidence, "thinking": False, "webSearch": False}, [],
                                      guide=STUDY_REPORT_GUIDE)
    async with aclosing(reply):
        async for delta in reply:
            yield delta


@app.post("/extract")
async def extract(file: UploadFile = File(...)):
    data = await file.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "附件上限 10 MB")
    suffix = Path(file.filename or "").suffix.lower()
    try:
        if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
            content, limit_note = await recognize_image(data, suffix), ""
        elif suffix == ".pdf":
            content, limit_note = await extract_pdf(data)
        else:
            content, limit_note = await run_in_threadpool(extract_text, data, suffix)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "附件解析失败，请检查格式或 OCR 配置") from exc
    content = content.strip()
    if not content:
        raise HTTPException(422, "附件未提取到文字")
    if len(content) > 18000:
        limit_note += "附件文字超过 18000 字，内容已截断。"
    if limit_note:
        notice = f"【读取范围：{limit_note}】\n"
        content = notice + content[:18000 - len(notice)]
    return {"content": content}


def pdf_pages(data: bytes) -> tuple[list[tuple[str, bool]], bool]:
    pages = PdfReader(io.BytesIO(data)).pages
    selected = []
    for page in pages[:30]:
        text = (page.extract_text() or "").strip()
        selected.append((text, not text and bool(len(page.images))))
    return selected, len(pages) > 30


async def extract_pdf(data: bytes) -> tuple[str, str]:
    pages, truncated = await run_in_threadpool(pdf_pages, data)
    sections, skipped = [], []
    scanned = 0
    recognize = can_recognize()
    for index, (text, is_scan) in enumerate(pages, 1):
        if is_scan:
            if recognize and scanned < 3:
                image = await run_in_threadpool(render_pdf_page, data, index - 1)
                text = await recognize_image(image, ".png")
                scanned += 1
            if not text:
                skipped.append(str(index))
        if text:
            sections.append(f"【第 {index} 页】\n{text}")
    if not sections:
        hint = "扫描件需要配置支持视觉的模型或 Tesseract" if skipped and not recognize else "PDF 未提取到可用文字"
        raise HTTPException(422, hint)
    notes = "仅提取 PDF 前 30 页。" if truncated else ""
    if skipped:
        notes += "未识别的扫描页：" + "、".join(skipped) + "。单次最多识别 3 张扫描页。"
    return "\n\n".join(sections), notes


def extract_text(data: bytes, suffix: str) -> tuple[str, str]:
    if suffix == ".docx":
        parts = []
        for block in Document(io.BytesIO(data)).iter_inner_content():
            if isinstance(block, Table):
                parts.extend(" | ".join(cell.text for cell in row.cells) for row in block.rows)
            else:
                style_id = block.style.style_id if block.style else ""
                heading = re.fullmatch(r"Heading([1-6])", style_id)
                parts.append(f"{'#' * int(heading[1])} {block.text}" if heading and block.text.strip() else block.text)
        content = "\n".join(parts)
    elif suffix in {".txt", ".csv", ".md"}:
        content = data.decode("utf-8-sig")
    elif suffix == ".doc":
        raise HTTPException(415, "请将旧版 Word 文件另存为 .docx 再上传")
    else:
        raise HTTPException(415, "支持 TXT、MD、CSV、DOCX、PDF 及已配置 OCR 的图片")
    return content, ""


@app.post("/read-xlsx")
def read_xlsx(file: UploadFile = File(...)):
    if Path(file.filename or "").suffix.lower() != ".xlsx":
        raise HTTPException(415, "请选择 .xlsx 文件")
    data = file.file.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "Excel 文件上限 10 MB")
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            if sum(item.file_size for item in archive.infolist()) > 40 * 1024 * 1024:
                raise HTTPException(413, "Excel 文件解压后过大")
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=False)
        try:
            sheet = book.worksheets[0]
            if (sheet.max_column or 0) > 20 or (sheet.max_row or 0) > 2000:
                raise HTTPException(422, "请使用平台模板，每批最多 500 条有效记录")
            rows = sheet.iter_rows(min_row=1, max_row=2001, max_col=20)
            headers = [str(cell.value or "").strip() for cell in next(rows)]
            while headers and not headers[-1]:
                headers.pop()
            if not headers:
                raise HTTPException(422, "Excel 第一行需要填写模板表头")
            result = []
            for line, cells in enumerate(rows, 2):
                if all(cell.value is None for cell in cells):
                    continue
                if line > 2000 or len(result) == 500:
                    raise HTTPException(422, "每批最多导入 500 条记录")
                if any(cell.data_type == "f" for cell in cells) or any(cell.value is not None for cell in cells[len(headers):]):
                    raise HTTPException(422, f"第 {line} 行含公式或超出模板列，请改用固定值")
                result.append({"line": line, "cells": [excel_text(cell.value) for cell in cells[:len(headers)]]})
            return {"headers": headers, "rows": result}
        finally:
            book.close()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "Excel 读取失败，请使用平台提供的 .xlsx 模板") from exc


def excel_text(value):
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return "" if value is None else str(value).strip()


@app.post("/export/{format}")
def export_file(format: str, req: Export):
    buffer = io.BytesIO()
    if format == "docx":
        render_docx(buffer, req.title, req.content)
        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    elif format == "pptx":
        slides = req.slides if req.slides is not None else read_markdown(req.content)
        try:
            export_slides(buffer, req.title, req.template, slides, req.grade, legacy_cover=req.legacyCover)
        except SlideSpaceError as exc:
            raise HTTPException(422, str(exc)) from exc
        mime = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    elif format == "xlsx":
        book = Workbook()
        sheet = book.active
        sheet.title = "教务数据"
        for values in [req.headers] + req.rows:
            sheet.append(values)
            for cell in sheet[sheet.max_row]:
                if cell.data_type == "f":
                    cell.data_type = "s"
        sheet.freeze_panes = "A2"
        book.save(buffer)
        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        raise HTTPException(404, "未知导出格式")
    return Response(buffer.getvalue(), media_type=mime)
