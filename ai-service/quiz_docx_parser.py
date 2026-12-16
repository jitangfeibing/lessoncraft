"""离线拆分初中数学解析卷和原卷。题库只接收通过校验的 questions。"""

import hashlib  # 保留旧模块的哈希入口
import re
import unicodedata
from pathlib import Path
from zipfile import ZipFile

from quiz_docx_common import (
    CHINESE, ERROR, IMAGE, WATERMARK_HASH_PREFIXES, _Document, _clean_points,
    _fingerprint, _metadata, infer_grade,
)


SECTION = re.compile(
    r"^(?:([一二三四五六七八九十]+)[、.．]\s*)?"
    r"(多项选择题|多选题|单项选择题|单选题|选择题|填空题|解答题|计算题|证明题|"
    r"应用题|综合题|判断题|(?=[（(]本题共))"
)
TOPIC = re.compile(r"^(?:题型|类型|专题)\s*[一二三四五六七八九十\d]+\s*[、.．:：]?\s*(.+)")
QUESTION = re.compile(
    r"^(?:【?(?:例题?|变式(?:训练)?|练习)\s*)?(\d{1,3})\s*(?:[．、】]|[.](?!\d))\s*"
)
ORIGIN = re.compile(r"^[（(]((?:19|20)\d{2}[^()（）\n]{1,65})[）)]")
POINTS = re.compile(r"^[（(]\s*(?:本题)?\s*(\d+)\s*分\s*[）)]")
MARK = re.compile(r"【(答案|分析|详解|解析|点睛|解答|点评|知识点)】")
OPTION = re.compile(r"([A-DＡ-Ｄ])[.．]")


def _section(line, numbered, index):
    if line.startswith("|") and "阅卷人" in line:
        line = re.sub(r"[|\s]|<br>|阅卷人|得分|---", "", line)
    match = SECTION.match(line)
    if not match or (not match[1] and not match[2] and not numbered):
        return None
    label = match[2]
    kind = "open"
    if "多" in label:
        kind = "multiple"
    elif "选" in label:
        kind = "single"
    elif "判断" in label:
        kind = "judge"
    elif "填" in label:
        kind = "blank"
    score = re.search(r"每(?:小)?题\s*(\d+)\s*分", line)
    total = re.search(r"(\d+)\s*小?题.*?共(?:计)?\s*(\d+)\s*分", line)
    value = int(score[1]) if score else 0
    if not value and total and int(total[1]):
        value = int(total[2]) // int(total[1])
    if numbered and not match[1] and index < len(CHINESE):
        line = CHINESE[index] + "、" + line
    return dict(title=line, type=kind, score=value or (6 if kind == "open" else 3), questions=[])


def _knowledge(path, title, topic, tips):
    points = []
    for match in re.finditer(r"(?:本题|此题)(?:主要)?考[查察](?:了|的是)?(?:学生对)?([^，,。．；：\n]+)", tips):
        for item in re.split("、|以及", match[1]):
            item = item.strip().removesuffix("等知识点")
            if 1 < len(item) <= 35:
                points.append(item)
    for name in [*path.parent.parts, title, topic]:
        match = re.search(r"(?:第[一二三四五六七八九十\d]+(?:章|单元)|^专题\s*\d*(?:[.．]\d+)*)[、\s.《：]*(.+)", name)
        if match:
            name = re.split(r"[》】]|[（(]第|重难点|专项讲练|专项训练|技巧提升|[（(]解析", match[1])[0]
        elif name != topic and not re.match(r"^\s*[-—–]?\d+[.．]\d+", name):
            continue
        if name.strip() and not name.startswith("（") and not IMAGE.search(name):
            points.append(name.strip())
    return _clean_points(points)


