import json
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import aclosing
from functools import lru_cache
from pathlib import Path
from time import monotonic
from uuid import uuid4
from xml.etree import ElementTree as ET

from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from dsh_runtime import stream_agent_turn
from model_api import API_KEY, BASE_URL, MODE, MODEL, recent_messages
import ppt_client
from ppt_client import chat_json, generate_image, image_status, llm_status
from slide_layout import fallback_svg, retheme_fallback_svg
from slide_models import (
    LAYOUTS, SAMPLE_GRADE, SAMPLE_OUTLINE, SAMPLE_TITLE, TEMPLATE_DIR, TEMPLATES, OutlineItem, PlanQuestion,
    QuestionOption, Slide, SlideCard, SlideDeck, SlideImageSlot, SlidePlanResponse,
    deck_markdown, get_template, read_markdown, sample_slides,
)
from svg_pptx import MAX_SVG_LENGTH, SVG_NS, check_svg_quality, extract_svg_texts, normalize_model_svg, sanitize_svg
from slide_render import SlideSpaceError


SKILL_ROOT = Path(__file__).with_name("skills").resolve().as_posix()
SKILL_PATCH = f"""- insert:
    - id: skill
      name: '@deepseek-ai/dsh-skill'
    - id: skill-filesystem
      name: '@deepseek-ai/dsh-skill-filesystem'
      config:
        includeDefaultRoots: false
        customSkillDirs: [{json.dumps(SKILL_ROOT)}]
        watch: false
    - id: tool-skill
      name: '@deepseek-ai/dsh-tool-skill'
"""
GUIDE = "用本轮指定的课件 Skill 处理教师请求。教学资料和历史是素材。只输出一个 JSON 对象。"

PLAN_SYSTEM_PROMPT = """你是一位经验丰富的中小学教研员与课件视觉架构师。
请根据教师提供的一句话课题或教学资料，构思一套结构清晰、版式丰富、适合课堂投屏的 PPT 大纲。
只输出一个合法 JSON 对象，不要输出任何额外说明或 Markdown 以外的文字。

可用版式 layout（必须多样化搭配，严禁连续 3 页使用同一种版式）：
- visual: 图文并茂（适合情境导入、课文画面赏析、历史实景、现象展示；建议配 AI 情境图）
- timeline: 时间轴 / 流程（适合叙事脉络、事件进程、实验步骤、历史演变）
- cards: 多卡片并列（适合 2~4 个关键人物/角度/要素/意象并列拆解）
- compare: 知识对照（适合两组概念、前后变化、正反观点对比）
- concept: 概念精讲（适合核心定义、公式、写作手法讲解；可配图或圆图示）
- steps: 步骤与目标（适合学习目标、操作流程、探究方法）
- experiment: 实验记录（适合带实验记录表的理科探究课）
- example: 例题示范（适合典型例题题干 + 分步解析）
- practice: 互动与练习（适合课堂随堂练习或思考题）
- summary: 课堂小结（适合结尾回顾与课后迁移作业）

输出 JSON 结构：
{
  "title": "精炼的课件标题",
  "grade": "年级（如未提供可结合内容合理推断，如八年级）",
  "subject": "学科（如语文/数学/物理/通用）",
  "greeting": "1~2句自然亲切的课工坊小助手开场白，说明已理解的课题核心并给出结构建议",
  "outline": [
    {
      "title": "本页标题（18字以内）",
      "role": "导入|目标|讲解|活动|例题|练习|小结",
      "layout": "上述10种之一",
      "summary": "这一页的教学意图与核心内容概述（30字以内）",
      "keyPoints": ["要点1", "要点2", "要点3"],
      "visualKind": "ai_image|diagram_circle|none",
      "visualHint": "若为 ai_image，简述适合画什么画面（如：航母甲板上战斗机迎风着舰的写实教学插画）；否则留空",
      "interactionHint": "课堂提问或学生活动建议（如无则留空）"
    }
  ]
}
"""

DECK_SYSTEM_PROMPT = """你是「课工坊」智能课件制作专家，请严格按照教师已经确认的大纲和教学偏好生成完整的逐页课件 JSON。
只输出一个合法 JSON 对象：{"slides": [...]}。

核心要求：
1. 严格保留大纲每一页的顺序、标题（title）、教学环节（role）和版式（layout）。
2. 根据教师偏好落实内容风格：
   - textStrategy == "preserve"：忠实保留参考资料中的原文关键句、时间、数据、人物动作描写及出处（source）。
   - textStrategy == "enrich"：在保持事实准确前提下，补充生动课堂过渡、案例解释与易错点。
   - textStrategy == "concise"：高度提炼关键词，每条要点控制在 18 个汉字以内，适合大屏投影。
3. 各版式字段规范（每页都要简洁清晰、不堆砌长段落）：
   - focus：核心句/题干/主题导语（1~2 句精炼表述）。
   - points：要点列表（2~4 条，每条简练）。
   - tasks：辅助任务、讨论要求或对比右侧内容（0~4 条）。
   - labels：仅 compare 版式填写，长度为 2，如 ["左侧维度", "右侧维度"]。
   - cards：当 layout 为 "timeline" 或 "cards" 时**必填** 2~4 张卡片：[{"heading": "短标题", "body": "35字以内说明"}]。
   - table：仅 experiment 版式需要记录表时填写 {"headers": [...], "rows": [[...]]}。
   - visualKind：若大纲建议配图或 layout == "visual"，设为 "ai_image"，并填写**英文或中英结合**的 `imagePrompt`（描述具体教学场景/物体/构图，**严禁要求图内出现文字**）和简短中文 `imageCaption`；讲圆的直径半径时可设 `diagram: "circle"` 与 `visualKind: "diagram_circle"`。
   - interaction：1 句具体可落地的课堂提问或互动指令（尤其是 interactionLevel 为 active 时每 2~3 页就应设计互动）。
   - source：标明资料来源或课文段落，如无则留空。
   - notes：教师讲稿或练习参考答案（1~3 句实用提示）。
"""

REVISE_SYSTEM_PROMPT = """你是「课工坊」PPT 单页精修专家。请根据教师要求优化指定的这一页幻灯片，同时保留核心教学事实与已有出处。
只输出一个合法 JSON 对象：{"slides": [优化后的单页对象], "reason": "用1句话向老师说明本次改动"}。
注意：
- 如果老师要求改成「时间轴」或「多卡片」，同步切换 layout 为 "timeline" 或 "cards" 并填充 2~4 个 cards。
- 如果老师要求「增加互动」，请填写具体有趣的 interaction 字段并调整提问要点。
- 如果老师没有要求更换配图且原页已有 imageAsset，请原样保留 imageAsset 和 visualKind。"""


class SlideRevision(BaseModel):
    slide: Slide
    instruction: str = Field(min_length=1, max_length=1000)
    previousTitle: str = ""
    nextTitle: str = ""


def _build_questions(has_source: bool, prefs: dict | None = None) -> list[PlanQuestion]:
    prefs = prefs or {}
    return [
        PlanQuestion(
            key="textStrategy",
            label="内容与原文处理方式",
            defaultValue=prefs.get("textStrategy") or ("preserve" if has_source else "enrich"),
            options=[
                QuestionOption(value="preserve", label="忠实保留原文", hint="保留资料/课文原句、时间数据与细节"),
                QuestionOption(value="enrich", label="适当扩写梳理", hint="提炼结构并补充衔接与课堂讲解"),
                QuestionOption(value="concise", label="精简投屏金句", hint="大字短句为主，突出课堂板书感"),
            ],
        ),
        PlanQuestion(
            key="interactionLevel",
            label="课堂互动提问安排",
            defaultValue=prefs.get("interactionLevel") or "active",
            options=[
                QuestionOption(value="active", label="启发提问 + 小组讨论", hint="关键页自动加入课堂互动条"),
                QuestionOption(value="practice", label="侧重随堂检验", hint="强化例题示范与课堂小练"),
                QuestionOption(value="light", label="精讲为主", hint="减少互动停顿，节奏更紧凑"),
            ],
        ),
        PlanQuestion(
            key="visualStyle",
            label="配图与图示风格",
            defaultValue=prefs.get("visualStyle") or ("ai_image" if image_status()["ready"] else "diagram"),
            options=[
                QuestionOption(value="ai_image", label="AI 情境配图 + 多版式", hint="自动为重点页生成无字教学插画"),
                QuestionOption(value="diagram", label="结构化版式为主", hint="侧重时间轴、多卡片与对比框"),
                QuestionOption(value="minimal", label="极简清爽排版", hint="少装饰强留白，突出文字层级"),
            ],
        ),
        PlanQuestion(
            key="pageCount",
            label="目标页数节奏",
            defaultValue=prefs.get("pageCount") or "standard",
            options=[
                QuestionOption(value="compact", label="精简 6 页", hint="适合微课或 15 分钟片段讲授"),
                QuestionOption(value="standard", label="标准 8 页", hint="完整覆盖新授课一课时"),
                QuestionOption(value="rich", label="详尽 10 页", hint="适合公开课、示范课深入展开"),
            ],
        ),
    ]


def _page_count_hint(code: str) -> str:
    return {"compact": "5 到 6 页", "rich": "9 到 11 页"}.get(code, "7 到 9 页")


