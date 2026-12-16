"""按学科加载提示，允许模型直接交题或先用工具验算和看图。"""

import base64
import io
from typing import Literal

from fastapi import HTTPException
from PIL import Image
from pydantic import BaseModel, Field, ValidationError, model_validator
from starlette.concurrency import run_in_threadpool

import quiz_media
from model_api import DEEPSEEK_FLASH, MODE, VISION_SUPPORTED
from quiz_tools import calc_math, render_svg_diagram
from quiz_validators import QuestionContent, new_question, valid_assets
from quiz_variant_skill import load_variant_skill
from structured_ai import generate_json
from svg_rasterizer import SvgRenderError


class VariantOutput(QuestionContent):
    rationale: str
    keepOriginalImages: bool = True


class RenderCall(BaseModel):
    name: Literal["render_svg_diagram"]
    svg: str
    purpose: Literal["stem", "explanation"] = "stem"


class CalcCall(BaseModel):
    name: Literal["calc_math"]
    expression: str


class VariantTurn(BaseModel):
    toolCalls: list[RenderCall | CalcCall] = Field(default_factory=list, max_length=12)
    result: VariantOutput | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize(cls, data):
        if isinstance(data, dict):
            if data.get("toolCalls"):
                return {"toolCalls": data["toolCalls"]}
            if data.get("result") is None:
                if "stem" in data:
                    return {"result": data}
                raise ValueError("请返回非空 toolCalls 或完整 result")
        return data


def _picture(assets):
    """DSH 入口接收一张图，多张题图按题面顺序拼版。"""
    if not assets or not VISION_SUPPORTED:
        return None
    pictures = []
    for name in assets:
        try:
            path = (quiz_media.IMAGES / name).resolve()
            with Image.open(path, formats=list(quiz_media.FORMATS)) as im:
                if im.width * im.height > 25_000_000:
                    continue
                if len(assets) == 1 and path.stat().st_size <= 5_000_000:
                    im.verify()
                    data = base64.b64encode(path.read_bytes()).decode()
                    return f"data:{Image.MIME[im.format]};base64,{data}"
                im.thumbnail((1500, 1050))
                pictures.append(im.convert("RGBA"))
        except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
            continue
    if not pictures:
        return None
    sheet = Image.new("RGB", (max(im.width for im in pictures), sum(im.height + 12 for im in pictures)), "white")
    y = 0
    for im in pictures:
        sheet.paste(im, (0, y), im)
        y += im.height + 12
    sheet.thumbnail((1500, 4000))
    stream = io.BytesIO()
    sheet.save(stream, "PNG")
    if stream.tell() > 5_000_000:
        stream = io.BytesIO()
        sheet.save(stream, "JPEG", quality=88)
        return "data:image/jpeg;base64," + base64.b64encode(stream.getvalue()).decode()
    return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode()


async def with_review(generate):
    """生成内容不合格时只纠正一次，服务异常不重试。"""
    feedback = ""
    for attempt in range(2):
        try:
            return await generate(feedback)
        except (ValueError, HTTPException) as exc:
            if isinstance(exc, HTTPException) and exc.status_code != 422:
                raise
            if isinstance(exc, ValidationError):
                error = exc.errors(include_input=False)[0]
                reason = f"字段 {'.'.join(map(str, error['loc'])) or 'JSON'}：{error['msg']}"
            else:
                reason = str(exc.detail if isinstance(exc, HTTPException) else exc)
            if attempt:
                raise HTTPException(422, f"生成复核未通过：{reason[:300]}") from exc
            feedback = "\n请纠正上次输出的问题：" + reason[:300]
        except Exception as exc:
            raise HTTPException(502, "命题服务暂时不可用") from exc


def _execute(calls, diagrams, errors):
    results = []
    drawn = set()
    if any(isinstance(call, CalcCall) for call in calls):
        errors.pop("calc", None)
    for call in calls:
        if isinstance(call, CalcCall):
            result = calc_math(call.expression)
            if not result["ok"]:
                errors["calc"] = "验算失败：" + result["error"]
        else:
            purpose = call.purpose
            if purpose in drawn:
                results.append({"purpose": purpose, "error": "本轮已绘制此用途，请将多图合为一张 SVG"})
                continue
            drawn.add(purpose)
            try:
                result = render_svg_diagram(call.svg, purpose)
                diagrams[purpose] = result["asset"]
                errors.pop(purpose, None)
                result.pop("path", None)
            except SvgRenderError as exc:
                diagrams.pop(purpose, None)
                errors[purpose] = f"{'题干' if purpose == 'stem' else '解析'}绘图失败：{exc}"
                result = {"error": errors[purpose]}
        results.append({**call.model_dump(), **result})
    return results


async def run_variant_agent(question, instruction="", mode="variant"):
    original = question.model_dump() if isinstance(question, BaseModel) else question
    if MODE == "demo":
        return original.copy()
    guide = load_variant_skill(original.get("subject", "")) + (
        "\n最多两轮工具。每轮每种用途只画一张图。"
        "toolResults 包含历次请求和结果，附图顺序见 imageOrder。以各用途最新成品为准。"
        "新题干图自动替换原图，不需要原图时设 keepOriginalImages=false。绘图失败时按原图改题。"
    )
    images = valid_assets(original.get("images", []))
    context = dict(question=original, instruction=instruction, mode=mode)
    diagrams, errors, history = {}, {}, []

    async def generate(feedback):
        for turn in range(len(history), 3):
            final = turn == 2
            stem = [diagrams["stem"]] if "stem" in diagrams else images
            solution = [diagrams["explanation"]] if "explanation" in diagrams else []
            # 拼版预留解析图位置，避免多张原图挤掉本轮刚画的成品。
            preview = stem[:8 - len(solution)]
            picture = await run_in_threadpool(_picture, preview + solution)
            data = dict(context, toolResults=list(history))
            if picture:
                data["image"] = picture
                data["imageOrder"] = {"stem": preview, "explanation": solution}
            prompt = guide + feedback
            if not picture:
                prompt += "\n本轮无可读附图，请仅依据可核对的信息作答。"
            if final:
                prompt += "\n本轮只提交最终完整题目，不再调用工具。"
                step = await generate_json(data, prompt, VariantOutput, thinking=True, web_search=DEEPSEEK_FLASH)
                break
            prompt += "\n需要工具时返回 toolCalls 列表，否则在 result 中提交完整题目。"
            response = await generate_json(data, prompt, VariantTurn, thinking=True, web_search=DEEPSEEK_FLASH)
            if not response.toolCalls:
                step = response.result
                break
            history.append(await run_in_threadpool(_execute, response.toolCalls, diagrams, errors))

        context["previousOutput"] = step.model_dump()
        if step.type != original["type"]:
            raise ValueError("变式必须保持母题题型")
        metadata = {k: original[k] for k in ("subject", "grade", "score", "difficulty") if k in original}
        if "stem" not in diagrams and not step.keepOriginalImages and not errors:
            stem = []
        result = new_question(step, metadata, stem, solution, original)
        result["knowledgePoints"] = step.knowledgePoints or original.get("knowledgePoints", [])
        result["parentId"] = original.get("id", "")
        notes = list(errors.values())
        if errors and "stem" not in diagrams:
            notes.append("已保留原题图。" if images else "无可用原题图。")
        if (stem or solution) and not picture:
            notes.append("模型未能读取配图，请核对图文。")
        result["variantRationale"] = "\n".join([step.rationale, *notes])
        return result

    return await with_review(generate)