def _split_options(stem):
    # 优先使用行首的 A 标号，避免把题干中“连接点A．”当作选项。
    matches = list(OPTION.finditer(stem))
    first = re.search(r"(?m)^[ \t]*[AＡ][.．]", stem)
    if first:
        matches = [m for m in matches if m.start() >= first.start()]
    start = next((i for i, m in enumerate(matches) if m[1] in "AＡ"), None)
    if start is None:
        return stem, [], []
    matches = matches[start:]
    labels = [unicodedata.normalize("NFKC", m[1]) for m in matches]
    ends = [m.start() for m in matches[1:]] + [len(stem)]
    options = [stem[m.end():end].strip() for m, end in zip(matches, ends)]
    return stem[:matches[0].start()].strip(), labels, options


def _question(meta, path, section, topic, no, lines, errors, blueprint):
    raw = "\n".join(lines)
    pieces = MARK.split(raw)
    blocks = {"stem": [pieces[0]]}
    for key, value in zip(pieces[1::2], pieces[2::2]):
        blocks.setdefault(key, []).append(value)
    text = {k: "\n".join(v).strip() for k, v in blocks.items()}
    stem, origin, score = text.pop("stem"), "", section["score"]
    for _ in range(2):
        tag = ORIGIN.match(stem)
        points = POINTS.match(stem)
        if tag and re.search(r"[·•]|年级|初[一二三]|期[中末]|月考|中考|联考", tag[1]):
            origin, stem = tag[1], stem[tag.end():].lstrip()
        elif points:
            score, stem = int(points[1]), stem[points.end():].lstrip()
        else:
            break
    answer = text.pop("答案", "")
    explicit = [tag.strip() for tag in re.split(r"[、,，;；\n]", text.pop("知识点", ""))
                if tag.strip() and tag.strip() != "待补充"]
    explanation = "\n".join(v for v in text.values() if v)
    warnings = list(dict.fromkeys(errors[int(i)] for i in ERROR.findall(raw) if int(i) < len(errors)))
    kind = section["type"]
    body, labels, options = _split_options(stem)
    if not kind:
        if labels and (labels[:2] == ["A", "B"] or re.fullmatch(r"[a-zA-ZＡ-Ｚ]+", answer)):
            kind = "multiple" if "多选" in body or "多项选择" in body else "single"
        elif re.search(r"[（(]1[)）].*[（(]2[)）]", stem, re.S):
            kind = "open"
        elif re.search(r"_{2,}|＿{2,}|　{2,}", stem):
            kind = "blank"
        else:
            kind = "open"
    answers = [answer] if answer else []
    reasons = []
    if kind in ("single", "multiple"):
        stem = body
        if len(options) < 2 or not all(options):
            reasons.append("选择题选项不足或为空")
        if labels != list("ABCD"[:len(labels)]):
            reasons.append("选项标号不连续")
        if answer:
            answer = IMAGE.sub("", answer).strip()
            conclusion = re.search(r"故选[：:]\s*([A-D]+)[．。.]?\s*$", answer)
            if conclusion:
                explanation = "\n".join(filter(None, (answer, explanation)))
                answer = conclusion[1]
            letters = re.sub(r"[\s,，、.．。;；$]", "", unicodedata.normalize("NFKC", answer)).upper()
            if not re.fullmatch("[A-Z]+", letters) or not set(letters) <= set(labels):
                reasons.append("答案字母越界或格式错误")
            elif kind == "single" and len(letters) != 1:
                reasons.append("单选题答案不唯一")
            else:
                answers = list(dict.fromkeys(letters))
    else:
        options = []
    if not stem:
        reasons.append("缺少题干")
    if not answers and not blueprint:
        reasons.append("缺少答案")
    if warnings:
        reasons.append("公式或配图解析失败")
    score = score or (6 if kind == "open" else 3)
    difficulty = "基础" if kind != "open" or score <= 6 else "进阶" if score <= 8 else "挑战"
    tips = text.get("点睛", "") + "\n" + text.get("点评", "")
    result = dict(meta, questionNo=no, type=kind, score=score, difficulty=difficulty,
                  originTag=origin, stem=stem, options=options, answers=answers,
                  explanation=explanation, needsExplanation=not explanation,
                  knowledgePoints=_clean_points(explicit) or _knowledge(path, meta["paperTitle"], topic, tips),
                  images=list(dict.fromkeys(IMAGE.findall("\n".join([stem, *options])))),
                  explanationImages=list(dict.fromkeys(IMAGE.findall(raw[len(pieces[0]):]))),
                  fingerprint=_fingerprint(stem, options), warnings=warnings)
    if reasons:
        result["reasons"] = reasons
    return result