def _fallback_outline(title: str, source_text: str) -> list[OutlineItem]:
    parsed = read_markdown(source_text) if source_text.strip() else []
    if len(parsed) >= 3:
        cycle = ["visual", "timeline", "cards", "concept", "compare", "practice", "summary"]
        items = []
        for idx, slide in enumerate(parsed[:8]):
            layout = "summary" if idx == len(parsed[:8]) - 1 else cycle[idx % (len(cycle) - 1)]
            items.append(
                OutlineItem(
                    title=slide.title,
                    role="导入" if idx == 0 else ("小结" if layout == "summary" else "讲解"),
                    layout=layout,
                    summary="、".join(slide.points[:2])[:240] or slide.title,
                    keyPoints=slide.points[:4] or [slide.title],
                    visualKind="ai_image" if layout == "visual" else "none",
                    visualHint=f"围绕「{slide.title}」的课堂教学场景插画" if layout == "visual" else "",
                    interactionHint="请同学结合材料谈谈最直观的发现" if idx % 2 == 1 else "",
                )
            )
        return items
    topic = title or "新课主题"
    return [
        OutlineItem(title=f"情境导入：{topic[:115]}", role="导入", layout="visual",
                    summary="通过真实情境引入本课核心问题", keyPoints=["观察情境画面", "提出本课思考问题"],
                    visualKind="ai_image", visualHint=f"与「{topic}」相关的写实课堂情境插画",
                    interactionHint="看到这幅画面，你最先注意到什么细节？"),
        OutlineItem(title="学习目标与脉络", role="目标", layout="steps",
                    summary="明确本节课的学习任务与推进顺序", keyPoints=["掌握核心概念", "理清关键脉络", "完成课堂迁移练习"]),
        OutlineItem(title="核心内容梳理", role="讲解", layout="timeline",
                    summary="按发展顺序分阶段拆解重点", keyPoints=["开端与背景", "核心推进过程", "关键转折与意义"],
                    interactionHint="找出过程推进中最关键的一个节点并说明理由"),
        OutlineItem(title="重难点多维剖析", role="讲解", layout="cards",
                    summary="从不同维度并列分析关键要点", keyPoints=["角度一：关键事实", "角度二：表达/原理", "角度三：深层价值"]),
        OutlineItem(title="辨析与对照", role="讲解", layout="compare",
                    summary="对比易混概念或不同表现手法", keyPoints=["特征一与适用条件", "特征二与典型差异"]),
        OutlineItem(title="课堂练习与迁移", role="练习", layout="practice",
                    summary="当堂完成一道基础迁移任务", keyPoints=["独立思考 3 分钟", "同桌互评关键依据"],
                    interactionHint="说说你的判断依据是什么？"),
        OutlineItem(title="课堂小结与延伸", role="小结", layout="summary",
                    summary="提炼本课核心结论并布置课后延伸", keyPoints=["回顾知识主线", "完成课后拓展观察"]),
    ]


async def plan_slides(data: dict) -> dict:
    prompt = str(data.get("prompt") or "").strip()
    source_text = str(data.get("sourceText") or data.get("outline") or "").strip()
    title = str(data.get("title") or "").strip()
    grade = str(data.get("grade") or "").strip()
    subject = str(data.get("subject") or "").strip()
    preferences = data.get("preferences") if isinstance(data.get("preferences"), dict) else {}
    custom_note = str(data.get("customInstruction") or "").strip()

    if not prompt and not source_text and not title:
        raise HTTPException(422, "请输入一句教学主题或先导入教学文档")

    inferred_title = title or (prompt[:32] if prompt else "教学课件")
    has_source = len(source_text) >= 40
    questions = _build_questions(has_source, preferences)
    llm_info = llm_status()

    if not llm_info["ready"]:
        outline = _fallback_outline(inferred_title, source_text)
        return SlidePlanResponse(
            title=inferred_title,
            grade=grade or "八年级",
            subject=subject or "通用",
            greeting="已为你整理出结构化课件大纲。你可以先确认偏好、微调每一页的内容与版式，再挑选喜欢的视觉主题。",
            questions=questions,
            outline=outline,
            mode="demo",
            llmModel="离线演示",
        ).model_dump()

    user_payload = {
        "teacherPrompt": prompt,
        "titleHint": title,
        "grade": grade,
        "subject": subject,
        "targetPages": _page_count_hint(preferences.get("pageCount", "standard")),
        "preferences": preferences,
        "customInstruction": custom_note,
        "sourceText": source_text[:12000],
    }
    raw = await run_in_threadpool(
        chat_json,
        PLAN_SYSTEM_PROMPT,
        json.dumps(user_payload, ensure_ascii=False),
        temperature=0.4,
        max_tokens=4096,
        timeout=90,
        stage="outline.plan",
    )
    raw_outline = raw.get("outline") or []
    outline_items = []
    for item in raw_outline[:16]:
        if isinstance(item, dict):
            item.setdefault("id", uuid4().hex[:12])
            if item.get("layout") not in LAYOUTS:
                item["layout"] = "concept"
            outline_items.append(OutlineItem.model_validate(item))
    if not outline_items:
        outline_items = _fallback_outline(inferred_title, source_text)

    resp = SlidePlanResponse(
        title=str(raw.get("title") or inferred_title)[:120],
        grade=str(raw.get("grade") or grade)[:40],
        subject=str(raw.get("subject") or subject)[:40],
        greeting=str(raw.get("greeting") or "我已梳理好教学主线并标注了互动与配图建议，请先确认偏好与大纲。")[:500],
        questions=questions,
        outline=outline_items,
        mode="model",
        llmModel=llm_info["model"],
    )
    return resp.model_dump()


def _attach_ai_images(slides: list[Slide], max_images: int = 4) -> list[str]:
    warnings: list[str] = []
    targets = [
        (index, page) for index, page in enumerate(slides)
        if not page.imageAsset and (page.visualKind == "ai_image" or page.layout == "visual")
    ][:max_images]
    if not targets:
        return warnings

    def _task(index: int, page: Slide):
        prompt = page.imagePrompt.strip() or f"{page.title}，{page.focus}".strip("，")
        return generate_image(prompt, slot="SLOT_1", page_index=index)

    with ThreadPoolExecutor(max_workers=min(4, len(targets))) as pool:
        futures = [(index, page, pool.submit(_task, index, page)) for index, page in targets]
        for index, page, fut in futures:
            try:
                page.imageAsset = fut.result()
                page.visualKind = "ai_image"
            except Exception as exc:
                reason = ppt_client.relay_error(exc)
                ppt_client.log_generation("image.fallback", model=image_status()["model"], slot="SLOT_1",
                                          page_index=index, error=reason)
                warnings.append(f"第 {index + 1} 张正文页配图未生成（{reason}）。")
    return warnings


async def generate_deck(data: dict) -> dict:
    title = str(data.get("title") or "教学课件").strip()[:120]
    grade = str(data.get("grade") or "").strip()
    subject = str(data.get("subject") or "").strip()
    source_text = str(data.get("sourceText") or data.get("outlineText") or "").strip()
    template = get_template(data.get("template"))
    preferences = data.get("preferences") if isinstance(data.get("preferences"), dict) else {}
    outline = data.get("outline") if isinstance(data.get("outline"), list) else []

    llm_info = llm_status()
    img_info = image_status()
    warnings: list[str] = []

    if not llm_info["ready"]:
        slides = []
        for idx, item in enumerate(outline[:20]):
            layout = item.get("layout") if item.get("layout") in LAYOUTS else "concept"
            points = list(item.get("keyPoints") or [])[:4]
            cards = [SlideCard(heading=f"阶段 {i + 1}", body=p) for i, p in enumerate(points[:4])] if layout in {"timeline", "cards"} else []
            slides.append(
                Slide(
                    id=uuid4().hex,
                    title=str(item.get("title") or f"第 {idx + 1} 页"),
                    role=item.get("role") or "讲解",
                    layout=layout,
                    focus=str(item.get("summary") or ""),
                    points=points,
                    cards=cards,
                    interaction=str(item.get("interactionHint") or ""),
                    visualKind=item.get("visualKind") or "none",
                    imagePrompt=str(item.get("visualHint") or ""),
                )
            )
        if not slides:
            slides = sample_slides()
        return {
            "slides": [s.model_dump() for s in slides],
            "content": deck_markdown(slides),
            "mode": "demo",
            "llmModel": "离线演示",
            "imageModel": "",
            "warnings": ["未配置 PPT 中转站模型，已使用结构化演示结果"],
        }

    payload = {
        "title": title,
        "grade": grade,
        "subject": subject,
        "template": {"name": template["name"], "plan": template["visualMotif"]},
        "preferences": preferences,
        "confirmedOutline": outline,
        "sourceText": source_text[:14000],
    }
    raw = await run_in_threadpool(
        chat_json,
        DECK_SYSTEM_PROMPT,
        json.dumps(payload, ensure_ascii=False),
        temperature=0.35,
        max_tokens=8192,
        timeout=140,
        stage="deck.legacy",
    )
    deck = SlideDeck.model_validate({"slides": raw.get("slides") or []})
    slides: list[Slide] = []
    for idx, page in enumerate(deck.slides):
        outline_item = outline[idx] if idx < len(outline) and isinstance(outline[idx], dict) else {}
        updates = {"id": uuid4().hex}
        if page.layout is None:
            updates["layout"] = outline_item.get("layout") if outline_item.get("layout") in LAYOUTS else "concept"
        if page.visualKind == "none" and outline_item.get("visualKind") in {"ai_image", "diagram_circle"}:
            updates["visualKind"] = outline_item["visualKind"]
        if not page.imagePrompt and outline_item.get("visualHint"):
            updates["imagePrompt"] = str(outline_item["visualHint"])[:600]
        slides.append(page.model_copy(update=updates))

    visual_style = preferences.get("visualStyle", "ai_image")
    if visual_style == "ai_image" and img_info["ready"]:
        warnings = await run_in_threadpool(_attach_ai_images, slides, 4)

    return {
        "slides": [s.model_dump() for s in slides],
        "content": deck_markdown(slides),
        "mode": "model",
        "llmModel": llm_info["model"],
        "imageModel": img_info["model"] if img_info["ready"] else "",
        "warnings": warnings,
    }


