import base64
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main
import quiz_design as design
import quiz_media
import quiz_variant_agent as agent
import quiz_variant_skill as skill
import teaching_chat
from quiz_tools import calc_math
from quiz_validators import review_question
from structured_ai import generate_json
from svg_rasterizer import SvgRenderError


ORIGINAL = dict(id="old", subject="初中数学", type="single", stem="计算 1+1", score=4,
                options=["1", "2"], answers=["B"], explanation="故选 B", images=["old.png"])
FINAL = dict(type="single", stem="计算 1+2", options=["2", "3"], explanation="相加得 3，故选 B。",
             answers=["B"], rationale="更换加数。\n" + "核对选项。" * 30)


class ToolsTest(unittest.TestCase):
    def test_numbers_and_matrices(self):
        self.assertEqual(calc_math("1/3 + Fraction(1,6)"), dict(ok=True, value=0.5, exact="1/2"))
        for expression, expected in [
            ("round(sin(pi/2)+sqrt(4)+abs(-3), 2)", 6),
            ("sum([1,2,3]) + len([0]) + min(1,2) + max(2,3)", 11),
            ("2**3-4*2/2", 4),
            ("[[1,2],[3,4]] @ [[2],[3]]", [[8], [18]]),
            ("sum([[1,2],[3,4]][1])", 7),
            ("2 * [[1,2]] + [[3,4]]", [[5,8]]),
        ]:
            self.assertEqual(calc_math(expression)["value"], expected)

    def test_reject_unsafe_or_invalid_expressions(self):
        for expression in ("__import__('os')", "open('file')", "eval('3')", "math.sqrt(9)",
                           "(1).__class__", "2**99999999", "round(Fraction(1,3),10**9)",
                           "[x for x in [1]]", "1/0", "[[2]] @ [[3],[4]]", "[[[1]]]", "1e500", "[1][9]"):
            with self.subTest(expression=expression):
                result = calc_math(expression)
                self.assertFalse(result["ok"])
                self.assertTrue(result["error"])

    def test_skill_files(self):
        chinese = skill.load_variant_skill("初中语文")
        for term in ("部编版", "逐字", "采分", "范文", "web_search", "render_svg_diagram"):
            self.assertIn(term, chinese)
        self.assertNotIn("部编版", skill.load_variant_skill("初中数学"))
        common = skill.load_variant_skill("未知学科")
        self.assertIn("render_svg_diagram", common)
        self.assertIn("calc_math", common)
        self.assertIn("无刻度线段", skill.load_variant_skill("初中数学"))
        self.assertEqual(common, skill.load_variant_skill("../math"))
        with tempfile.TemporaryDirectory() as folder, patch.object(skill, "SKILLS", Path(folder)):
            (skill.SKILLS / "common.md").write_text("共用", encoding="utf-8")
            self.assertEqual(skill.load_variant_skill("初中英语"), "共用")
            (skill.SKILLS / "english.md").write_text("语法", encoding="utf-8")
            self.assertEqual(skill.load_variant_skill("初中英语"), "共用\n语法")

    def test_schema_and_review(self):
        for schema in (agent.VariantOutput, design.Question):
            fields = list(schema.model_json_schema()["properties"])
            self.assertLess(fields.index("explanation"), fields.index("answers"))
        for key, value in (("stem", " "), ("answers", []), ("explanation", "")):
            with self.assertRaises(ValidationError):
                agent.VariantOutput.model_validate({**FINAL, key: value})
        for options in (["重复", "重复"], ["仅一项"]):
            with self.assertRaises(HTTPException):
                review_question(agent.VariantOutput(**dict(FINAL, options=options)))
        review_question(agent.VariantOutput(**dict(FINAL, options=list("123456"),
                                                    explanation="若选A会算错，重新计算得到 3。")))
        review_question(agent.VariantOutput(**dict(FINAL, explanation="因此不选A。")))
        for phrase in ("题图位置需相应调整", "题干有误", "与题图矛盾", "题目存在矛盾", "故选 $A$。"):
            with self.assertRaises(ValueError):
                review_question(agent.VariantOutput(**dict(FINAL, explanation=phrase)))


class VariantTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(quiz_media, "IMAGES", self.folder))
        self.enterContext(patch.object(agent, "MODE", "model"))
        self.enterContext(patch.object(agent, "VISION_SUPPORTED", True))
        for name, color in (("old", "blue"), ("draft", "red"), ("new", "green"), ("solution", "yellow")):
            Image.new("RGB", (60, 40), color).save(self.folder / (name + ".png"))
        self.calls = []

    def replies(self, *steps):
        async def stream(prompt, **kwargs):
            text = prompt[0]["text"] if isinstance(prompt, list) else prompt
            pixels = base64.b64decode(prompt[1]["data"]) if isinstance(prompt, list) else None
            self.calls.append((json.loads(text)["request"], pixels, kwargs))
            step = steps[len(self.calls)-1]
            yield step if isinstance(step, str) else json.dumps(step, ensure_ascii=False)

        self.enterContext(patch.object(teaching_chat, "stream_agent_turn", stream))

    async def test_visual_round_trip_and_calculation(self):
        self.replies(
            {"toolCalls": [dict(name="render_svg_diagram", svg="<svg/>"), dict(name="calc_math", expression="1+2")]},
            {"toolCalls": [dict(name="render_svg_diagram", svg="<svg><rect/></svg>")]},
            FINAL)
        with patch("quiz_tools.render_svg", side_effect=[
                dict(asset=name, width=60, height=40, path=str(self.folder / name))
                for name in ("draft.png", "new.png")]) as render:
            result = await design.generate_variant(ORIGINAL, "改加数并画图")
        self.assertEqual(render.call_count, 2)
        self.assertEqual(len(self.calls), 3)
        for (request, pixels, kwargs), asset in zip(self.calls, ("old.png", "draft.png", "new.png")):
            self.assertTrue(kwargs["thinking"])
            self.assertEqual(pixels, (self.folder / asset).read_bytes())
            self.assertEqual(request["instruction"], "改加数并画图")
            self.assertNotIn(str(self.folder), str(request))
        self.assertEqual(self.calls[1][0]["toolResults"][0][1]["value"], 3)
        self.assertEqual(result["images"], ["new.png"])
        self.assertEqual(result["parentId"], "old")
        self.assertEqual(result["score"], 4)
        self.assertEqual(result["variantRationale"], FINAL["rationale"])
        self.assertNotIn("rationale", result)
        self.assertNotIn("keepOriginalImages", result)

    async def test_stem_and_solution_montage(self):
        self.replies({"toolCalls": [dict(name="render_svg_diagram", svg="<svg/>", purpose=p)
                                     for p in ("stem", "explanation")]}, FINAL)
        with patch("quiz_tools.render_svg", side_effect=[dict(asset="new.png"), dict(asset="solution.png")]):
            result = await design.generate_variant(ORIGINAL)
        with Image.open(io.BytesIO(self.calls[1][1])) as sheet:
            self.assertEqual(sheet.getpixel((5, 5)), (0, 128, 0))
            self.assertEqual(sheet.getpixel((5, 60)), (255, 255, 0))
        self.assertEqual(result["images"], ["new.png"])
        self.assertEqual(result["explanationImages"], ["solution.png"])

    async def test_direct_and_cleanup(self):
        self.replies(dict(FINAL, stem="公共条件（1）求值（2）证明", subQuestions=["残留"], images=["draft.png"]))
        result = await design.generate_variant(dict(ORIGINAL, images=["old.png", "missing.png", "../old.png"]))
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(result["subQuestions"], [])
        self.assertEqual(result["images"], ["old.png"])

    async def test_failed_tools_keep_image_and_report(self):
        self.replies({"toolCalls": [dict(name="render_svg_diagram", svg="<svg/>"),
                                     dict(name="calc_math", expression="1/0")]}, dict(FINAL, keepOriginalImages=False))
        with patch("quiz_tools.render_svg", side_effect=SvgRenderError("浏览器超时")):
            result = await design.generate_variant(ORIGINAL)
        self.assertIn("浏览器超时", str(self.calls[1][0]["toolResults"]))
        self.assertEqual(self.calls[1][1], (self.folder / "old.png").read_bytes())
        self.assertEqual(result["images"], ["old.png"])
        for text in ("浏览器超时", "保留原题图", "验算失败"):
            self.assertIn(text, result["variantRationale"])

    async def test_json_surrounded_by_prose(self):
        output = dict(FINAL, rationale='含有 }、"引号" 和 { 的文字')
        payload = json.dumps({"result": output}, ensure_ascii=False)
        self.replies(f'说明 {{}}\n```json\n{payload}\n```\n已完成', f'结果如下 {payload} 请核对')
        for _ in range(2):
            result = await design.generate_variant(ORIGINAL)
            self.assertEqual(result["variantRationale"], output["rationale"])
        self.assertEqual(len(self.calls), 2)

    async def test_format_retry_can_still_draw(self):
        self.replies('{"toolCalls": [', {"toolCalls": [dict(name="render_svg_diagram", svg="<svg/>")]},
                     {"toolCalls": [], "result": FINAL})
        with patch("quiz_tools.render_svg", return_value=dict(asset="new.png")) as render:
            result = await design.generate_variant(ORIGINAL)
        render.assert_called_once()
        self.assertEqual(self.calls[2][1], (self.folder / "new.png").read_bytes())
        self.assertEqual(result["images"], ["new.png"])
        self.assertNotIn("anyOf", agent.VariantTurn.model_json_schema())

    async def test_default_thinking_unchanged(self):
        self.replies(FINAL)
        await generate_json({}, "test", agent.VariantOutput)
        self.assertFalse(self.calls[0][2]["thinking"])
        self.assertFalse(self.calls[0][2]["web_search"])

    async def test_web_citations_and_reading_variant(self):
        part = dict(no=5, type="single", stem="选出描写对象", options=["云", "山"],
                    answers=["B"], explanation='引文“山”含有 "}" 和 {。', score=3)
        source = dict(type="composite", subject="初中语文", stem="【甲】（1）山间日出。", score=3,
                      subQuestions=[part])
        changed = dict(source, subQuestions=[dict(part, stem="哪项在原文中出现？")], rationale="保留材料")
        response = json.dumps({"result": changed}, ensure_ascii=False)
        self.replies("核实后\n" + response + "\n\n[1] [出处](https://example.org/{id})\n[2](https://example.org)",
                     {"result": changed})
        for enabled in (True, False):
            with patch.object(agent, "DEEPSEEK_FLASH", enabled):
                result = await design.generate_variant(source)
            self.assertEqual(enabled, self.calls[-1][2]["web_search"])
            self.assertEqual(result["stem"], source["stem"])
            self.assertEqual(result["subQuestions"][0]["explanation"], part["explanation"])
            self.assertEqual(result["subQuestions"][0]["no"], 1)

    async def test_invalid_parts_and_essay(self):
        part = dict(no=1, type="single", stem="选择", options=["甲", "乙"], answers=["A"], explanation="理由", score=3)
        reading = dict(type="composite", stem="共享材料", score=3, subQuestions=[part])
        for parts in ([], ["小题"], [dict(part, answers=[])], [dict(part, answers=["C"])], [dict(part, score=2)]):
            with self.assertRaises((ValueError, HTTPException)):
                review_question(design.Question(**dict(reading, subQuestions=parts)))
        source = dict(type="essay", subject="初中语文", stem="原题", score=50)
        essay = dict(source, stem="新题", answers=["我在校园里度过了一个难忘的下午。"], explanation="选材与立意",
                     rationale="更换情境")
        self.replies(dict(essay, answers=["范文略"]), essay)
        result = await design.generate_variant(source)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(result["answers"], essay["answers"])
        self.assertEqual(result["score"], 50)

    async def test_no_third_drawing_during_correction(self):
        tool = {"toolCalls": [dict(name="render_svg_diagram", svg="<svg/>")]}
        self.replies(tool, tool, tool, FINAL)
        with patch("quiz_tools.render_svg", return_value=dict(asset="new.png")) as render:
            result = await design.generate_variant(ORIGINAL)
        self.assertEqual(render.call_count, 2)
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(result["images"], ["new.png"])

    async def test_no_vision_is_visible_to_teacher(self):
        self.replies(FINAL)
        with patch.object(agent, "VISION_SUPPORTED", False):
            result = await design.generate_variant(ORIGINAL)
        self.assertIsNone(self.calls[0][1])
        self.assertIn("未能读取配图", result["variantRationale"])
        self.assertEqual(result["images"], ["old.png"])

    def test_http_one_correction_and_last_error(self):
        self.replies(dict(ORIGINAL, rationale="照抄"), dict(FINAL, explanation="故选 A"))
        response = TestClient(main.app).post("/quiz/variant", json={"question": ORIGINAL})
        self.assertEqual(422, response.status_code)
        self.assertEqual(len(self.calls), 2)
        self.assertIn("照抄母题", self.calls[1][2]["instructions"])
        self.assertIn("答案与解析结论冲突", response.json()["detail"])
