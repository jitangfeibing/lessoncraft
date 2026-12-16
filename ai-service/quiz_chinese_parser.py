"""按材料与实际题号拆分初中语文解析卷和无答案原卷。"""

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from zipfile import ZipFile

from quiz_docx_common import ERROR, IMAGE, _Document, _clean_points, _fingerprint, _metadata

SECTION = re.compile(r"^[一二三四五六七八九十]+[、.．]\s*")
SUBSECTION = re.compile(r"^[（(][一二三四五六七八九十]+[）)]\s*")
NUMBER = re.compile(r"^(\d{1,3})\s*(?:[、．]|[.](?!\d)|(?=[（(]\d+\s*分)|(?=下列))\s*")
PAREN = re.compile(r"^[（(](\d{1,2})[）)][.．]?\s*")
MARK = re.compile(r"【(参考答案|答案解析|答案|范文|例文|解析|详解|分析|点评|点睛|审题立意|参考译文|译文)】")
ANSWER = {"答案", "参考答案", "答案解析", "范文", "例文"}
SCORE = re.compile(r"[（(]\s*(?:本题|共|共计)?\s*(\d{1,2})\s*分[。.]?\s*[）)]")
OPTION = re.compile(r"([A-FＡ-Ｆ])[.．、]")
READING = re.compile(r"文言文|现代文|非连续|古诗(?:词|歌)?(?:阅读|鉴赏|赏析)|诗歌|一首诗|古诗文阅读|古诗文鉴赏|阅读理解")
ESSAY = re.compile(r"^(?:作文|写作|题目[：:]|(?:半?命题|材料)作文)|按要求作文|写一篇(?:不少于.{0,8}字的)?(?:文章|作文|记叙文|议论文)")
LINK = re.compile(r"^【(?:链接|补充|拓展)(?:材料)?[一二三四五\d]*】")


@dataclass
class Unit:
    section: dict
    kind: str
    no: int | None = None
    lines: list[str] = field(default_factory=list)


def _reading_start(line):
    return (re.match(r"^(?:请?阅读(?:提示|下|《|[（(]|名著|文章|课文|文本|选段|材料|.{1,24}完成)|《.+》第[一二三四五六七八九十百]+回$)", line)
            or READING.match(line))


def _numbered_reading(body):
    return re.match(r"^(?:请?阅读(?:《.+?》，完成|.{0,18}(?:文言文|现代文|非连续|古诗|诗歌|首诗|古文|诗词|一首词))"
                    r"|(?:古诗词?|文言文|诗歌|现代文|非连续性文本)(?:阅读|赏析|鉴赏))", body)


def _implicit_readings(units):
    # 有的选择题组省略了导语。仅在连续两题共用带题号的答案且前面有独立原文时回收该段。
    for i in range(2, len(units)):
        prev, first, second = units[i-2:i+1]
        if first.kind or second.kind or first.no + 1 != second.no or not prev.lines:
            continue
        paragraph = prev.lines[-1]
        if (len(paragraph) < 70 or MARK.search(paragraph) or MARK.search("\n".join(first.lines))
                or not re.search(r"【答案】\s*" + str(first.no) + r"[.．、]", "\n".join(second.lines))):
            continue
        first.kind = "composite"
        first.lines[0] = f"{first.no}. " + first.lines[0]
        second.lines[0] = f"{second.no}. " + second.lines[0]
        first.lines = [prev.lines.pop(), *first.lines, *second.lines]
        second.lines.clear()
    return [u for u in units if u.lines or u.kind]