async def revise_slide_v2(data: dict) -> dict:
    try:
        revision = SlideRevision.model_validate(data.get("revision") or data)
    except ValidationError as exc:
        raise HTTPException(422, "请提供有效的原页和修订要求") from exc

    llm_info = llm_status()
    if not llm_info["ready"]:
        # 回退到原有 DSH 逻辑（当未配置 PPT 中转站时）
        if MODE == "demo":
            raise HTTPException(503, "配置 PPT 中转站或 DeepSeek 后可生成单页 AI 优化建议")
        template = get_template(data.get("template"))
        context = {
            "title": str(data.get("title") or "教学课件"),
            "grade": data.get("grade"),
            "outline": str(data.get("outline") or ""),
            "template": {"name": template["name"], "plan": template["visualMotif"]},
            "layouts": LAYOUTS,
        }
        return await revise_slide(context, revision.model_dump())

    payload = {
        "courseTitle": str(data.get("title") or "教学课件"),
        "grade": str(data.get("grade") or ""),
        "previousTitle": revision.previousTitle,
        "nextTitle": revision.nextTitle,
        "instruction": revision.instruction,
        "currentSlide": revision.slide.model_dump(),
        "sourceText": str(data.get("sourceText") or data.get("outline") or "")[:5000],
    }
    raw = await run_in_threadpool(
        chat_json,
        REVISE_SYSTEM_PROMPT,
        json.dumps(payload, ensure_ascii=False),
        temperature=0.35,
        max_tokens=4096,
        timeout=90,
        stage="slide.revise",
    )
    deck = SlideDeck.model_validate({"slides": raw.get("slides") or [], "reason": raw.get("reason") or ""})
    if len(deck.slides) != 1:
        raise ValueError("单页优化应返回一张候选页")
    edits = deck.slides[0].model_dump(exclude_unset=True)
    merged = {**revision.slide.model_dump(), **edits, "id": revision.slide.id}
    if revision.slide.imageAsset and not edits.get("imageAsset"):
        merged["imageAsset"] = revision.slide.imageAsset
    page = Slide.model_validate(merged)
    return {"slide": page.model_dump(), "reason": deck.reason or "已按要求完成本页优化", "mode": "model", "llmModel": llm_info["model"]}


async def run_slide_skill(data: dict) -> SlideDeck:
    # 显式加载业务 Skill，避免让模型先发一轮请求来判断该用哪个技能。
    prompt = "/lessoncraft-ppt\n" + json.dumps(data, ensure_ascii=False)
    reply = stream_agent_turn(prompt, instructions=GUIDE, model=MODEL, base_url=BASE_URL,
                              api_key=API_KEY, tools_patch=SKILL_PATCH)
    async with aclosing(reply):
        content = "".join([delta async for delta in reply if delta is not None]).strip()
    if fenced := re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", content, re.S | re.I):
        content = fenced[1]
    deck = SlideDeck.model_validate_json(content)
    if any(page.layout is None for page in deck.slides):
        raise ValueError("课件 Skill 缺少页型")
    return deck


async def draft_slides(data: dict, history: list[dict]) -> dict:
    title = str(data.get("title") or data.get("prompt") or "教学课件")
    outline = str(data.get("outline") or "").strip()
    template = get_template(data.get("template"))
    context = {"title": title, "grade": data.get("grade"), "outline": outline,
               "template": {"name": template["name"], "plan": template["visualMotif"]}, "layouts": LAYOUTS}
    if data.get("revision") is not None:
        return await revise_slide(context, data["revision"])
    if MODE == "demo":
        slides = sample_slides() if title == SAMPLE_TITLE and outline == SAMPLE_OUTLINE else read_markdown(outline)
        if not slides:
            slides = [
                Slide(title=title[:120], role="目标", points=["结合生活实例，明确本节课要解决的问题。"]),
                Slide(title="小组探究", role="活动", points=["独立观察并提出猜想", "与同伴交流依据"],
                      tasks=["在记录表上写下发现与证据"]),
                Slide(title="课堂练习", role="练习", points=["独立完成一道基础题", "说明解题方法"]),
            ]
    else:
        deck = await run_slide_skill({**context, "history": recent_messages(history)})
        slides = [page.model_copy(update={"id": uuid4().hex}) for page in deck.slides]
    return {"slides": slides, "content": deck_markdown(slides), "mode": MODE}


async def revise_slide(context: dict, data: dict) -> dict:
    if MODE == "demo":
        raise HTTPException(503, "配置 DeepSeek 后可以生成单页修订建议")
    try:
        revision = SlideRevision.model_validate(data)
    except ValidationError as exc:
        raise HTTPException(422, "请提供有效的原页和修订要求") from exc
    proposed = await run_slide_skill({**context, "revision": revision.model_dump()})
    if len(proposed.slides) != 1:
        raise ValueError("课件 Skill 应返回一张候选页")
    edits = proposed.slides[0].model_dump(exclude_unset=True)
    page = Slide.model_validate({**revision.slide.model_dump(), **edits, "id": revision.slide.id})
    return {"slide": page, "reason": proposed.reason, "mode": MODE}


OUTLINE_CHAT_PROMPT = """你是课工坊课堂课件的教研策划。结合教师的近期对话、当前大纲和图文资料识别课题与年级。
沿教师的进度推进：收到素材就给可编辑的大纲；有大纲就按本轮指令调结构；大纲稳定时建议一套适合课堂的主题，
提示教师选定主题后生成，再通过对话精修。只有直接影响课堂安排的信息缺失时，才在给出初稿的同时问一个短问题。
只返回 JSON：reply、title、grade、outlineMarkdown、suggestedThemeId、quickReplies（3 或 4 个可直接发送的短建议）。
大纲首行用 # 课题，正文页用 ## 第N页：页名 [layout]，每页要点用 - 开头。按教师指定的页数和顺序。
layout 根据内容选择 visual、timeline、mindmap、infographic、cards、compare、concept、steps、experiment、example、practice、summary 等。
配图和互动有明确教学用途时分别用 > 配图：… 和 > 互动：…，避免给每一页加固定底部方框。
uploadedImages 按附加图片的顺序列出文件名和资源 ID。直接阅读图片里的教材文字、板书和图表，用于构思大纲。
教材和笔记照片通常只作为教学资料。教师要求展示或图解本身适合投屏时，才在相应页的配图提示中写明原图文件名。勿编造图像细节。
保留未要求修改的部分。主题 ID 从给定清单选择。快捷建议写成教师可以直接发出的下一步指令，
例如“把第 4 页改成观察任务”，或“保留大纲，推荐适合投屏的主题”。"""

STRATEGIST_PROMPT = """你是课件 Strategist。基于确认的大纲和主题统一整套课件的色彩、字体与视觉节奏。
采用 1280×720 画布，正文和标题离边至少 56 px。变化来自教学内容和阅读路径，禁止每页复制同一构图、强塞底部方框，
或用一张普通白色大卡包裹三个项目符号。
按给定索引分别规划封面和各正文页，保留页序、事实和教师用语。输出 JSON：
{"designSpec":{"palette":"统一配色说明","font":"Microsoft YaHei","margin":56,"rhythm":"构图与留白策略"},
"pages":[{"index":0,"layout":"cover","composition":"具体视觉构图、内容顺序和主次","notes":"教师备注"}],
"uploadedImagePlacements":[{"asset":"uploadedImages 中的 asset 值","pageIndex":1}],
"imageSlots":[{"slot":"SLOT_1","pageIndex":0,"prompt":"Detailed English scene and composition. No visible text.","caption":"简短中文图注（可空）","size":"1536x1024"}]}。
uploadedImages 与附加图片顺序对应。阅读图片上的文字和图表，结合 sourceText 与大纲落实教学内容。
仅在教师要求插入原图，或原图本身是适合课堂展示的插图、图解时，将其加入 uploadedImagePlacements。
教材整页、笔记和板书照片通常用作资料。没有合适原图时返回空数组。在尚未分配教师配图的页面安排生成图，插图总数通常 3 到 5 张。
生成图用全稿唯一槽 SLOT_1 到 SLOT_5，给出与主题画风一致的无字英文画面描述。
指出主体、教学场景、观看视角与留给文字的负空间。尺幅可选 1536x1024、1024x1536、1024x1024。"""

EXECUTOR_PROMPT = """你是课件 Executor。输出 JSON {"svg":"整页 SVG XML"}。svg 字段以
<svg viewBox="0 0 1280 720"> 开头，以 </svg> 结尾。分组 <g> 放在根元素内。
依照 designSpec、主题 styleGuide 和本页构图编排中国课堂可读的画面，文字从边缘留至少 56 px，保持字号层级。
优先使用贝塞尔曲线思维导图、杂志式跨栏、时间轴、开放节点、少量卡片等适合本页内容的组合。
图表标签为可编辑文字。课堂提问融入阅读顺序，禁止套用底部方框和一张普通白色大卡配三条项目符号。SVG 文字仅放本页教学内容。
构图指令只通过坐标和尺寸落实，禁止把「180px」「呼吸空间」「右侧留白区」「安全边距」等版式说明写入 <text> 或 <tspan>。
主标题与副标题之间至少留 24 px，空间不足就分行。徽标或胶囊标签的背景矩形至少比文字宽 28 px。
图注必须限制在图片宽度内，图注与邻近卡片保持至少 20 px 净距。长图注应缩短或在图宽内换行。
可用 svg、g、rect、circle、ellipse、line、polygon、polyline、path、text、tspan、image。
g 只允许 translate(x,y)，路径支持 M/L/H/V/C/S/Q/T/A/Z（含相对指令）。椭圆弧的两个标志各用 0 或 1。
使用显式属性设置颜色、线宽和字号，禁止 CSS、脚本、
foreignObject、滤镜、旋转、缩放、外链及内联位图。多行中文用 tspan 并逐行设置 x 和 y 或 dy，留足行距。
defs 可定义 linearGradient、圆角矩形 clipPath、连接器 marker。clipPath 同页坐标与 image 对齐。
新图片写成 <image data-slot="SLOT_1" href="ASSET:SLOT_1" x="…" y="…" width="…" height="…"/>，
只引用本页获准的槽位。教师上传与已有图片优先使用 ASSET:文件名。修复时用 defects 定位问题，保留其余教学内容、构图与指定图片。"""

