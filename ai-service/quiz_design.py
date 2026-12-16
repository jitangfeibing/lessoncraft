from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field, StringConstraints, ValidationError

from model_api import DEEPSEEK_FLASH, MODE
from quiz_validators import (CHOICES, TYPES, LongText, Question, QuestionType, Text, new_question,
                             question_fingerprint, review_question, valid_assets, validate_counts, validate_questions)
from quiz_variant_agent import run_variant_agent, with_review
from quiz_variant_skill import load_variant_skill
from structured_ai import generate_json
from teaching_knowledge import KnowledgeContext, KnowledgeDocument, KnowledgeTurn, MaterialQuery


SAMPLE_TITLE = "圆的周长与面积"


class QuizBrief(BaseModel):
    subject: str = Field(default="", max_length=40)
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    grade: str = Field(default="", max_length=30)
    difficulty: Literal["基础", "进阶", "挑战"] = "基础"
    notes: str = Field(default="", max_length=2000)
    material: str = Field(default="", max_length=18000)
    counts: dict[QuestionType, Annotated[int, Field(ge=0, le=20)]]
    scores: dict[QuestionType, Annotated[int, Field(gt=0, le=1000)]] = Field(default_factory=dict)
    referenceLibrary: dict | None = None


class QuizSet(BaseModel):
    questions: list[Question] = Field(min_length=1, max_length=20)


class QuizDraft(QuizBrief, QuizSet):
    pass


class Revision(BaseModel):
    operation: Literal["regenerate", "variant"]
    question: Question
    instruction: str = Field(default="", max_length=600)


class Explanation(BaseModel):
    explanation: LongText
    knowledgePoints: list[Text] = Field(min_length=1, max_length=3)


class PartExplanations(BaseModel):
    explanations: list[LongText] = Field(min_length=1, max_length=100)
    knowledgePoints: list[Text] = Field(min_length=1, max_length=3)


class BankQuestion(Question):
    # 缺解析的题库题可用于补全，旧草稿仍要求解析非空。
    explanation: str = Field(default="", max_length=18000)


async def generate_variant(question, instruction="", mode="variant"):
    return await run_variant_agent(question, instruction, mode)


async def fill_gap_questions(subject, grade, knowledge_points, question_type, count, difficulty, score,
                             sample_questions, notes=""):
    validate_counts({question_type: count})
    if question_type not in TYPES or score <= 0:
        raise HTTPException(422, "题型或分值无效")
    if MODE == "demo":
        return []
    candidates = [q.model_dump() if isinstance(q, Question) else q for q in sample_questions]
    samples = [q for q in candidates if q.get("type") == question_type and (
        not knowledge_points or set(knowledge_points).intersection(q.get("knowledgePoints", [])))][:3]
    metadata = dict(subject=subject, grade=grade, score=score, difficulty=difficulty)
    context = dict(metadata, knowledgePoints=knowledge_points, type=question_type, count=count,
                   sampleQuestions=samples, notes=notes)
    guide = load_variant_skill(subject) + "\n按 count 精确补题，每题标出命中的知识点原名。仅出无需配图的题，不使用绘图和计算工具。"

    async def generate(feedback):
        batch = await generate_json(context, guide + feedback, QuizSet, web_search=DEEPSEEK_FLASH)
        if len(batch.questions) != count or any(item.type != question_type for item in batch.questions):
            raise ValueError("题目数量与各题型设置不一致")
        seen = {question_fingerprint(q) for q in samples}
        questions = []
        for item in batch.questions:
            q = new_question(item, metadata)
            if q["fingerprint"] in seen:
                raise ValueError("不能重复母题或同批题目")
            if knowledge_points and not set(knowledge_points).intersection(item.knowledgePoints):
                raise ValueError("知识点应命中指定列表")
            seen.add(q["fingerprint"])
            questions.append(q)
        return questions

    return await with_review(generate)