def _collect(lines, path):
    """先按板块和材料分组。解析中重现的小题号属于当前组。"""
    sections, units = [], []
    title = ""
    section = None
    unit = None
    last = 0
    solved = False
    for line in lines:
        header = SECTION.match(line)
        sub = SUBSECTION.match(line)
        if header or sub:
            if sub and unit and unit.kind == "composite" and not unit.lines:
                units.pop()
            label = line[(header or sub).end():]
            section = dict(title=line, questions=[])
            sections.append(section)
            unit = None
            last = 0
            solved = False
            if ESSAY.search(label):
                unit = Unit(section, "essay")
                if label.startswith("题目") or not re.fullmatch(r"(作文|写作)[：:\s]*(?:[（(].*?[）)])?[。.]?", label):
                    unit.lines.append(label)
            elif (READING.search(label) or _reading_start(label)
                  or sub and "阅读" in label and "积累" not in label) and "默写" not in label:
                unit = Unit(section, "composite", lines=[line] if sub or label.startswith(("阅读", "请阅读")) else [])
            if unit:
                units.append(unit)
            continue

        number = NUMBER.match(line)
        no = int(number[1]) if number else None
        body = line[number.end():] if number else line
        is_question = number and (not solved or no > last)
        if section is None:
            if not number and not _reading_start(line) and not ESSAY.search(line) and not line.startswith(("【甲】", "【材料一】")):
                if not title and not re.fullmatch(r"班级|姓名|学号|分数|[（(].*", line):
                    title = IMAGE.sub("", line).strip()
                elif title and re.fullmatch(r"第[一二三四五六七八九十\d]+套", line):
                    title += " " + line
                continue
            section = dict(title="", questions=[])
            sections.append(section)

        if unit and unit.kind == "essay":
            if number and unit.no is None and not solved and (not unit.lines or ESSAY.search(body)):
                unit.no = no
                line = body
        else:
            new = None
            if (is_question or not number and not unit) and ESSAY.search(body):
                new = Unit(section, "essay", no)
                line = body
            elif (is_question and _numbered_reading(body)
                  and not (unit and unit.kind == "composite" and unit.lines and not solved)):
                if unit and not unit.lines:
                    units.pop()
                new = Unit(section, "composite", no)
                line = body
            elif not number and (_reading_start(line) or re.match(r"^【(?:甲|材料一)】(?!文|段)", line)):
                if unit is None or solved or (unit.kind == "composite" and _reading_start(line)
                                              and any(NUMBER.match(s) or PAREN.match(s) for s in unit.lines)):
                    new = Unit(section, "composite")
            elif is_question and (unit is None or unit.kind != "composite"
                                  or solved and (unit.no or "名著阅读" in section["title"])):
                new = Unit(section, "", no)
                line = body
            if new:
                unit = new
                units.append(unit)
                solved = False
            if is_question:
                last = no
            if unit is None:
                continue
        unit.lines.append(line)
        solved = solved or bool(MARK.search(line))

    return title or path.stem, sections, _implicit_readings(units)


def _fields(text):
    parts = MARK.split(text)
    answers, explanations = [], []
    for label, content in zip(parts[1::2], parts[2::2]):
        if content.strip():
            (answers if label in ANSWER else explanations).append(content.strip())
    return parts[0].strip(), "\n".join(answers), "\n".join(explanations)


def _basic_fields(raw):
    # 语段综合题仍作为一道开放题，逐问作答的题干与解析要分别拼接。
    pieces = re.split(r"(?m)(?=^[（(]\d+[）)])", raw)
    if sum("【答案】" in s for s in pieces) < 2:
        return _fields(raw)
    return tuple("\n".join(filter(None, values)) for values in zip(*map(_fields, pieces)))


def _distribute(text, questions, key, parenthesized):
    """集中答案可同段出现。仅接受实际题号，解析另兼容从 1 起的局部序号。"""
    if not text:
        return
    ids = list(questions)
    pattern = r"(?:^|(?<=[\s。；;]))(\d{1,3})\s*(?:[、．]|[.](?!\d))"
    if parenthesized and PAREN.match(text):
        pattern = r"(?<!\S)[（(](\d+)[）)]"
    marks = list(re.finditer(pattern, text))
    numbers = [int(m[1]) for m in marks]
    if key == "explanation" and numbers == list(range(1, len(ids)+1)):
        numbers = ids
    pairs = [(m, n) for m, n in zip(marks, numbers) if n in questions]
    if not pairs:
        questions[ids[-1]][key].append(text)
        return
    for i, (match, n) in enumerate(pairs):
        end = pairs[i+1][0].start() if i+1 < len(pairs) else len(text)
        prefix = text[:match.start()] if i == 0 else ""
        questions[n][key].append((prefix + text[match.end():end]).strip())