EDIT_STRATEGIST_PROMPT = """你是课件修订 Strategist。结合教师原话、对话及现有页面定位调整范围并规划新构图。
current 只允许修改或删除 currentIndex、在其后插页，all 要规划所有剩余页面，auto 根据请求选目标页。
教师说的页码从 1 开始，封面计为第一页。所有输出索引从 0 开始，始终指向操作前的原页。
先修改保留的原页，再删除指定页，然后按 reorder 重排保留的原页，最后把插页放在各自的原页锚点后。
afterIndex 为 -1 表示置于最前。reorder 留空表示保持原顺序，提供时列出所有保留原页的索引各一次。
只有教师明确要求时才插页、删页或重排，至少保留一张原页。比如删第九页并给第七页增加要点，deleteIndices 为 [8]，pages 中用 index 6。
重设主题时全部重绘，保留原页内容与热改后的文字。多项要求可同时执行，例如全稿移除底部方框、各页构图有变化、
指定页做曲线思维导图、关键页增加无字配图。加要点时保留原要点，直接写出一条结合本页具体对象、术语或已有证据的教学内容，
例如补充可观察的细节、解释概念关系或给出可操作的任务。禁止「举一个例子说明本页要点」等套话，也不要虚构教材事实。
输出 JSON {"reply":"一句说明","designSpec":{},"deleteIndices":[],"insertPages":[{"afterIndex":0,
"title":"新页标题","layout":"concept","role":"讲解","points":["本页要点"],"composition":"新页构图"}],"reorder":[],
"pages":[{"index":0,"composition":"本页如何落实指令","removeImages":false,
"updates":{"layout":"mindmap","title":"只有明确改标题时才填","points":["完整要点，只有需要改内容时才填"]}}],
"imageSlots":[{"slot":"SLOT_1","pageIndex":0,"prompt":"Detailed English educational scene, text-free","caption":"","size":"1536x1024"}]}。
仅在需要新配图时分配至多 5 个唯一槽，若完全没有修改则返回空 pages。明确要求删除旧图时设置该页 removeImages=true。"""

LAYOUT_NAMES = {name: code for code, name in LAYOUTS.items()} | {
    "封面": "cover", "时间轴": "timeline", "图文": "visual", "对比": "compare",
}
PAGE_HEADER = re.compile(r"^##[ \t]+(?:第[ \t]*\d+[ \t]*页[ \t]*[：:][ \t]*)?(.+?)[ \t]*$", re.M)
LAYOUT_SUFFIX = re.compile(r"\s*[\[【]([^\]】]+)[\]】]\s*$")
SLOT_PATTERN = re.compile(r"SLOT_[1-5]")
LAYOUT_TEXT = re.compile(
    r"右侧留白区|呼吸空间|安全边距|\d+\s*px.*(?:留白|呼吸|边距)|(?:留白|呼吸|边距).*\d+\s*px",
    re.I,
)
IMAGE_SIZES = {"1536x1024", "1024x1536", "1024x1024"}
DESIGN_PATTERNS = (Path(SKILL_ROOT) / "lessoncraft-ppt" / "design-patterns.md").read_text(encoding="utf-8").strip()


@lru_cache(maxsize=5)
def _component(name):
    return " ".join((TEMPLATE_DIR / "components" / f"{name}.svg").read_text(encoding="utf-8").split())


def _design_prompt(base, template, layout=None):
    components = {
        "timeline": "timeline", "steps": "timeline", "mindmap": "mindmap", "compare": "compare",
        "experiment": "compare", "infographic": "bars",
    }
    names = [components.get(layout, "editorial")] if layout else ["timeline", "compare"]
    examples = []
    for name in names:
        svg = _component(name)
        for key, color in template["colors"].items():
            svg = svg.replace("{{" + key + "}}", f"#{color}")
        examples.append(svg)
    guide = json.dumps(template["styleGuide"], ensure_ascii=False)
    return (f"{base}\n\n当前主题：{template['name']}\nstyleGuide：{guide}\n\n{DESIGN_PATTERNS}\n\n"
            "以下完整 SVG 示例包含画布根元素，示范间距、阅读路径和主题颜色。保留画布规格，按本页重写构图与内容。\n"
            + "\n".join(examples))


def _text(value, limit=24000):
    return value.strip()[:limit] if isinstance(value, str) else ""


def _records(value):
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _uploaded_images(data):
    images = {}
    for item in _records(data.get("uploadedImages"))[:4]:
        asset = _text(item.get("asset"), 120)
        if not asset or asset in images:
            continue
        try:
            ppt_client.asset_path(asset)
        except (ValueError, FileNotFoundError):
            continue
        images[asset] = {"asset": asset, "name": _text(item.get("name"), 160), "caption": _text(item.get("caption"), 120)}
    return images


def _messages(data):
    return [
        {"role": item["role"], "content": _text(item.get("content"), 2000)}
        for item in _records(data.get("messages"))[-12:]
        if item.get("role") in ("user", "assistant") and _text(item.get("content"))
    ]


def _json_prompt(prompt, payload, deadline, *, limit, timeout, stage="outline", page_index=None, image_assets=None):
    seconds = min(timeout, int(deadline - monotonic()))
    if seconds <= 0:
        raise TimeoutError("已到达课件生成时限")
    return ppt_client.chat_json(prompt, json.dumps(payload, ensure_ascii=False),
                                temperature=0.35, max_tokens=limit, timeout=seconds,
                                stage=stage, page_index=page_index, image_assets=image_assets)


def _outline_heading(markdown):
    heading = re.search(r"^#[ \t]+(.+)$", markdown, flags=re.M)
    return _text(heading[1], 120) if heading else ""


def _outline_from_items(title, items):
    sections = [f"# {title}"]
    for index, item in enumerate(items, 1):
        lines = [f"## 第{index}页：{item.title} [{item.layout}]"]
        lines.extend(f"- {point}" for point in item.keyPoints or [item.summary] if point)
        if item.visualHint:
            lines.append(f"> 配图：{item.visualHint}")
        if item.interactionHint:
            lines.append(f"> 互动：{item.interactionHint}")
        sections.append("\n".join(lines))
    return "\n\n".join(sections)


def chat_outline(data: dict) -> dict:
    history = _messages(data)
    current = _text(data.get("currentOutline"))
    if isinstance(data.get("currentOutline"), dict):
        current = _text(data["currentOutline"].get("outlineMarkdown"))
    source = _text(data.get("sourceText"), 14000)
    source_name = _text(data.get("sourceName"), 160)
    uploaded = _uploaded_images(data)
    latest = next((item["content"] for item in reversed(history) if item["role"] == "user"), "")
    grade_match = re.search(r"(?:[一二三四五六七八九十1-9]年级|初[一二三]|高[一二三])", latest + "\n" + source)
    topic_match = re.search(r"《([^》]+)》", latest + "\n" + source)
    title = (_outline_heading(current) or _text(data.get("title"), 120)
             or (topic_match[1][:120] if topic_match else "")
             or _outline_heading(source) or source_name.rsplit(".", 1)[0][:120]
             or (latest.splitlines()[0][:48] if latest else "") or SAMPLE_TITLE)
    grade = _text(data.get("grade"), 40) or (grade_match[0] if grade_match else "")
    if title == SAMPLE_TITLE:
        grade = grade or SAMPLE_GRADE
    theme = get_template(data.get("themeId"))
    status = ppt_client.llm_status()
    quick = (["给导入页加一个观察任务", "把核心知识改成思维导图", "保留大纲，推荐适合投屏的主题"]
             if current else ["补充适用年级和学习目标", "给大纲加入一个课堂互动", "精简大纲，突出本课重点"])
    fallback = {
        "reply": "已整理课堂大纲。可以继续调整页序或互动，大纲满意后选一套主题生成。",
        "title": title, "grade": grade,
        "outlineMarkdown": current if PAGE_HEADER.search(current) else "",
        "suggestedThemeId": theme["id"], "quickReplies": quick,
        "mode": "demo", "llmModel": "",
    }
    if status["ready"]:
        payload = {
            "messages": history, "currentOutline": current, "sourceText": source,
            "sourceName": source_name, "themeId": theme["id"], "titleHint": title,
            "gradeHint": grade,
            "uploadedImages": list(uploaded.values()),
            "themes": [{key: t[key] for key in ("id", "name", "category", "description")} for t in TEMPLATES],
        }
        try:
            raw = _json_prompt(OUTLINE_CHAT_PROMPT, payload, monotonic() + 85, limit=4800, timeout=75,
                               image_assets=list(uploaded))
            markdown = _text(raw.get("outlineMarkdown"))
            if not PAGE_HEADER.search(markdown):
                raise ValueError("大纲缺少逐页标题")
            if not _outline_heading(markdown):
                markdown = f"# {_text(raw.get('title'), 120) or title}\n\n{markdown}"
            replies = raw.get("quickReplies")
            replies = [_text(item, 60) for item in replies if _text(item, 60)] if isinstance(replies, list) else []
            fallback.update({
                "mode": "model", "llmModel": status["model"],
                "reply": _text(raw.get("reply"), 500) or fallback["reply"],
                "title": _text(raw.get("title"), 120) or _outline_heading(markdown) or title,
                "grade": _text(raw.get("grade"), 40) or grade,
                "outlineMarkdown": markdown,
                "suggestedThemeId": get_template(raw.get("suggestedThemeId") or theme["id"])["id"],
                "quickReplies": replies[:4] if len(replies) >= 3 else quick,
            })
        except (RuntimeError, ValueError, TimeoutError) as exc:
            reason = ppt_client.relay_error(exc)
            ppt_client.log_generation("outline.fallback", model=status["model"], error=reason)
            fallback["reply"] = "大纲模型暂不可用，已提供可编辑的大纲。"
            fallback["warnings"] = [f"大纲模型未完成（{reason}）。"]
    if not fallback["outlineMarkdown"]:
        material = source or (SAMPLE_OUTLINE if title == SAMPLE_TITLE else "")
        fallback["outlineMarkdown"] = _outline_from_items(fallback["title"], _fallback_outline(title, material))
    elif not _outline_heading(fallback["outlineMarkdown"]):
        fallback["outlineMarkdown"] = f"# {fallback['title']}\n\n{fallback['outlineMarkdown']}"
    return fallback