async def enrich_question_explanation(question):
    original = question.model_dump() if isinstance(question, Question) else question
    if MODE == "demo":
        return original.copy()
    guide = load_variant_skill(original.get("subject", "")) + "\n仅补解析与知识点，锁定原题和答案，不新增配图。"
    composite = original["type"] == "composite"
    if composite:
        guide += "按小题顺序逐条返回 explanations，每问一条，已有解析照录。"

    async def generate(feedback):
        result = await generate_json({"question": original}, guide + feedback,
                                     PartExplanations if composite else Explanation, web_search=DEEPSEEK_FLASH)
        enriched = {**original, "knowledgePoints": result.knowledgePoints, "needsExplanation": False}
        if composite:
            parts = original["subQuestions"]
            if len(result.explanations) != len(parts):
                raise ValueError("小题解析数量与设问不一致")
            enriched["subQuestions"] = [
                dict(part, explanation=part.get("explanation") or analysis)
                for part, analysis in zip(parts, result.explanations)
            ]
        else:
            enriched["explanation"] = result.explanation
        item = Question.model_validate(enriched)
        review_question(item)
        enriched["explanation"] = item.explanation
        if "subQuestions" in enriched:
            enriched["subQuestions"] = item.subQuestions
        for key in ("images", "explanationImages"):
            if key in enriched:
                enriched[key] = valid_assets(enriched[key])
        return enriched

    return await with_review(generate)


def quiz_document(data: dict) -> dict:
    try:
        draft = QuizDraft.model_validate(data)
    except ValidationError as exc:
        raise HTTPException(422, "请填写完整的题干、答案和解析") from exc
    validate_questions(draft.questions, draft.counts)
    questions, solutions = [], []
    for index, item in enumerate(draft.questions, 1):
        title = f"{index}. {TYPES[item.type]}"
        options = "\n".join(f"{label}. {option}" for label, option in zip(CHOICES, item.options))
        questions.append(f"### {title}\n{item.stem}" + ("\n" + options if options else ""))
        if item.type == "composite":
            solution = f"### {title}"
            for part in item.subQuestions:
                label = f"（{part['no']}）"
                questions.append(f"{label}（{part['score']} 分）{part['stem']}")
                questions.extend(f"{key}. {option}" for key, option in zip(CHOICES, part["options"]))
                solution += f"\n{label}【答案】{'、'.join(part['answers'])}\n【解析】{part['explanation']}"
        elif item.type == "essay":
            solution = f"### {title}\n【审题与解析】{item.explanation}\n【参考范文】{'、'.join(item.answers)}"
        else:
            solution = f"### {title}\n答案：{'、'.join(item.answers)}\n解析：{item.explanation}"
        if item.source:
            solution += "\n依据：" + item.source
        solutions.append(solution)
    student = "\n\n".join(questions)
    return {"content": student + "\n\n## 参考答案与解析\n\n" + "\n\n".join(solutions),
            "studentContent": student, "data": draft.model_dump()}