def _split_reading(lines):
    material, questions, solution = [], {}, []
    in_link = False
    prompts = MARK.split("\n".join(lines), maxsplit=1)[0]
    numbering = NUMBER if any(NUMBER.match(x) for x in prompts.splitlines()) else PAREN

    def flush():
        if solution and questions:
            _, answers, analysis = _fields("\n".join(solution))
            _distribute(answers, questions, "answers", numbering == PAREN)
            _distribute(analysis, questions, "explanation", numbering == PAREN)
        solution.clear()

    for line in lines:
        line = re.sub(r"【(\d+)题(?:详解|解析)】", r"【详解】\1. ", line)
        if LINK.match(line):
            flush()
            in_link = True
        match = numbering.match(line)
        if match and int(match[1]) not in questions:
            n = int(match[1])
            # 已进入集中解析后，局部序号 1、2 等不是下一道题。
            if not solution or n > max(questions, default=0):
                flush()
                questions[n] = dict(stem=[], answers=[], explanation=[])
                line = line[match.end():]
                in_link = False
        marker = MARK.search(line)
        if solution and not in_link:
            solution.append(line)
            continue
        before = line[:marker.start()] if marker else line
        if before:
            if in_link or not questions:
                material.append(before)
            else:
                questions[next(reversed(questions))]["stem"].append(before)
        if marker:
            in_link = False
            solution.append(line[marker.start():])
    flush()
    return "\n".join(material), {n: tuple("\n".join(v).strip() for v in q.values())
                                for n, q in questions.items()}


def _score(stem, answer, warnings, no):
    parts = re.split(r"(?m)^[（(]\d+[）)]", stem)
    if len(parts) >= 3 and all(SCORE.search(s) for s in parts[1:]):
        total = sum(int(SCORE.search(s)[1]) for s in parts[1:])
        stated = SCORE.search(parts[0])
        if stated and int(stated[1]) != total:
            warnings.append(f"第{no}题标分与分项冲突，采用分项合计 {total} 分")
        return total
    values = [int(v) for v in SCORE.findall(stem) if int(v)]
    tagged = SCORE.match(answer)
    if tagged:
        values.insert(0, int(tagged[1]))
    if len(set(values)) > 1:
        warnings.append(f"第{no}题分值冲突 {values}，采用题干末次标分 {values[-1]} 分")
    return values[-1] if values else 0