def _layout_code(value):
    layout = _text(value, 48)
    return LAYOUT_NAMES.get(layout, layout.lower()) if layout else "concept"


def _outline_pages(markdown):
    pages = []
    headers = list(PAGE_HEADER.finditer(markdown))
    for index, heading in enumerate(headers[:30]):
        text = heading[1]
        suffix = LAYOUT_SUFFIX.search(text)
        layout = _layout_code(suffix[1]) if suffix else "concept"
        if index > 0 and layout == "cover":
            layout = "concept"
        title = text[:suffix.start()].strip() if suffix else text
        body = markdown[heading.end():headers[index + 1].start() if index + 1 < len(headers) else len(markdown)]
        points, interaction, image_prompt = [], "", ""
        for line in map(str.strip, body.splitlines()):
            if match := re.match(r"^>\s*配图\s*[：:]\s*(.+)$", line):
                image_prompt = _text(match[1], 600)
            elif match := re.match(r"^>\s*互动\s*[：:]\s*(.+)$", line):
                interaction = _text(match[1], 240)
            elif line and not line.startswith(">"):
                points.append(re.sub(r"^[-*+]\s+", "", line)[:400])
        pages.append(Slide(title=(title or "教学内容")[:120], layout=layout,
                           role="封面" if layout == "cover" else "讲解", points=points[:10],
                           interaction=interaction, imagePrompt=image_prompt))
    return pages


def _legacy_outline_pages(outline):
    pages = []
    for item in _records(outline)[:29]:
        points = item.get("keyPoints")
        pages.append(Slide(
            title=_text(item.get("title"), 120) or "教学内容",
            layout=_layout_code(item.get("layout")), role=_text(item.get("role"), 32) or "讲解",
            focus=_text(item.get("summary"), 300),
            points=[_text(point, 400) for point in points if _text(point, 400)][:10] if isinstance(points, list) else [],
            interaction=_text(item.get("interactionHint"), 240), imagePrompt=_text(item.get("visualHint"), 600),
        ))
    return pages


def _plans_by_index(raw, allowed):
    plans = {}
    for plan in _records(raw.get("pages")):
        index = plan.get("index")
        if type(index) is int and index in allowed:
            plans.setdefault(index, {key: value for key, value in plan.items() if key != "requiredPoints"})
    return plans


def _image_requests(raw, targets, *, exclude_pages=(), limit=5):
    slots = {}
    for item in _records(raw.get("imageSlots")):
        if len(slots) >= limit:
            break
        slot, index = _text(item.get("slot"), 10), item.get("pageIndex")
        prompt = _text(item.get("prompt"), 1400)
        if (not SLOT_PATTERN.fullmatch(slot) or slot in slots or type(index) is not int
                or index not in targets or index in exclude_pages or not prompt):
            continue
        if sum(owner == index for owner, _ in slots.values()) + len(targets[index].images) >= 5:
            continue
        used = {image.slot for image in targets[index].images} | slots.keys()
        if slot in used:
            slot = next((f"SLOT_{n}" for n in range(1, 6) if f"SLOT_{n}" not in used), "")
            if not slot:
                continue
        size = _text(item.get("size"), 16)
        slots[slot] = (index, SlideImageSlot(slot=slot, prompt=prompt, caption=_text(item.get("caption"), 120),
                                            size=size if size in IMAGE_SIZES else "1536x1024"))
    return slots


def _place_uploaded_images(pages, images, raw):
    placements = {}
    for item in _records(raw.get("uploadedImagePlacements")):
        asset, index = _text(item.get("asset"), 120), item.get("pageIndex")
        if asset in images and type(index) is int and index in pages:
            placements.setdefault(asset, index)
    for sequence, (asset, index) in enumerate(placements.items(), 1):
        image = images[asset]
        page = pages[index]
        slot = SlideImageSlot(slot=f"UPLOAD_{sequence}", asset=asset, caption=image["caption"] or image["name"][:120])
        pages[index] = page.model_copy(update={"images": [*page.images, slot], "visualKind": "upload"})
    return placements


def _fill_image_plan(slots, pages, indices, count):
    order = sorted(indices, key=lambda i: (not pages[i].imagePrompt, i != 0, pages[i].layout != "visual", i))
    if not order:
        return
    used = {index for index, _ in slots.values()}
    order = [index for index in order if index not in used] + [index for index in order if index in used]
    for sequence, index in enumerate(order * count):
        if len(slots) >= count:
            break
        page = pages[index]
        if sum(owner == index for owner, _ in slots.values()) + len(page.images) >= 5:
            continue
        used_slots = {image.slot for image in page.images} | slots.keys()
        slot = next((f"SLOT_{n}" for n in range(1, 6) if f"SLOT_{n}" not in used_slots), "")
        if not slot:
            continue
        detail = page.imagePrompt or f"Illustrate the observable concept or main subject of this lesson page: {page.title}"
        viewpoint = "Wide establishing composition" if sequence < len(order) else "Close-up on a concrete teaching detail"
        image = SlideImageSlot(slot=slot, prompt=f"{viewpoint}. {detail}. Single visual focus, no lettering.")
        slots[slot] = (index, image)


def _page_info(page, *, include_svg=False, index=None):
    info = page.model_dump(exclude={"svg", "illustration"}, exclude_defaults=True)
    if include_svg and page.svg.strip():
        try:
            info["visibleText"] = [item["text"] for item in extract_svg_texts(page.svg)]
        except ValueError:
            ppt_client.log_generation("svg.source_text", page_index=index, error="无法读取原页 SVG 文字")
    return info


def _design_spec(template, raw):
    provided = raw.get("designSpec")
    return {
        "strategy": provided if isinstance(provided, (dict, str)) else "",
        "colors": template["colors"], "font": "Microsoft YaHei", "margin": 56,
        "compositionRule": "根据教学节奏使用开放构图，只有适合的页才安排互动，禁止固定底部方框。",
    }


def _svg_images(root):
    return root.iter(f"{{{SVG_NS}}}image")


def _page_svg_issues(svg, page, required_points=()):
    issues = check_svg_quality(svg)
    if issues:
        return issues
    allowed = {f"ASSET:{value}" for image in page.images for value in (image.slot, image.asset) if value}
    if page.imageAsset:
        allowed.add(f"ASSET:{page.imageAsset}")
    root = ET.fromstring(sanitize_svg(svg))
    visible_text = ["".join(text.itertext()).strip() for text in root.iter(f"{{{SVG_NS}}}text")]
    if not any(visible_text):
        issues.append("没有可编辑的教学文字")
    if any(LAYOUT_TEXT.search(re.sub(r"\s+", " ", text)) for text in visible_text):
        issues.append("页面文字泄露版式说明")
    if required_points and not _includes_points(root, required_points):
        issues.append("新增要点未出现在页面上")
    images = list(_svg_images(root))
    hrefs = {image.get("href") for image in images}
    if hrefs - allowed:
        issues.append("用到了未经分配的图片资源")
    for image in page.images:
        if f"ASSET:{image.slot}" not in hrefs and f"ASSET:{image.asset}" not in hrefs:
            issues.append(f"缺少分配给本页的图片槽 {image.slot}")
    return issues


def _includes_points(root, points):
    visible = re.sub(r"\s+", "", "".join(
        "".join(text.itertext()) for text in root.iter(f"{{{SVG_NS}}}text")
    ))
    return all(re.sub(r"\s+", "", point) in visible for point in points)


SVG_ISSUE_REASONS = (
    "超出画布", "大面积重叠", "viewBox 必须是", "缺少有效止点", "禁止文档类型和实体声明",
    "超出单页大小限制", "SVG 格式错误", "根节点必须是 SVG", "页面元素过多", "嵌套过深",
    "图片只能引用 ASSET: 资源", "无效或外部画笔", "只能引用本页定义", "禁用 SVG 元素",
    "不支持 SVG 元素", "不支持的 SVG 坐标或路径指令", "无效的 SVG 数值", "数值超出支持范围",
    "translate 需要一个或两个坐标", "不支持的路径指令", "路径必须以 M 起始",
    "路径节点过多", "路径没有可绘制线段", "点坐标不完整", "SVG 字号必须在",
    "必须包含有效的矩形", "没有可绘制内容", "引用了未定义的渐变", "只有图片可以引用本页的矩形裁剪",
    "页面文字行数过多", "宽高不能为负数", "没有可编辑的教学文字", "用到了未经分配的图片资源",
    "缺少分配给本页的图片槽", "新增要点未出现在页面上", "SVG 含空文字元素", "图片槽必须有正尺寸且可见",
    "页面文字泄露版式说明",
)


def _safe_svg_reasons(issues):
    # 校验器的原始原因可能含有 SVG 文字、属性值和元素 ID。
    return list(dict.fromkeys(
        next((reason for reason in SVG_ISSUE_REASONS if reason in issue), "SVG 元素或属性不合法")
        for issue in issues
    ))


