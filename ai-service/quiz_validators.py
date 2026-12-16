"""共享题目结构、内容复核与媒体清理。"""

import re
from collections import Counter
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field, StringConstraints, model_validator

import quiz_media
from quiz_docx_parser import _fingerprint


BasicType = Literal["single", "multiple", "judge", "blank", "open"]
QuestionType = Literal[BasicType, "composite", "essay"]
TYPES = {"single": "单选题", "multiple": "多选题", "judge": "判断题", "blank": "填空题", "open": "问答题",
         "composite": "复合材料题", "essay": "写作题"}
CHOICES = "ABCDEF"
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=900)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=18000)]


class SubQuestion(BaseModel):
    no: int = Field(gt=0)
    type: BasicType
    stem: LongText
    options: list[Text] = Field(default_factory=list, max_length=6)
    explanation: LongText
    answers: list[LongText] = Field(min_length=1, max_length=6)
    score: int = Field(gt=0)


class QuestionContent(BaseModel):
    type: QuestionType
    stem: LongText
    options: list[Text] = Field(default_factory=list, max_length=6)
    explanation: LongText
    answers: list[LongText] = Field(min_length=1, max_length=100)
    knowledgePoints: list[str] = Field(default_factory=list)
    subQuestions: list[str | dict] = Field(default_factory=list, max_length=100)

    @model_validator(mode="before")
    @classmethod
    def summarize_parts(cls, data):
        if not isinstance(data, dict) or data.get("type") != "composite":
            return data
        parts = data.get("subQuestions")
        if not isinstance(parts, list) or not parts or not all(isinstance(p, dict) for p in parts):
            raise ValueError("复合材料题至少需要一道结构化小题")
        for part in parts:
            if not isinstance(part.get("stem"), str) or not part["stem"].strip():
                raise ValueError("小题题干不能为空")
            options = part.get("options", [])
            if not isinstance(options, list) or not all(isinstance(option, str) for option in options):
                raise ValueError("小题选项应为文本列表")
        # 原卷可能无答案。已作答时以逐问内容为准，避免重复生成两套答案。
        result = dict(data)
        if all(isinstance(p.get("answers"), list) and p["answers"] for p in parts):
            result["answers"] = [f"{i}. " + "、".join(map(str, p["answers"])) for i, p in enumerate(parts, 1)]
        if all(p.get("explanation") for p in parts):
            result["explanation"] = "\n".join(f"{i}. {p['explanation']}" for i, p in enumerate(parts, 1))
        return result


class Question(QuestionContent):
    source: str = Field(default="", max_length=360)
    id: str = ""
    subject: str = ""
    grade: str = ""
    score: int = Field(default=3, gt=0)
    difficulty: str = ""
    images: list[str] = Field(default_factory=list)
    explanationImages: list[str] = Field(default_factory=list)
    originTag: str = ""
    needsExplanation: bool = False


def validate_counts(counts):
    if not 1 <= sum(counts.values()) <= 20:
        raise HTTPException(422, "各题型数量相加需要在 1 至 20 道之间")
    return {kind: count for kind, count in counts.items() if count}


def _check_math(text: str, index: int):
    delimiter = None
    for token in re.findall(r"(?<!\\)\$\$?", text):
        if delimiter and token != delimiter:
            raise HTTPException(422, f"第 {index} 题的公式分隔符不匹配")
        delimiter = None if delimiter else token
    if delimiter:
        raise HTTPException(422, f"第 {index} 题的公式分隔符未闭合")


def _validate_fields(item: QuestionContent | SubQuestion, index: int):
    for value in [item.stem, *item.options, *item.answers, item.explanation]:
        _check_math(value, index)
    if item.type in {"single", "multiple"}:
        valid = set(CHOICES[:len(item.options)])
        answers = set(item.answers)
        minimum = 1 if item.type == "single" else 2
        maximum = 1 if item.type == "single" else len(item.options)
        if (not 2 <= len(item.options) <= 6 or len(set(item.options)) != len(item.options) or
                not minimum <= len(answers) <= maximum or len(answers) != len(item.answers) or not answers <= valid):
            raise HTTPException(422, f"第 {index} 题的选项或正确答案不符合题型")
    elif item.options or (item.type == "judge" and item.answers not in (["正确"], ["错误"])):
        raise HTTPException(422, f"第 {index} 题的答案不符合题型")