def _part(no, fields, section, kind, warnings, reasons, blueprint):
    stem, answer, explanation = fields
    score = _score(stem, answer, warnings, no)
    answer = SCORE.sub("", answer, count=1).strip() if SCORE.match(answer) else answer
    stem = SCORE.sub("", stem).strip()
    options = []
    matches = list(OPTION.finditer(stem))
    multi_prompt = bool(re.search(r"[（(]1[)）].*[（(]2[)）]", stem, re.S))
    if not kind:
        if ("选择题" in section or
                (not multi_prompt and not re.search("说说理由|说明理由|选择两项填入", stem)
                 and (matches or re.search("一项是|的一项[（(]", stem)))):
            kind = "single"
        elif re.search("简答|回答小题|为什么|简析|说说|简述|赏析|概括|说明理由|谈谈", stem[:90]):
            kind = "open"
        elif re.search("默写|补写|填空|空缺处|补全下列句子|字词书写|填写在横线", stem[:70]+section):
            kind = "blank"
        elif re.search("_{2,}|＿{2,}", stem) and not multi_prompt and not re.search("为什么|简析|说说|简述|赏析", stem):
            kind = "blank"
        else:
            kind = "open"
    if kind == "single":
        ends = [m.start() for m in matches[1:]] + [len(stem)]
        options = [stem[m.end():end].strip() for m, end in zip(matches, ends)]
        labels = unicodedata.normalize("NFKC", "".join(m[1] for m in matches))
        if matches:
            stem = stem[:matches[0].start()].strip()
        if len(options) < 2 or not all(options) or labels != "ABCDEF"[:len(options)]:
            reasons.append(f"第{no}题选择题选项不足、为空或标号不连续")
        choice = re.fullmatch(r"([A-F])(?:[。．.；;，,：:]\s*(.*))?", unicodedata.normalize("NFKC", answer).upper(), re.S)
        if choice and choice[1] in labels and not re.fullmatch("[A-F]", choice[2] or ""):
            if choice[2]:
                explanation = (answer[2:] + "\n" + explanation).strip()
            answer = choice[1]
        elif answer:
            reasons.append(f"第{no}题单选答案不唯一或越界")
    if not stem:
        reasons.append(f"第{no}题缺少题干")
    if (not answer or re.fullmatch(r"(?:略|省略|答案略|范文略|见解析|待补充)[。.]?", answer)) and not blueprint:
        reasons.append(f"第{no}题缺少" + ("范文" if kind == "essay" else "答案"))
    return dict(no=no, stem=stem, type=kind, options=options, answers=[answer] if answer else [],
                explanation=explanation, score=score)


def _knowledge(path, title, section, item):
    stem = item["stem"]
    context = stem[:100] + section
    points = []
    if item["type"] == "essay":
        points.append("写作")
    elif item["type"] == "composite":
        if re.search(r"非连续|【材料[一二三\d]】|材料一[：:]", stem + section):
            points.append("非连续性文本")
        elif "文言" in context:
            points.append("文言文阅读")
        elif re.search(r"诗歌|古诗|一首诗|词[，。]|月歌|诗词", context):
            points.append("古诗鉴赏")
        else:
            points.append("现代文阅读")
    elif item["type"] == "blank" and re.search("古诗|诗句|诗词|默写|补写|名句", context):
        points.append("古诗文默写")
    elif item["type"] in ("single", "blank"):
        for tag, pattern in [("字音", "注音|拼音|读音|字音"), ("字形", "错别字|字形|书写"),
                             ("成语", "成语"), ("病句", "语病|病句"), ("文学常识", "常识|作家及作品")]:
            if re.search(pattern, stem):
                points.append(tag)
    if re.search("名著|整本书|《西游记》", context + title):
        points.append("名著阅读")
    for name in (*path.parent.parts, title, path.stem):
        topic = re.search(r"(?:专题|专项|第\s*\d+\s*课|名著导读)[\d一二三四五六七八九十.．、：:\s]*(.+)", name)
        if topic:
            tag = re.split(r"[（(【\-]|专项训练|训练题", topic[1])[0].strip("《》 ")
            if len(tag) <= 35 and tag not in ("训练", "练习", "试卷"):
                points.append(tag)
    for phrase in re.findall(r"(?:本题|此题)(?:主要)?考[查察](?:了|的是)?(?:学生)?(?:对)?([^，,。．；：\n]+)", item["explanation"]):
        for tag in re.split("、|以及", phrase):
            tag = re.sub(r"(?:的?能力|等知识点|的掌握情况)$", "", tag).strip(" 的")
            if 1 < len(tag) <= 22 and not re.search(r"[\d$|【】]|解答|需要|要求", tag):
                points.append(tag)
    return _clean_points(points) or ["语言积累与运用"]


DEFAULT_SCORE = {"single": 3, "blank": 3, "open": 4, "essay": 50}