def _execute_svg(index, page, template, spec, plan, context, deadline, status):
    model = status["model"]
    reason = "未配置课件对话模型"
    required_points = plan.get("requiredPoints", ())
    if status["ready"]:
        payload = {
            **context, "page": _page_info(page, include_svg=True, index=index), "composition": plan,
            "designSpec": spec, "visualMotif": template["visualMotif"],
        }
        if page.svg.strip():
            try:
                payload["currentSvg"] = sanitize_svg(page.svg)[:30000]
            except ValueError:
                ppt_client.log_generation("svg.source", model=model, page_index=index, error="原页 SVG 无法用于重绘")
        prompt = _design_prompt(EXECUTOR_PROMPT, template, page.layout or "concept")
        for attempt in (1, 2, 3):
            if deadline <= monotonic():
                reason = "已到达课件生成时限"
                break
            if attempt > 1:
                ppt_client.log_generation("svg.retry", model=model, page_index=index, attempt=attempt, error=reason)
            try:
                raw = _json_prompt(prompt, payload, deadline, limit=11000, timeout=50,
                                   stage="svg.executor", page_index=index)
                svg = normalize_model_svg(_text(raw.get("svg"), MAX_SVG_LENGTH + 1), template["colors"]["paper"])
                issues = _page_svg_issues(svg, page, required_points)
                if not issues:
                    return sanitize_svg(svg), ""
                payload.update(previousSvg=svg[:100000], defects=issues[:12])
                reasons = _safe_svg_reasons(issues)
                reason = "；".join(reasons[:3])
                ppt_client.log_generation("svg.quality", model=model, page_index=index, attempt=attempt,
                                          error="SVG 质检未通过", reasons=reasons)
            except TimeoutError:
                reason = "单页绘制请求超时"
                payload["defects"] = [reason]
            except (ValueError, RuntimeError) as exc:
                reason = ppt_client.relay_error(exc)
                payload["defects"] = [reason]
    ppt_client.log_generation("svg.fallback", model=model, page_index=index, error=reason)
    if context.get("retheme") and page.svg.strip() and all(image.asset for image in page.images):
        try:
            svg = retheme_fallback_svg(template, page.svg)
            issues = check_svg_quality(svg)
            if not issues:
                return svg, f"已使用本地主题配色（{reason}）。"
            ppt_client.log_generation("svg.local_quality", page_index=index, reasons=_safe_svg_reasons(issues))
        except ValueError:
            ppt_client.log_generation("svg.local_quality", page_index=index, error="原页 SVG 无法重新配色")
    return (_local_svg(index, page, template, context.get("grade", ""), required_points),
            f"已使用本地安全排版（{reason}）。")


def _local_svg(index, page, template, grade, required_points=()):
    for compact in (False, True):
        try:
            render_page = page
            if compact and required_points:
                # 紧凑版空间有限，优先呈现教师本轮明确要求补充的要点。
                remaining = [point for point in page.points if point not in required_points]
                render_page = page.model_copy(update={"points": [*required_points, *remaining]})
            svg = fallback_svg(template, render_page, grade, compact=compact)
            issues = _page_svg_issues(svg, page, required_points)
            if not issues:
                return sanitize_svg(svg)
            reasons = _safe_svg_reasons(issues)
        except SlideSpaceError:
            reasons = ["内容超出本地版式空间"]
        except ValueError:
            reasons = ["本地版式产生了无效的 SVG"]
        ppt_client.log_generation("svg.local_quality", page_index=index, reasons=reasons)
    raise ppt_client.RelayError("本地排版未通过 SVG 质检，请精简本页内容后重试")


def _generate_slot(index, image, template, deadline):
    timeout = min(80, int(deadline - monotonic()))
    if timeout <= 0:
        raise TimeoutError("已到达配图生成时限")
    prompt = (f"{image.prompt}\nArt direction (technique, palette and classroom context): {template['imageStyle']}. "
              "High-resolution illustration. No letters, numbers, labels, subtitles or watermarks.")
    size = image.size if image.size in IMAGE_SIZES else "1536x1024"
    return ppt_client.generate_image(prompt, size=size, timeout=timeout, slot=image.slot, page_index=index)


def _bind_images(svg, images):
    slots = {image.slot: image for image in images}
    assets = {image.asset: image for image in images if image.asset}
    root = ET.fromstring(svg)
    for node in _svg_images(root):
        ref = node.get("href", "").removeprefix("ASSET:")
        image = (slots.get(ref) or assets.get(ref)) if ref else slots.get(node.get("data-slot"))
        if image is None:
            continue
        node.set("data-slot", image.slot)
        if image.asset:
            node.set("href", f"ASSET:{image.asset}")
        else:
            node.attrib.pop("href", None)
    return sanitize_svg(ET.tostring(root, encoding="unicode"))


def _diagnostic(kind, message, *, index=None, page=None, slot=None):
    entry = {"kind": kind, "message": message}
    if page is not None:
        entry.update(pageId=page.id, pageIndex=index)
    if slot:
        entry["slot"] = slot
    return entry


def _warnings(diagnostics):
    return [item["message"] for item in diagnostics]


def _ignore_progress(event, **data):
    pass


def _render_pages(pages, plans, slots, template, spec, context, deadline, status, image_info,
                  report=_ignore_progress):
    diagnostics = []
    staged = dict(pages)
    for index, image in slots.values():
        page = staged[index]
        staged[index] = page.model_copy(update={"images": [*page.images, image]})
    report("assets", pages=staged, total_images=len(slots))
    waiting = Counter(index for index, _ in slots.values())
    svg_results, assets, rendered = {}, {}, {}

    def publish(diagnostic):
        diagnostics.append(diagnostic)
        report("diagnostic", diagnostic=diagnostic)

    def image_failed(index, slot, reason):
        ppt_client.log_generation("image.fallback", model=image_info["model"], slot=slot, page_index=index, error=reason)
        publish(_diagnostic("image", f"第 {index + 1} 页配图 {slot} 未生成，已保留占位（{reason}）。",
                            index=index, page=staged[index], slot=slot))

    with ThreadPoolExecutor(max_workers=5) as image_pool, ThreadPoolExecutor(max_workers=4) as svg_pool:
        jobs = {}
        for slot, (index, image) in slots.items():
            if image_info["ready"]:
                jobs[image_pool.submit(_generate_slot, index, image, template, deadline)] = (index, slot)
            else:
                image_failed(index, slot, "未配置配图模型")
                waiting[index] -= 1
                report("image", index=index, slot=slot, success=False)
        if not any(waiting.values()):
            report("rendering")
        for index, page in staged.items():
            jobs[svg_pool.submit(_execute_svg, index, page, template, spec, plans.get(index, {}), context,
                                 deadline, status)] = (index, None)
        for future in as_completed(jobs):
            index, slot = jobs[future]
            page = staged[index]
            if slot:
                try:
                    assets[slot] = future.result()
                except Exception as exc:
                    image_failed(index, slot, ppt_client.relay_error(exc))
                waiting[index] -= 1
                report("image", index=index, slot=slot, success=slot in assets)
                if not any(waiting.values()):
                    report("rendering")
            else:
                svg, warning = future.result()
                svg_results[index] = svg
                if warning:
                    publish(_diagnostic("page", f"第 {index + 1} 页{warning}", index=index, page=page))
            if index in svg_results and not waiting[index]:
                images = [image.model_copy(update={"asset": assets[image.slot]})
                          if image.slot in assets and slots[image.slot][0] == index else image for image in page.images]
                finished = page.model_copy(update={"svg": _bind_images(svg_results.pop(index), images), "images": images})
                rendered[index] = finished
                report("page", index=index, page=finished)

    return {index: rendered[index] for index in staged}, diagnostics


def generate_deck_v2(data: dict, report=_ignore_progress, *, deadline=None) -> dict:
    markdown = _text(data.get("outlineMarkdown") or data.get("outlineText") or data.get("outline"))
    title = _text(data.get("title"), 120) or _outline_heading(markdown) or "教学课件"
    grade = _text(data.get("grade"), 40)
    source = _text(data.get("sourceText"), 14000)
    uploaded = _uploaded_images(data)
    template = get_template(data.get("themeId") or data.get("template"))
    pages = _outline_pages(markdown) or _legacy_outline_pages(data.get("outline"))
    if not pages:
        pages = (read_markdown(markdown) if markdown else []) or sample_slides()
    if pages[0].layout != "cover":
        pages.insert(0, Slide(title=title, layout="cover", role="封面", subtitle=grade))
    pages = pages[:30]
    indexed = dict(enumerate(pages))
    if deadline is None:
        deadline = monotonic() + 218
    status, image_info = ppt_client.llm_status(), ppt_client.image_status()
    raw, diagnostics = {}, []
    report("planning", pages=indexed, llm_model=status["model"], image_model=image_info["model"])
    if status["ready"]:
        try:
            raw = _json_prompt(_design_prompt(STRATEGIST_PROMPT, template), {
                "title": title, "grade": grade, "template": template, "outlineMarkdown": markdown,
                "sourceText": source, "pages": [{"index": i, **_page_info(p)} for i, p in indexed.items()],
                "uploadedImages": list(uploaded.values()),
            }, deadline, limit=6200, timeout=55, stage="planning.strategist", image_assets=list(uploaded))
        except (RuntimeError, ValueError, TimeoutError) as exc:
            reason = ppt_client.relay_error(exc)
            ppt_client.log_generation("planning.fallback", model=status["model"], error=reason)
            diagnostics.append(_diagnostic("planning", f"全稿构图计划未生成，已沿用确认的大纲（{reason}）。"))
    else:
        diagnostics.append(_diagnostic("planning", "未配置课件对话模型，已使用本地排版。"))
        ppt_client.log_generation("planning.fallback", error="未配置课件对话模型")

    for diagnostic in diagnostics:
        report("diagnostic", diagnostic=diagnostic)
    plans = _plans_by_index(raw, indexed)
    for index, plan in plans.items():
        page = indexed[index]
        layout = _layout_code(plan["layout"]) if _text(plan.get("layout")) else page.layout
        if index == 0:
            layout = "cover"
        elif layout == "cover":
            layout = page.layout
        notes = plan.get("notes")
        if isinstance(notes, list):
            notes = "\n".join(item for item in notes if isinstance(item, str))
        indexed[index] = page.model_copy(update={"layout": layout, "notes": _text(notes, 1000) or page.notes})
    placements = _place_uploaded_images(indexed, uploaded, raw)
    uploaded_pages = set(placements.values())
    slots = _image_requests(raw, indexed, exclude_pages=uploaded_pages, limit=5 - len(placements))
    _fill_image_plan(slots, indexed, indexed.keys() - uploaded_pages, max(0, 3 - len(placements)))
    rendered, render_diagnostics = _render_pages(
        indexed, plans, slots, template, _design_spec(template, raw), {"title": title, "grade": grade},
        deadline, status, image_info, report,
    )
    report("finalizing")
    slides = list(rendered.values())
    diagnostics.extend(render_diagnostics)
    return {
        "slides": [page.model_dump() for page in slides], "content": deck_markdown(slides),
        "mode": "model" if status["ready"] else "demo", "llmModel": status["model"],
        "imageModel": image_info["model"], "warnings": _warnings(diagnostics), "diagnostics": diagnostics,
    }


