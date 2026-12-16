"""题面与答案分开渲染。配图只读取对应字段列出的本地素材。"""
import io
import re
from collections import Counter
from itertools import groupby

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from fastapi import HTTPException
from PIL import Image

import quiz_media
from docx_render import add_inline, append_markdown

TITLES = {"single": "选择题", "multiple": "多选题", "blank": "填空题", "judge": "判断题", "open": "解答题",
          "composite": "复合材料题", "essay": "写作题"}
ORIGIN = re.compile(r"^\s*[（(【\[](?=[^）)】\]\n]{0,70}(?:19|20)\d{2})"
                    r"(?=[^）)】\]\n]*[·•\u4e00-\u9fff])[^）)】\]\n]{1,80}[）)】\]]\s*")
IMAGE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")
NUMBERS = "一二三四五六七八九十"


def _picture(paragraph, name):
    if not quiz_media.ASSET.fullmatch(name):
        raise HTTPException(422, "配图名称无效")
    path = (quiz_media.IMAGES / name).resolve()
    if path.parent != quiz_media.IMAGES or not path.is_file():
        raise HTTPException(422, "试卷配图不存在，请重新上传")
    try:
        with Image.open(path) as image:
            width, height = image.size
            # 按 96 dpi 估算自然大小，宽图和长图共用缩放因子。
            available = Cm(15.5)
            cell = paragraph._p.getparent()
            if cell.tag == qn("w:tc") and cell.width:
                available = min(available, max(Cm(0.2), cell.width - Cm(0.5)))
            scale = min(available / width, Cm(16) / height, 9525)
            source = str(path)
            if image.format == "WEBP":
                source = io.BytesIO()
                image.save(source, "PNG")
            paragraph.add_run().add_picture(source, width=int(width * scale), height=int(height * scale))
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, "试卷配图无法读取") from exc


def _content(doc, blocks, assets):
    used = set()

    def inline(paragraph, text, *, bold=False):
        start = 0
        for match in IMAGE.finditer(text):
            add_inline(paragraph, text[start:match.start()], bold=bold)
            name = match[1].split("/")[-1]
            if name in assets:
                _picture(paragraph, name)
                used.add(name)
            start = match.end()
        add_inline(paragraph, text[start:], bold=bold)

    for text in blocks:
        append_markdown(doc, text, inline)
    for name in assets:
        if name not in used:
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            _picture(p, name)


def _groups(paper):
    questions = paper.get("questions", [])
    sections = paper.get("sections") or []
    if not sections:
        for kind, items in groupby(questions, lambda q: q["type"]):
            yield TITLES[kind], list(items)
        return
    offset = 0
    for section in sections:
        if questions:
            count = section.get("actualCount", section.get("count", len(section.get("questions", []))))
            items = questions[offset:offset + count]
            offset += count
        else:
            items = section.get("questions", [])
        if items:
            yield section.get("title") or TITLES[items[0]["type"]], items
    if questions and offset != len(questions):
        raise ValueError("分组题量不符")


def _heading(doc, text, size, center=False):
    p = doc.add_paragraph()
    p.paragraph_format.keep_with_next = True
    p.paragraph_format.space_before = Pt(8)
    if center:
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(text)
    run.bold = True
    run.font.size = Pt(size)


def _solution(q):
    answers = "、".join(q.get("answers", [])) or "待补充"
    explanation = q.get("explanation") or "待补充"
    if q["type"] == "essay":
        return ["**【审题与解析】**\n" + explanation, "**【参考范文】**\n" + answers]
    return ["**【答案】**\n" + answers, "**【解析】**\n" + explanation]


