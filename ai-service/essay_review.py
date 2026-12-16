from typing import Annotated

from fastapi import HTTPException
from pydantic import BaseModel, Field, StringConstraints, ValidationError

from model_api import MODE
from structured_ai import generate_json


Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


class EssayBrief(BaseModel):
    title: Label
    grade: str = Field(default="", max_length=30)
    score: int = Field(ge=3, le=100)
    requirements: str = Field(default="", max_length=2500)
    preferences: str = Field(default="", max_length=1500)


class Criterion(BaseModel):
    name: Label
    maxScore: int = Field(ge=1, le=100)
    standard: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=900)]


class Rubric(BaseModel):
    criteria: list[Criterion] = Field(min_length=1, max_length=8)


class Assessment(BaseModel):
    score: int = Field(ge=0, le=100)
    evidence: str = Field(default="", max_length=360)
    feedback: Label


class EssayReview(BaseModel):
    assessments: list[Assessment] = Field(min_length=1, max_length=8)
    summary: str = Field(default="", max_length=1200)


class EssayDraft(EssayBrief, Rubric):
    article: str = Field(default="", max_length=18000)
    fileName: str = Field(default="", max_length=255)
    review: EssayReview | None = None
    confirmed: bool = False


def validate_rubric(criteria: list[Criterion], score: int):
    if sum(item.maxScore for item in criteria) != score:
        raise HTTPException(422, "量表的分项满分之和必须等于作文总分")
    if len({item.name for item in criteria}) != len(criteria):
        raise HTTPException(422, "量表的评分项名称需要各不相同")


def validate_review(draft: EssayDraft, *, generated: bool = False):
    if draft.review is None:
        if draft.confirmed:
            raise HTTPException(422, "请先生成评阅结果")
        return
    if not draft.article.strip() or len(draft.review.assessments) != len(draft.criteria):
        raise HTTPException(422, "评阅需要作文原文及每个量表项的分数")
    for criterion, assessment in zip(draft.criteria, draft.review.assessments):
        if assessment.score > criterion.maxScore:
            raise HTTPException(422, f"{criterion.name}的得分不能超过 {criterion.maxScore} 分")
        if assessment.evidence and assessment.evidence not in draft.article:
            if not generated:
                raise HTTPException(422, f"{criterion.name}的引用需要与原文一致")
            # 只保留可在原文定位的摘录，老师可以重新补选。
            assessment.evidence = ""


def review_markdown(draft: EssayDraft) -> str:
    if draft.review is None:
        return "## 评分量表\n\n" + "\n\n".join(
            f"### {item.name}（{item.maxScore} 分）\n{item.standard}" for item in draft.criteria
        )
    assessments = draft.review.assessments
    total = sum(item.score for item in assessments)
    status = "教师定稿" if draft.confirmed else "待教师复核"
    parts = [f"## {status}\n\n总分 {total} / {draft.score}", draft.review.summary]
    for criterion, item in zip(draft.criteria, assessments):
        evidence = f"\n\n原文摘录：{item.evidence}" if item.evidence else ""
        parts.append(f"### {criterion.name}（{item.score} / {criterion.maxScore}）\n{item.feedback}{evidence}")
    return "\n\n".join(part for part in parts if part)


def essay_document(data: dict) -> dict:
    try:
        draft = EssayDraft.model_validate(data)
    except ValidationError as exc:
        raise HTTPException(422, "请补齐作文题目、量表和分项反馈") from exc
    validate_rubric(draft.criteria, draft.score)
    validate_review(draft)
    return {"data": draft.model_dump(), "content": review_markdown(draft)}


async def make_rubric(data: dict) -> dict:
    try:
        brief = EssayBrief.model_validate(data)
    except ValidationError as exc:
        raise HTTPException(422, "请填写作文题目和 3 至 100 分的总分") from exc
    if MODE == "demo":
        content, structure = brief.score * 4 // 10 or 1, brief.score * 3 // 10 or 1
        rubric = Rubric(criteria=[
            Criterion(name="内容与立意", maxScore=content,
                      standard="切合题意且细节支撑主题得高档。能围绕题目叙述但材料笼统得中档。偏离主题或内容缺失得低档。"),
            Criterion(name="篇章结构", maxScore=structure,
                      standard="层次清楚、衔接自然得高档。主线清楚但转折突兀得中档。段落关系难以辨识得低档。"),
            Criterion(name="语言表达", maxScore=brief.score - content - structure,
                      standard="语言准确且有具体描写得高档。语意通顺但表达单一得中档。多处表达影响理解得低档。"),
        ])
    else:
        rubric = await generate_json(brief.model_dump(), (
            "根据学生年级、作文题目和要求制定教师可编辑的分析性量表。依据题目列出 2 至 5 个独立评分项。"
            "每项给整数满分和可观察的高、中、低档标准，分项满分之和必须等于 score。"
        ), Rubric)
    validate_rubric(rubric.criteria, brief.score)
    return {**rubric.model_dump(), "mode": MODE}


async def assess_essay(data: dict) -> dict:
    try:
        draft = EssayDraft.model_validate(data)
    except ValidationError as exc:
        raise HTTPException(422, "请补齐作文题目、原文和评分量表") from exc
    if not draft.article.strip():
        raise HTTPException(422, "请填写或导入作文原文")
    validate_rubric(draft.criteria, draft.score)
    if MODE == "demo":
        review = EssayReview(
            summary="离线示例。请老师依据量表复核分数和评语。",
            assessments=[Assessment(score=item.maxScore * 4 // 5, evidence=draft.article.strip()[:55],
                                    feedback=f"对照「{item.name}」的评分档位，说明这段文字达到的要求和可修改之处。")
                         for item in draft.criteria],
        )
    else:
        review = await generate_json(draft.model_dump(exclude={"review", "confirmed", "fileName"}), (
            "按教师量表逐项评阅作文。assessments 顺序与 criteria 一致，整数分数在 0 和该项满分之间。"
            "每项写一条具体的改进建议或可保留的优点。evidence 原样复制支持判断的短句，无法引用时留空。"
            "summary 总结优点和下一步修改任务。"
        ), EssayReview)
    draft.review = review
    draft.confirmed = False
    validate_review(draft, generated=True)
    return {"review": review, "content": review_markdown(draft), "mode": MODE}