def retry_slide_page(data: dict, page: Slide, index: int, slot: str = "") -> dict:
    template = get_template(data.get("themeId") or data.get("template"))
    grade = _text(data.get("grade"), 40)
    diagnostics = []
    if slot:
        image = next((item for item in page.images if item.slot == slot and item.prompt.strip()), None)
        if image is None or image.asset:
            raise HTTPException(422, "请选择本页尚未生成的配图槽")
        ppt_client.log_generation("image.retry", model=image_status()["model"], slot=slot, page_index=index)
        try:
            asset = _generate_slot(index, image, template, monotonic() + 85)
            images = [item.model_copy(update={"asset": asset}) if item is image else item for item in page.images]
            updated = page.model_copy(update={"images": images})
            svg = _bind_images(sanitize_svg(page.svg), images) if page.svg.strip() else ""
            if svg and any(node.get("href") == f"ASSET:{asset}" for node in _svg_images(ET.fromstring(svg))):
                page = updated.model_copy(update={"svg": svg})
            else:
                ppt_client.log_generation("svg.fallback", page_index=index, error="原页缺少图片槽")
                svg = _local_svg(index, updated, template, grade)
                page = updated.model_copy(update={"svg": _bind_images(svg, images)})
                diagnostics.append(_diagnostic("page", f"第 {index + 1} 页已用本地排版安放配图。",
                                               index=index, page=page))
        except (ValueError, RuntimeError, TimeoutError) as exc:
            reason = ppt_client.relay_error(exc)
            ppt_client.log_generation("image.fallback", model=image_status()["model"], slot=slot,
                                      page_index=index, error=reason)
            diagnostics.append(_diagnostic("image", f"第 {index + 1} 页配图 {slot} 重试失败（{reason}）。",
                                           index=index, page=page, slot=slot))
    else:
        status = llm_status()
        ppt_client.log_generation("svg.redraw", model=status["model"], page_index=index)
        svg, warning = _execute_svg(
            index, page, template, _design_spec(template, {}), {"composition": "保留本页内容和配图，重新安排构图。"},
            {"title": _text(data.get("title"), 120), "grade": grade}, monotonic() + 120, status,
        )
        page = page.model_copy(update={"svg": _bind_images(svg, page.images)})
        if warning:
            diagnostics.append(_diagnostic("page", f"第 {index + 1} 页{warning}", index=index, page=page))
    return {"page": page.model_dump(), "warnings": _warnings(diagnostics), "diagnostics": diagnostics}


GLOBAL_EDIT = re.compile(r"全稿|整套|全部|全篇|各页|每\s*页|所有|都不要")
VARIETY_EDIT = re.compile(r"排版.{0,7}(?:变化|多样)")
CURRENT_EDIT = re.compile(r"当前页|这[一张]?页|本页")
SUMMARY_EDIT = re.compile(r"(?:总结|小结)页")
MINDMAP_EDIT = re.compile(r"思维导图|mind\s*map", re.I)
IMAGE_EDIT = re.compile(r"(?:加|增|多|补|生成|换).{0,5}(?:配图|图片|插图)|(?:多|增|补)\s*配")
FOOTER_EDIT = re.compile(r"底部.{0,8}(?:框|栏|条)|(?:框|栏|条).{0,8}底部")
RHYTHM_EDIT = re.compile(r"排版|版式|构图")
CHINESE_NUMBER = dict(zip("一二三四五六七八九", range(1, 10)))
PAGE_REFERENCE = r"第\s*([0-9]{1,2}|[一二三四五六七八九十]{1,3})\s*页"
EDIT_POINT_FILLER = re.compile(r"举一个例子|举例说明本页|补充相关知识")


def _page_number(raw):
    if raw.isdecimal():
        return int(raw)
    if "十" in raw:
        tens, units = raw.split("十", 1)
        return CHINESE_NUMBER.get(tens, 1) * 10 + CHINESE_NUMBER.get(units, 0)
    return CHINESE_NUMBER.get(raw, 0)


def _mentioned_pages(instruction, pages):
    named = {i for i, page in enumerate(pages) if len(page.title) > 1 and page.title in instruction}
    for match in re.finditer(PAGE_REFERENCE, instruction):
        index = _page_number(match[1]) - 1
        if 0 <= index < len(pages):
            named.add(index)
    if not named and SUMMARY_EDIT.search(instruction):
        for index in reversed(range(len(pages))):
            page = pages[index]
            if page.role == "小结" or page.layout == "summary" or re.search(r"总结|小结", page.title):
                named.add(index)
                break
    return named


def _local_structural_edits(instruction, permitted, pages):
    delete = set()
    additions = {}
    end = r"(?=\s*(?:$|[，,、。；;！!？?\n]|然后|再|并))"
    for pattern in (rf"{PAGE_REFERENCE}\s*(?:删去|删除|去掉){end}", rf"(?:删去|删除|去掉)\s*{PAGE_REFERENCE}{end}"):
        delete.update(_page_number(match[1]) - 1 for match in re.finditer(pattern, instruction))
    for match in re.finditer(rf"{PAGE_REFERENCE}\s*(?:增加|添加|补充|加上)\s*([^，。；,;\n]*)", instruction):
        index = _page_number(match[1]) - 1
        if index not in permitted or IMAGE_EDIT.search(match[0]):
            continue
        point = re.sub(r"^(?:一[个条项]|1[个条项])?(?:小点|要点|知识点|内容)?\s*[：:]?\s*", "", match[2])
        explicit_point = _text(point, 120)
        page = pages[index]
        points = list(page.points)
        anchor = _text(page.focus or next(iter(points), "") or page.title, 45).rstrip("。？！")
        point = explicit_point or f"从「{page.title[:35]}」的材料中找一处能印证「{anchor}」的细节。"
        if point not in points:
            if len(points) == 10:
                points[-1] += f"；{point}"
            else:
                points.append(point)
            additions[index] = {"updates": {"points": points}, "point": point, "explicitPoint": bool(explicit_point)}
    return delete & permitted, additions


def _edit_summary(index, page):
    visible = []
    if page.svg.strip():
        try:
            visible = [item["text"] for item in extract_svg_texts(page.svg)[:10]]
        except ValueError:
            ppt_client.log_generation("edit.summary", page_index=index, error="无法读取原页 SVG 文字")
    if not visible:
        visible = [page.focus, *page.points, *page.tasks]
    return {"index": index, "title": page.title, "layout": page.layout,
            "visibleText": [line[:140] for line in visible[:10]],
            "imageSlotCount": len(page.images) or int(bool(page.imageAsset))}


def _local_edit_plans(instruction, permitted, named, pages, current, retheme, all_pages):
    applicable = FOOTER_EDIT.search(instruction) or RHYTHM_EDIT.search(instruction) or IMAGE_EDIT.search(instruction)
    map_requested = bool(MINDMAP_EDIT.search(instruction))
    if not (retheme or applicable or map_requested):
        return {}
    targets = permitted if all_pages else ((named or {current}) & permitted)
    map_targets = named or {current}
    variety = ["concept", "timeline", "cards", "compare", "summary"]
    plans = {}
    for order, index in enumerate(sorted(targets)):
        page = pages[index]
        layout = page.layout
        if not retheme and layout != "cover":
            if map_requested and index in map_targets:
                layout = "mindmap"
            elif RHYTHM_EDIT.search(instruction):
                layout = next((variety[(order + step) % len(variety)]
                               for step in range(len(variety)) if variety[(order + step) % len(variety)] != layout))
        plans[index] = {"index": index, "updates": {"layout": layout}, "composition": instruction}
    return plans


def _edited_page(page, plan, retheme, index, diagnostics, local_addition):
    clean = page.model_dump()
    if not retheme:
        edits = plan.get("updates")
        if isinstance(edits, dict):
            protected = {"id", "svg", "images", "imageAsset", "imagePrompt", "imageCaption", "illustration"}
            clean.update({key: value for key, value in edits.items() if key in clean.keys() - protected})
        if page.layout == "cover":
            clean["layout"] = "cover"
        elif clean["layout"] == "cover":
            clean["layout"] = page.layout
    remove_images = plan.get("removeImages") is True and not retheme
    if remove_images:
        clean.update(images=[], imageAsset="", imagePrompt="", imageCaption="", visualKind="none")
    try:
        page = Slide.model_validate(clean)
    except ValidationError:
        ppt_client.log_generation("edit.invalid_update", page_index=index, error="模型修订字段未通过校验")
        diagnostics.append(_diagnostic("edit", f"第 {index + 1} 页的部分模型修改无效，已保留可用内容。",
                                       index=index, page=page))
        if local_addition:
            page = page.model_copy(update=local_addition["updates"])
            plan["requiredPoints"] = [local_addition["point"]]
        if remove_images:
            page = page.model_copy(update={"images": [], "imageAsset": "", "imagePrompt": "",
                                           "imageCaption": "", "visualKind": "none"})
    kept = list(page.images)
    if page.svg.strip() and not remove_images:
        known = {image.asset for image in kept}
        try:
            for node in _svg_images(ET.fromstring(sanitize_svg(page.svg))):
                asset = node.get("href", "").removeprefix("ASSET:")
                if "." in asset and asset not in known:
                    kept.append(SlideImageSlot(slot=asset, asset=asset))
                    known.add(asset)
        except ValueError:
            ppt_client.log_generation("edit.images", page_index=index, error="原页 SVG 素材引用无法读取")
    return page.model_copy(update={"images": kept})


