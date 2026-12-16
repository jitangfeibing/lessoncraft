"""把切片解析器的原卷分组整理为按卷面顺序排列的组卷槽位。"""

import re
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException, UploadFile
from lxml.etree import XMLSyntaxError

import quiz_media
from quiz_chinese_parser import parse_chinese_paper_blueprint
from quiz_docx_parser import parse_paper_blueprint

MAX_BYTES = 15 * 1024 * 1024
TITLES = {"single": "选择题", "multiple": "多选题", "blank": "填空题", "judge": "判断题", "open": "解答题",
          "composite": "复合材料题", "essay": "写作题"}


def _section(group, items):
    header = group["title"]
    count = re.search(r"(?:共计?\s*|[（(]\s*)(\d+)\s*小?题", header)
    subtotal = re.search(r"共(?:计)?\s*(\d+)\s*分", header)
    scores = [q["score"] for q in items]
    part_count = sum(len(q["subQuestions"]) if q["type"] == "composite" else 1 for q in items)
    if count and int(count[1]) not in (len(items), part_count):
        raise HTTPException(422, f"大题题数与题号不符，请核对{header}")
    if subtotal and int(subtotal[1]) != sum(scores):
        raise HTTPException(422, f"大题总分与逐题分值不符，请核对{header}")
    kind = group.get("type") or items[0]["type"]
    title = re.sub(r"^[（(]?[一二三四五六七八九十]+[、.．）)]\s*", "", header)
    title = re.split(r"[（(：:，,]", title, 1)[0].strip() or TITLES[kind]
    levels = {q["difficulty"] for q in items}
    return dict(title=title, type=kind, count=len(items), score=scores[0] if len(set(scores)) == 1 else None,
                scores=scores, totalScore=sum(scores), difficulty=levels.pop() if len(levels) == 1 else "")


def _is_chinese(archive, name):
    with archive.open("word/document.xml") as stream:
        xml = stream.read(131072).decode("utf-8", "ignore")
    sample = re.sub(r"<[^>]*>", "", xml.replace("</w:p>", "\n"))[:3000]
    # 数学应用题也可能提到语文成绩，学科名只从卷名或卷头判断。
    heading = re.split(r"\n\s*(?:[一二三四五六七八九十\d]+[、.．]|[（(]一[）)])", sample, 1)[0]
    match = re.search("语文|数学", name + "\n" + heading[:160])
    if match:
        return match[0] == "语文"
    return bool(re.search(r"古诗文|文言文阅读|现代文阅读|积累与运用|按要求作文|[、．]作文", sample))


def parse_paper(file: UploadFile, subject: str = ""):
    name = Path(file.filename or "").name
    if not name.lower().endswith(".docx"):
        raise HTTPException(415, "请上传 .docx 参考试卷")
    if file.file.seek(0, 2) > MAX_BYTES:
        raise HTTPException(413, "参考试卷不能超过 15 MB")
    file.file.seek(0)
    try:
        with ZipFile(file.file) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > 150 * 1024 * 1024:
                raise HTTPException(413, "参考试卷解压后过大")
            if not subject.strip() and _is_chinese(archive, name):
                subject = "初中语文"
        parser = parse_chinese_paper_blueprint if subject.strip() in {"初中语文", "语文"} else parse_paper_blueprint
        parsed = parser(file.file, media_dir=quiz_media.IMAGES, filename=name)
    except (BadZipFile, XMLSyntaxError, OSError, KeyError, ValueError, TypeError, IndexError, RuntimeError) as exc:
        raise HTTPException(422, "无法读取参考试卷，请上传有效的 Word 文档") from exc

    if parsed.get("rejected"):
        item = parsed["rejected"][0]
        raise HTTPException(422, f"请核对第 {item['questionNo']} 题，" + "、".join(item["reasons"]))
    sections, slots = [], []
    for group in parsed["sections"]:
        items = group["questions"]
        if not items:
            raise HTTPException(422, "未识别到大题中的题号，请核对试卷格式")
        sections.append(_section(group, items))
        for item in items:
            if item.get("reasons"):
                raise HTTPException(422, f"请核对第 {item['questionNo']} 题，" + "、".join(item["reasons"]))
            item["sectionIndex"] = len(sections) - 1
            slots.append(item)
    if not 1 <= len(slots) <= 100:
        raise HTTPException(422, "请上传包含 1 至 100 道编号题目的试卷")
    return dict(paperTitle=parsed["paperTitle"], grade=parsed["grade"], subject=parsed["subject"],
                totalScore=sum(q["score"] for q in slots), sections=sections, slots=slots)