def sample_item(kind: QuestionType, radius: int) -> Question:
    r = radius
    circumference, area = f"{2 * 3.14 * r:.2f}", f"{3.14 * r ** 2:.2f}"
    context = f"一个圆形花坛的半径是 {r} m，取 π=3.14。"
    reasoning = f"周长 $C=2\\pi r={circumference}$ m，面积 $S=\\pi r^2={area}$ m²。注意单位不同。"
    if kind == "composite":
        parts = [dict(no=i, type="blank", stem=f"求{label}。", answers=[answer], explanation=reasoning, score=3)
                 for i, (label, answer) in enumerate([("周长", circumference), ("面积", area)], 1)]
        return Question(type=kind, stem=context, subQuestions=parts, score=6)
    if kind == "essay":
        return Question(type=kind, stem=context + "写一段花坛设计说明，介绍围栏和草皮用量。",
                        answers=[f"花坛沿外缘铺设围栏约 {circumference} 米，内部需铺草皮约 {area} 平方米。"],
                        explanation=reasoning)
    if kind == "single":
        return Question(type=kind, stem=context + "绕花坛边缘一周的长度是多少？",
                        options=[f"{circumference} m", f"{3.14*r:.2f} m", f"{2*r} m", f"{2*float(circumference):.2f} m"],
                        answers=["A"], explanation=reasoning)
    if kind == "multiple":
        return Question(type=kind, stem=context + "以下哪些说法正确？",
                        options=[f"直径为 {2*r} m", f"周长为 {circumference} m", f"面积为 {area} m", f"直径等于 {r} m"],
                        answers=["A", "B"], explanation=reasoning)
    if kind == "judge":
        return Question(type=kind, stem=context + f"这个花坛的面积为 {area} m。",
                        answers=["错误"], explanation=reasoning)
    if kind == "blank":
        return Question(type=kind, stem=context + "花坛面积是 ____ m²。",
                        answers=[area], explanation=reasoning)
    return Question(type=kind, stem=context + "铺设花坛边缘和整块花坛分别需要测算什么？写出算式并注明单位。",
                    answers=[f"边缘 {circumference} m，内部 {area} m²"], explanation=reasoning)


async def generate_quiz(data: dict, documents: list[KnowledgeDocument] | None) -> dict:
    try:
        brief = QuizBrief.model_validate(data)
        revision = Revision.model_validate(data["revision"]) if "revision" in data else None
    except ValidationError as exc:
        raise HTTPException(422, "请填写出题主题、题型数量和有效的修订要求") from exc
    counts = validate_counts(brief.counts)
    if revision is not None:
        counts = {revision.question.type: 1}
    references = []
    if documents is not None:
        result = KnowledgeTurn(documents, KnowledgeContext()).search(MaterialQuery(query=(brief.title + " " + brief.notes)[:500]))
        references = result.get("references", [])
        if not references and not brief.material.strip():
            raise HTTPException(422, "所选资料中没有匹配片段，请核对主题或选用其他资料")
    if MODE == "demo":
        if brief.title != SAMPLE_TITLE:
            raise HTTPException(422, "当前为离线模式，请使用「圆的周长与面积」示例")
        questions = [sample_item(kind, 3 + index) for index, kind in enumerate(
            kind for kind in TYPES for _ in range(counts.get(kind, 0))
        )]
        if revision is not None:
            question = revision.question
            questions = [sample_item(question.type, 11 if "11 m" not in question.stem else 17)]
    else:
        context = brief.model_dump(exclude={"referenceLibrary"})
        context.update(counts=counts, typeNames=TYPES, references=references)
        if revision is not None:
            context["revision"] = revision.model_dump()
        generated = await generate_json(context, load_variant_skill(brief.subject) + (
            "\n本次不调用绘图和计算工具。按 counts 精确出题，type 使用 counts 中的键，每题按 scores 中对应的分值赋分。贴合本次年级、难度、主题和教师材料。"
            "单选和多选用 options 依次写选项文本，answers 用 A 到 F 标号。判断题 answers 只有正确或错误。"
            "其他题 options 为空，answers 写预期填空或作答。解析说明推导和常见错误。"
            "source 可以填资料原句，必须能逐字在 material 或 references.text 中找到。没有资料就留空。"
            "regenerate 重出这一题，variant 保留考点和题型，改变情境或数据。"
        ), QuizSet, web_search=DEEPSEEK_FLASH and not references and not brief.material)
        questions = generated.questions
        sources = [brief.material, *(reference["text"] for reference in references)]
        for item in questions:
            if item.type in brief.scores:
                item.score = brief.scores[item.type]
            if item.source and not any(item.source in source for source in sources):
                item.source = ""
    validate_questions(questions, counts)
    if revision is not None:
        return {"question": questions[0], "mode": MODE}
    return {"questions": questions, "mode": MODE}