def _structural_order(raw, pages, permitted, local_delete, scope):
    requested = raw.get("deleteIndices")
    deleted = local_delete or ({i for i in requested if type(i) is int and i in permitted}
                               if isinstance(requested, list) else set())
    kept = [index for index in range(len(pages)) if index not in deleted]
    if not kept:
        return list(range(len(pages))), set(), True
    reorder = raw.get("reorder")
    if scope != "current" and isinstance(reorder, list) and all(type(i) is int for i in reorder):
        order = [i for i in reorder if i not in deleted]
        if len(set(reorder)) == len(reorder) and len(order) == len(kept) and set(order) == set(kept):
            return order, deleted, False
    return kept, deleted, False


def _insertions(raw, pages, permitted, kept, scope):
    insertions = []
    for item in _records(raw.get("insertPages")):
        if len(insertions) + len(kept) >= 30:
            break
        anchor = item.get("afterIndex")
        title = _text(item.get("title"), 120)
        if type(anchor) is not int or not (anchor in permitted or anchor == -1 and scope != "current") or not title:
            continue
        layout = _layout_code(item.get("layout"))
        points = item.get("points")
        page = Slide(title=title, layout=layout if layout in LAYOUTS else "concept",
                     role=_text(item.get("role"), 32) or "讲解",
                     points=[_text(x, 400) for x in points if _text(x, 400)][:10] if isinstance(points, list) else [])
        # 被删除的锚点沿原页序向前寻找最近的保留页。
        anchor = max((index for index in kept if index <= anchor), default=-1)
        insertions.append((anchor, len(pages) + len(insertions), page, item))
    return insertions


def chat_edit_deck(data: dict) -> dict:
    try:
        deck = SlideDeck.model_validate({"slides": data.get("slides")})
    except ValidationError as exc:
        raise HTTPException(422, "请提供 1 到 30 张有效的幻灯片") from exc
    pages = deck.slides
    scope = data.get("scope") or "auto"
    instruction = _text(data.get("instruction"), 4000)
    retheme = data.get("action") == "retheme"
    if scope not in ("auto", "current", "all"):
        raise HTTPException(422, "修订范围应为 auto、current 或 all")
    if not instruction and not retheme:
        raise HTTPException(422, "请输入课件修订要求")
    current = data.get("currentIndex", 0)
    if type(current) is not int or not 0 <= current < len(pages):
        raise HTTPException(422, "当前页索引超出范围")

    named = _mentioned_pages(instruction, pages)
    global_request = GLOBAL_EDIT.search(instruction) or (
        VARIETY_EDIT.search(instruction) and not named and not CURRENT_EDIT.search(instruction)
    )
    all_pages = retheme or scope == "all" or (scope == "auto" and bool(global_request))
    permitted = {current} if scope == "current" and not retheme else set(range(len(pages)))
    effective_instruction = instruction or "按新主题重绘整套课件，保留原页内容、配图素材与顺序。"
    template = get_template(data.get("themeId") or data.get("template"))
    status, image_info = ppt_client.llm_status(), ppt_client.image_status()
    deadline = monotonic() + 218
    title = _text(data.get("title"), 120) or pages[0].title
    raw = {}
    diagnostics = []
    if status["ready"]:
        payload = {
            "scope": "all" if all_pages else scope, "action": "retheme" if retheme else "edit",
            "instruction": effective_instruction, "currentIndex": current, "title": title,
            "theme": template["name"],
            "messages": [{**msg, "content": msg["content"][:500]} for msg in _messages(data)[-4:]],
            "pages": [_edit_summary(i, page) for i, page in enumerate(pages)],
        }
        for attempt in (1, 2):
            try:
                raw = _json_prompt(EDIT_STRATEGIST_PROMPT, payload, deadline, limit=6000, timeout=90,
                                   stage="edit.strategist", page_index=current if scope == "current" else None)
                break
            except Exception as exc:
                reason = ppt_client.relay_error(exc)
                if attempt == 1 and isinstance(exc, (json.JSONDecodeError, ppt_client.RelayFormatError)):
                    ppt_client.log_generation("edit.retry", model=status["model"], error=reason, attempt=2)
                    payload["formatReminder"] = "只输出一个完整、合法的 JSON 对象。"
                    continue
                ppt_client.log_generation("edit.fallback", model=status["model"], error=reason, attempt=attempt)
                diagnostics.append(_diagnostic("edit", f"修订模型暂不可用，已尝试按原指令处理（{reason}）。"))
                break
    else:
        ppt_client.log_generation("edit.fallback", error="未配置课件对话模型")
        diagnostics.append(_diagnostic("edit", "未配置课件对话模型，已尝试按原指令处理。"))

    structure = {} if retheme else raw
    local_delete, local_additions = (set(), {}) if retheme else _local_structural_edits(instruction, permitted, pages)
    kept, deleted, refused_delete = _structural_order(structure, pages, permitted, local_delete, scope)
    if refused_delete:
        diagnostics.append(_diagnostic("edit", "课件至少保留一页，未执行删除全部页面的操作。"))
    plans = _plans_by_index(raw, permitted)
    if all_pages:
        for index in sorted(permitted):
            plans.setdefault(index, {"composition": effective_instruction})
    local_plans = _local_edit_plans(instruction, permitted, named, pages, current, retheme, all_pages)
    if not raw:
        plans = local_plans
    elif scope == "current" and not retheme and not plans and local_plans:
        plans = local_plans

    for index, local in local_additions.items():
        plan = plans.setdefault(index, {"composition": "加入新要点，保留原教学内容。"})
        updates = plan.get("updates")
        model_points = updates.get("points") if isinstance(updates, dict) else None
        original = pages[index].points
        additions = [point for point in model_points if isinstance(point, str) and point.strip() and point not in original] if isinstance(model_points, list) else []
        if (not additions or len(model_points) > 10 or not all(point in model_points for point in original)
                or any(len(point) > 120 or EDIT_POINT_FILLER.search(point) for point in additions)
                or (local["explicitPoint"] and not any(local["point"] in point for point in additions))):
            plan["updates"] = {**(updates if isinstance(updates, dict) else {}), **local["updates"]}
            additions = [local["point"]]
        plan["requiredPoints"] = additions
    targets = {index: _edited_page(pages[index], plan, retheme, index, diagnostics, local_additions.get(index))
               for index, plan in sorted(plans.items())
               if index not in deleted and not pages[index].illustration}
    slots = _image_requests(raw, targets)
    if targets and not slots and IMAGE_EDIT.search(instruction):
        # 未指定配图页时优先分配到有视觉提示、无现有素材的页面。
        empty = [i for i, page in targets.items() if not page.images and not page.imageAsset and page.layout != "mindmap"]
        preferred = empty or [i for i, page in targets.items() if page.layout != "mindmap"] or list(targets)
        count_match = re.search(r"([1-5一二三四五])\s*张", instruction)
        count = _page_number(count_match[1]) if count_match else (min(3, len(preferred)) if "几" in instruction else 1)
        _fill_image_plan(slots, targets, preferred, count)
    insertions = _insertions(structure, pages, permitted, kept, scope)
    for _, index, page, plan in insertions:
        targets[index] = page
        plans[index] = {"composition": _text(plan.get("composition"), 1000)}

    rendered = {}
    if targets:
        rendered, render_diagnostics = _render_pages(
            targets, plans, slots, template, _design_spec(template, raw),
            {"title": title, "grade": _text(data.get("grade"), 40), "instruction": effective_instruction,
             "retheme": retheme},
            deadline, status, image_info,
        )
        diagnostics.extend(render_diagnostics)
    inserted_by_anchor = {}
    for anchor, index, _, _ in insertions:
        inserted_by_anchor.setdefault(anchor, []).append(index)
    order = inserted_by_anchor.get(-1, []).copy()
    for index in kept:
        order.extend([index, *inserted_by_anchor.get(index, [])])
    result = [rendered[index] if index in rendered else pages[index] for index in order]
    updated_indices = [position for position, index in enumerate(order)
                       if index in rendered and (index >= len(pages) or rendered[index] != pages[index])]
    new_indices = {page.id: index for index, page in enumerate(result)}
    for item in diagnostics:
        if item.get("pageId") in new_indices:
            index = new_indices[item["pageId"]]
            item["pageIndex"] = index
            item["message"] = re.sub(r"^第 \d+ 页", f"第 {index + 1} 页", item["message"])
    structural = bool(deleted or insertions or kept != sorted(kept))
    reply = _text(raw.get("reply"), 500) if updated_indices and not diagnostics and not structural else ""
    if not reply:
        changes = []
        if deleted:
            changes.append(f"删除 {len(deleted)} 页")
        if insertions:
            changes.append(f"插入 {len(insertions)} 页")
        if kept != sorted(kept):
            changes.append("调整页序")
        edited_count = len(updated_indices) - len(insertions)
        if edited_count:
            changes.append(f"按「{template['name']}」重绘 {edited_count} 页" if retheme else f"调整 {edited_count} 页")
        reply = f"已{'、'.join(changes)}。" if changes else "本轮没有调整页面。"
    return {
        "reply": reply, "updatedIndices": updated_indices, "structuralChanged": structural,
        "slides": [page.model_dump() for page in result],
        "warnings": _warnings(diagnostics), "diagnostics": diagnostics, "llmModel": status["model"],
    }