def validate_questions(questions: list[QuestionContent], counts: dict):
    if Counter(item.type for item in questions) != validate_counts(counts):
        raise HTTPException(422, "题目数量与各题型设置不一致，请核对")
    for index, item in enumerate(questions, 1):
        _validate_fields(item, index)
        if item.type == "composite":
            try:
                parts = [SubQuestion.model_validate(part) for part in item.subQuestions]
            except ValueError as exc:
                raise HTTPException(422, "请填写完整的小题题号、题干、题型、答案、解析与分值") from exc
            if isinstance(item, Question) and sum(p.score for p in parts) != item.score:
                raise HTTPException(422, "小题分值合计必须等于整题分值")
            for no, part in enumerate(parts, 1):
                part.no = no
                _validate_fields(part, index)
                _check_explanation(part)
            item.subQuestions = [p.model_dump() for p in parts]
            continue
        if len(item.answers) > 6:
            raise HTTPException(422, "每题答案最多六项")
        if item.type == "essay" and (item.subQuestions or any(
                re.fullmatch(r"(?:范文|答案|例文)?(?:略|省略|待补充|见解析)[。.]?", s)
                for s in [*item.answers, item.explanation])):
            raise HTTPException(422, "写作题需要完整范文和审题解析")
        for part in item.subQuestions:
            _check_math(part if isinstance(part, str) else str(part.get("stem", "")), index)


CONCLUSION = re.compile(
    r"(?:(?:故|应|所以|因此|^|[，。,\s])选(?:择)?|正确选项|答案)\s*(?:是|为|应为)?\s*[:：]?\s*[*$（(]*"
    r"([A-F](?:[\s、,，和及与]*[A-F])*)[\s*$）)。.!！]*$", re.I)
CONTRADICTIONS = ("题图位置需相应调整", "题干有误", "与题图矛盾", "题目存在矛盾")
SUBQUESTION = re.compile(r"(?<![A-Za-z0-9])[（(]\s*[1-9]\d*\s*[）)]")


def valid_assets(names):
    assets = []
    for name in names:
        if not isinstance(name, str) or not quiz_media.ASSET.fullmatch(name):
            continue
        try:
            path = (quiz_media.IMAGES / name).resolve()
            if path.parent == quiz_media.IMAGES and path.is_file() and name not in assets:
                assets.append(name)
        except (OSError, RuntimeError):
            continue
    return assets


def review_question(item: QuestionContent):
    if item.type not in ("composite", "essay") and SUBQUESTION.search(item.stem):
        item.subQuestions = []
    validate_questions([item], {item.type: 1})
    if item.type != "composite":
        _check_explanation(item)


def _check_explanation(item: QuestionContent | SubQuestion):
    for phrase in CONTRADICTIONS:
        if phrase in item.explanation:
            raise ValueError(f"解析出现“{phrase}”，请核对条件并纠正")
    if item.type in {"single", "multiple"} and (conclusion := CONCLUSION.search(item.explanation)):
        if set(re.findall("[A-F]", conclusion[1].upper())) != set(item.answers):
            raise ValueError(f"答案与解析结论冲突：解析选择 {conclusion[1]}，答案为 {'、'.join(item.answers)}")


def question_fingerprint(question):
    options = list(question.get("options", []))
    if question.get("type") == "composite":
        for part in question.get("subQuestions", []):
            options.extend([part["stem"], *part.get("options", [])])
    return _fingerprint(question["stem"], options)


def new_question(item: QuestionContent, metadata, images=(), explanation_images=(), original=None):
    if item.type == "composite" and "score" not in metadata:
        metadata = dict(metadata, score=sum(SubQuestion.model_validate(p).score for p in item.subQuestions))
    content = item.model_dump(include=set(QuestionContent.model_fields))
    question = Question(**content, **metadata, images=valid_assets(images),
                        explanationImages=valid_assets(explanation_images))
    review_question(question)
    result = question.model_dump()
    fingerprint = question_fingerprint(result)
    if original and fingerprint in (original.get("fingerprint"), question_fingerprint(original)):
        raise ValueError("变式不得照抄母题")
    return dict(result, id=fingerprint, fingerprint=fingerprint)