def _parse(docx_path, grade, media_dir, blueprint, filename=None):
    path = Path(filename or docx_path)
    with ZipFile(docx_path) as archive:
        return _parse_document(_Document(archive, media_dir), path, grade, blueprint)


def _parse_document(doc, path, grade, blueprint):
    blocks = list(doc.blocks())
    title = ""
    if blueprint and not grade:
        grade = infer_grade(" ".join(line for line, _ in blocks[:3] if not QUESTION.match(line)))
    sections, questions, rejected = [], [], []
    section = None
    topic = ""
    no = None
    lines = []
    question_blocks = []

    def finish():
        if lines:
            question_blocks.append((section, topic, no, lines))

    # 专项讲义开头常有编号的知识点清单。仅当首个题型前确实没有答题块时跳过导语。
    first_topic = next((i for i, (s, _) in enumerate(blocks)
                        if s.startswith(("题型", "类型")) and TOPIC.match(s)), 0)
    intro = not blueprint and not any(MARK.search(s) or _section(s, n, 0) for s, n in blocks[:first_topic])
    for index, (line, numbered) in enumerate(blocks):
        if intro and 0 < index < first_topic and not TOPIC.match(line):
            continue
        header = _section(line, numbered, len(sections))
        sub = TOPIC.match(line)
        if header or (sub and title and len(line) < 65):
            finish()
            lines = []
            topic = sub[1] if sub and not header else ""
            section = header or dict(title=line, type="", score=0, questions=[])
            sections.append(section)
            continue
        match = QUESTION.match(line)
        # 教师卷的数字答案（如“8．”）可能单独成行，紧跟答案标记。
        if match and match.end() == len(line) and lines and lines[-1].endswith("【答案】"):
            match = None
        example = re.match(r"例[．.]", line)
        if match or example:
            finish()
            if section is None:
                section = dict(title="", type="", score=0, questions=[])
                sections.append(section)
            no = int(match[1]) if match else None
            lines = [line[(match or example).end():].strip()]
        elif lines:
            lines.append(line)
        elif not sections:
            candidate = IMAGE.sub("", line).strip()
            if not title:
                title = candidate
            elif re.fullmatch(r"(?:期[中末]|月考|单元|章节).{0,10}卷?\d*", candidate):
                title += " " + candidate
    finish()
    meta = _metadata(path, title, grade, "初中数学")
    doc.filter_repeated(lines for _, _, _, lines in question_blocks)
    for section, topic, no, lines in question_blocks:
        if no is None:
            no = len(section["questions"]) + 1
        item = _question(meta, path, section, topic, no, lines, doc.errors, blueprint)
        if "reasons" in item:
            rejected.append(item)
        else:
            questions.append(item)
        if blueprint or "reasons" not in item:
            section["questions"].append(item)
    doc.save_images()
    return dict(meta, sections=sections, questions=questions, rejected=rejected,
                formulaStats=dict(doc.stats), warnings=doc.errors,
                watermarkStats=dict(doc.filtered), watermarksFiltered=sum(doc.filtered.values()))


def parse_quiz_docx(docx_path, media_dir=None, grade=None):
    """返回有效题、拒收题及逐类公式计数。未指定 media_dir 时只计算图片文件名。"""
    return _parse(docx_path, grade, media_dir, False)


def parse_paper_blueprint(docx_path, media_dir=None, filename=None):
    """原卷沿用相同拆题规则，sections 保留各大题及其原始题号顺序，允许无答案。"""
    return _parse(docx_path, None, media_dir, True, filename)