def _composite(doc, q, prefix, student, show_stem):
    parts = q.get("subQuestions")
    if not parts or any(not isinstance(p, dict) or not p.get("stem") for p in parts):
        raise ValueError("复合材料题缺少小题")
    _heading(doc, prefix, 11)
    blocks, assets = [], []
    if student or show_stem:
        material = ORIGIN.sub("", q["stem"])
        blocks.append(re.sub(r"(?m)^(【(?:甲|乙|丙|材料[一二三四五六七八九十\d]+)】)", r"**\1**", material))
        assets.extend(q.get("images", []))
        # 没有行内标记的题图放在材料之后，选项中的图片仍在原位。
        stems = "\n".join([material, *(s for p in parts for s in [p["stem"], *p.get("options", [])])])
        marked = {name.split("/")[-1] for name in IMAGE.findall(stems)}
        blocks.extend(f"![题图]({name})" for name in assets if name not in marked)
    if not student:
        assets.extend(q.get("explanationImages", []))
    for i, part in enumerate(parts, 1):
        label = f"**（{i}）〔{part['score']} 分〕**"
        if student or show_stem:
            stem = part["stem"]
            blocks.append(label + ("\n" if stem.startswith("|") else " ") + stem)
            blocks.extend(f"{chr(65+j)}．{s}" for j, s in enumerate(part.get("options", [])))
        else:
            blocks.append(label)
        if not student:
            blocks.extend(_solution(part))
        elif part["type"] == "open":
            blocks.extend(["_" * 72] * max(2, min(6, (part["score"] + 1) // 2)))
    _content(doc, blocks, assets)


def _question(doc, q, number, student, show_stem):
    prefix = f"{number}．（{q['score']} 分）"
    if q["type"] == "composite":
        _composite(doc, q, prefix, student, show_stem)
    elif student or show_stem:
        stem = ORIGIN.sub("", q["stem"])
        blocks = [prefix + ("\n" if stem.startswith("|") else "") + stem]
        for i, option in enumerate(q.get("options", [])):
            blocks.append(f"{chr(65 + i)}．{option}")
        if q["type"] != "essay":
            for part in q.get("subQuestions", []):
                blocks.append(part if isinstance(part, str) else part["stem"])
        _content(doc, blocks, q.get("images", []))
    else:
        _heading(doc, prefix, 11)
    if student:
        if q["type"] == "essay":
            doc.add_paragraph("请按题目字数要求作答。字数约 ______ 字")
            for _ in range(12):
                doc.add_paragraph()
        if q["type"] == "open":
            for _ in range(max(3, min(12, (q["score"] + 1) // 2))):
                doc.add_paragraph()
        return
    if q["type"] != "composite":
        _content(doc, _solution(q), q.get("explanationImages", []))
    add_inline(doc.add_paragraph(), "**【知识点】**" + ("、".join(q.get("knowledgePoints", [])) or "待补充"))


def render_quiz_paper_docx(paper, student_version=True, include_stem_in_teacher=True) -> bytes:
    groups = list(_groups(paper))
    if not groups:
        raise ValueError("试卷没有题目")
    total = sum(q["score"] for _, items in groups for q in items)
    doc = Document()
    page = doc.sections[0]
    page.page_width, page.page_height = Cm(21), Cm(29.7)
    page.left_margin = page.right_margin = Cm(2.5)
    page.top_margin = page.bottom_margin = Cm(2)
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = "Times New Roman", Pt(11)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
    normal.paragraph_format.space_after = Pt(4)
    normal.paragraph_format.line_spacing = 1.25
    footer = page.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    footer._p.append(field)

    title = paper.get("title") or paper.get("paperTitle") or paper.get("subject", "数学") + "试卷"
    _heading(doc, title + ("" if student_version else "（教师答案解析版）"), 18, True)
    minutes = paper.get("suggestedMinutes", paper.get("durationMinutes", 120))
    meta = f"学科：{paper.get('subject', '初中数学')}　年级：{paper.get('grade', '')}　满分：{total} 分　建议用时：{minutes} 分钟"
    doc.add_paragraph(meta).alignment = WD_ALIGN_PARAGRAPH.CENTER
    if student_version:
        doc.add_paragraph("班级 __________　姓名 __________　学号 __________　得分 __________").alignment = WD_ALIGN_PARAGRAPH.CENTER
    number = 0
    for index, (title, items) in enumerate(groups):
        scores = Counter(q["score"] for q in items)
        each = f"每题 {items[0]['score']} 分，" if len(scores) == 1 else ""
        subtotal = sum(q["score"] for q in items)
        title = re.sub(r"^[一二三四五六七八九十\d]+[、.．]\s*", "", title)
        label = NUMBERS[index] if index < len(NUMBERS) else str(index + 1)
        _heading(doc, f"{label}、{title}（本题共计 {len(items)} 小题，{each}共计 {subtotal} 分）", 13)
        for q in items:
            number += 1
            _question(doc, q, number, student_version, include_stem_in_teacher)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()