def _reading(unit, warnings, reasons, blueprint):
    stem, fields = _split_reading(unit.lines)
    no = unit.no or next(iter(fields), 0)
    subs = [_part(n, values, "", "", warnings, reasons, blueprint) for n, values in fields.items()]
    if not stem:
        reasons.append("复合题缺少材料题干")
    if not subs:
        reasons.append("复合题无有效小题")
    intro = stem.split("\n", 1)[0]
    target = SCORE.search(intro) or SCORE.search(unit.section["title"])
    remaining = int(target[1]) if target else 0
    missing = [q for q in subs if not q["score"]]
    remaining -= sum(q["score"] for q in subs)
    for i, q in enumerate(missing):
        count = len(missing)-i
        q["score"] = remaining // count if count <= remaining <= 12*count else DEFAULT_SCORE[q["type"]]
        remaining -= q["score"]
    score = sum(q["score"] for q in subs)
    if target and score != int(target[1]):
        warnings.append(f"复合题标分 {target[1]} 与小题合计冲突，采用 {score} 分")
    return dict(no=no, type="composite", stem=stem, options=[], score=score, subQuestions=subs,
                answers=[f"{q['no']}. {a}" for q in subs for a in q["answers"]],
                explanation="\n".join(f"{q['no']}. {q['explanation']}" for q in subs if q["explanation"]))


def _question(unit, meta, path, errors, blueprint, next_no):
    raw = "\n".join(unit.lines)
    warnings = [errors[int(i)] for i in ERROR.findall(raw) if int(i) < len(errors)]
    reasons = ["公式或配图解析失败"] if warnings else []
    section = unit.section["title"]
    if unit.kind == "composite":
        item = _reading(unit, warnings, reasons, blueprint)
    else:
        item = _part(unit.no or next_no, _basic_fields(raw), section, unit.kind, warnings, reasons, blueprint)
        if not item["score"]:
            stated = SCORE.search(section) if unit.kind == "essay" else re.search(r"每小?题\s*(\d+)\s*分", section)
            item["score"] = int(stated[1]) if stated else DEFAULT_SCORE[item["type"]]
    parts = [item["stem"], *item["options"]]
    for sub in item.get("subQuestions", []):
        parts.extend([sub["stem"], *sub["options"]])
    solutions = "\n".join([*item["answers"], item["explanation"]])
    result = dict(meta, questionNo=item.pop("no"), **item,
                  originTag="", warnings=warnings, difficulty="基础" if item["score"] <= 6 else "进阶",
                  knowledgePoints=_knowledge(path, meta["paperTitle"], section, item),
                  needsExplanation=not item["explanation"],
                  images=list(dict.fromkeys(IMAGE.findall("\n".join(parts)))),
                  explanationImages=list(dict.fromkeys(IMAGE.findall(solutions))),
                  fingerprint=_fingerprint(parts[0], parts[1:]))
    if reasons:
        result["reasons"] = reasons
    return result


def _parse(docx_path, media_dir, grade, blueprint, filename=None):
    path = Path(filename or docx_path)
    with ZipFile(docx_path) as archive:
        doc = _Document(archive, media_dir)
        title, sections, units = _collect([s for s, _ in doc.blocks(align_frames=True)], path)
        meta = _metadata(path, title, grade, "初中语文")
        doc.filter_repeated(u.lines for u in units)
        questions, rejected, warnings = [], [], []
        next_no = 1
        for unit in units:
            item = _question(unit, meta, path, doc.errors, blueprint, next_no)
            next_no = item["questionNo"] + 1
            if item.get("subQuestions"):
                next_no = max(next_no, item["subQuestions"][-1]["no"] + 1)
            warnings.extend(item["warnings"])
            if "reasons" in item:
                rejected.append(item)
            else:
                questions.append(item)
                unit.section["questions"].append(item)
        doc.save_images()
        return dict(meta, questions=questions, rejected=rejected, warnings=warnings,
                    sections=[s for s in sections if s["questions"]], formulaStats=dict(doc.stats),
                    watermarkStats=dict(doc.filtered), watermarksFiltered=sum(doc.filtered.values()))


def parse_chinese_docx(docx_path, media_dir=None, grade=None):
    return _parse(docx_path, media_dir, grade, False)


def parse_chinese_paper_blueprint(docx_path, media_dir=None, filename=None):
    return _parse(docx_path, media_dir, None, True, filename)
