import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from fastapi import HTTPException
from lxml import etree
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import quiz_design as design
import quiz_media
import quiz_variant_agent as agent
from quiz_render import render_quiz_paper_docx


def read_paper(content):
    with ZipFile(io.BytesIO(content)) as archive:
        root = etree.fromstring(archive.read("word/document.xml"))
        pictures = [archive.read(n) for n in archive.namelist() if n.startswith("word/media/")]
    return root, "".join(root.itertext()), pictures


class PaperTest(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(quiz_media, "IMAGES", folder))
        Image.new("RGB", (2000, 500), "blue").save(folder / "stem.png")
        Image.new("RGB", (120, 120), "red").save(folder / "teacher.png")
        self.stem = (folder / "stem.png").read_bytes()
        self.solution = (folder / "teacher.png").read_bytes()
        self.paper = dict(title="期末测试", grade="七年级上", questions=[
            dict(type="open", score=8, stem="（2025·杭州期末）求 $x+1$。\n| 数 | 值 |\n| --- | --- |\n| $x$ | 1 |\n"
                 "![配图](/api/quiz/media/images/stem.png)", images=["stem.png"],
                 subQuestions=[dict(stem="写出步骤", answers=["隐含答案"])],
                 answers=["答案私有值"], explanation=r"解析私有值 $$\frac{4}{2}$$",
                 knowledgePoints=["知识点私有值"], explanationImages=["teacher.png"]),
            dict(type="single", score=3, stem="选择正确的结果。", options=list("甲乙丙丁"),
                 answers=["B"], explanation="故选：B", knowledgePoints=["运算顺序"])])

    def test_student(self):
        xml, text, images = read_paper(render_quiz_paper_docx(self.paper))
        self.assertTrue(xml.findall(".//{*}oMath"))
        self.assertEqual(1, len(xml.findall(".//{*}tbl")))
        self.assertEqual([self.stem], images)
        extent = xml.find(".//{*}extent")
        self.assertLessEqual(int(extent.get("cx")), 16 * 360000)
        self.assertEqual(int(extent.get("cy")) * 4, int(extent.get("cx")))
        for token in ("答案", "解析", "知识点", "私有值", "杭州", ".png", "运算顺序"):
            self.assertNotIn(token, text)
        for token in ("班级", "学号", "得分", "一、解答题", "二、选择题", "2．", "写出步骤"):
            self.assertIn(token, text)

    def test_teacher_with_and_without_stem(self):
        for show in (True, False):
            xml, text, images = read_paper(render_quiz_paper_docx(self.paper, False, show))
            self.assertIn(self.solution, images)
            self.assertEqual(show, self.stem in images)
            self.assertEqual(show, "选择正确的结果" in text)
            self.assertTrue(xml.findall(".//{*}oMath"))
            for token in ("（教师答案解析版）", "【答案】", "【解析】", "【知识点】",
                          "答案私有值", "解析私有值", "知识点私有值"):
                self.assertIn(token, text)

    def test_reading_and_writing(self):
        reading = dict(type="composite", score=6, stem="【甲】\n第一段\n【乙】第二段\n【材料一】\n"
                       "| 天气 | 日期 |\n| --- | --- |\n| 晴 | 周一 |\n![图](stem.png)",
                       images=["stem.png"], explanationImages=["teacher.png"], knowledgePoints=["秘密考点"],
                       answers=["整组答案"], explanation="整组解析", subQuestions=[
                           dict(no=8, type="single", score=2, stem="选择天气", options=["晴", "雨"],
                                answers=["A"], explanation="秘密依据"),
                           dict(no=9, type="open", score=4, stem="描述景物", answers=["秘密答案"],
                                explanation="秘密解析")])
        essay = dict(type="essay", score=50, stem="写一篇校园随笔。\n不少于600字。",
                     answers=["秘密范文"], explanation="秘密立意", knowledgePoints=["写作"])
        paper = dict(subject="初中语文", questions=[reading, essay])
        xml, text, images = read_paper(render_quiz_paper_docx(paper))
        self.assertEqual(1, len(xml.findall(".//{*}tbl")))
        self.assertEqual([self.stem], images)
        for token in ("【甲】", "第一段", "【乙】", "【材料一】", "周一", "（1）", "2 分", "B．雨",
                      "（2）", "4 分", "描述景物", "___________", "校园随笔", "600字", "字数约"):
            self.assertIn(token, text)
        for token in ("秘密", "答案", "解析", "范文", "知识点"):
            self.assertNotIn(token, text)
        for show in (True, False):
            _, text, images = read_paper(render_quiz_paper_docx(paper, False, show))
            self.assertEqual(show, self.stem in images)
            self.assertEqual(show, "第一段" in text)
            self.assertIn(self.solution, images)
            for label in ("【答案】", "【解析】", "【知识点】"):
                self.assertEqual(2, text.count(label))
            for token in ("秘密依据", "秘密答案", "秘密解析", "秘密考点", "【审题与解析】秘密立意", "【参考范文】秘密范文"):
                self.assertIn(token, text)
            self.assertNotIn("整组", text)

    def test_image_path(self):
        self.paper["questions"][0]["images"] = ["../teacher.png"]
        with self.assertRaises(HTTPException):
            render_quiz_paper_docx(self.paper)


class MathTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.object(design, "MODE", "model"))
        self.model = self.enterContext(patch.object(design, "generate_json"))
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(quiz_media, "IMAGES", folder))
        Image.new("RGB", (80, 40), "blue").save(folder / "a.png")
        self.enterContext(patch.object(agent, "MODE", "model"))
        self.variant = self.enterContext(patch.object(agent, "generate_json"))
        self.q = dict(type="single", stem="如图，计算 $1+1$。", score=3, images=["a.png"],
                      options=["1", "2", "3", "4"], answers=["B"], explanation="故选：B",
                      knowledgePoints=["有理数加法"])

    async def test_variant_review_and_images(self):
        changed = dict(self.q, stem="如图，计算 $1+2$。", answers=["C"], images=["fake.png"])
        self.variant.side_effect = [agent.VariantTurn(result=dict(changed, rationale="改加数", explanation=explanation))
                                    for explanation in (changed["explanation"], "所以故选：$C$")]
        result = await design.generate_variant(self.q)
        self.assertEqual(2, self.variant.await_count)
        self.assertIn("答案与解析结论冲突", self.variant.await_args.args[1])
        self.assertEqual(["a.png"], result["images"])
        self.assertEqual(["C"], result["answers"])

    async def test_conflict_rejected_after_one_retry(self):
        conflict = agent.VariantOutput(**dict(self.q, stem="计算 $1+2$", answers=["C"]), rationale="改加数")
        self.variant.return_value = agent.VariantTurn(result=conflict)
        with self.assertRaises(HTTPException) as error:
            await design.generate_variant(self.q)
        self.assertEqual(422, error.exception.status_code)
        self.assertEqual(2, self.variant.await_count)

    async def test_enrich_locked(self):
        original = dict(self.q, explanation="", needsExplanation=True, id="old", fingerprint="abc")
        self.model.return_value = design.Explanation(stem="替换", answers=["C"], images=[],
                                                     explanation="计算得 $2$，故选B", knowledgePoints=["加法"])
        result = await design.enrich_question_explanation(original)
        self.assertEqual(dict(original, needsExplanation=False, explanation="计算得 $2$，故选B",
                              knowledgePoints=["加法"]), result)

    async def test_fill(self):
        self.model.return_value = design.QuizSet(questions=[dict(self.q, stem="计算 $3-1$", images=[])])
        result = await design.fill_gap_questions("初中数学", "七年级上", ["有理数加法"], "single",
                                                 1, "进阶", 4, [self.q] * 4)
        self.assertEqual(3, len(self.model.await_args.args[0]["sampleQuestions"]))
        self.assertEqual(4, result[0]["score"])
        self.assertEqual("进阶", result[0]["difficulty"])

    async def test_enrich_missing_subquestion(self):
        part = dict(no=1, type="open", stem="概括情节", options=[], score=3, answers=["原答案"], explanation="原解析")
        original = dict(type="composite", score=5, stem="原文", answers=["原答案", "第二问"],
                        subQuestions=[part, dict(part, no=2, score=2, stem="说明理由", answers=["第二问"], explanation="")])
        self.model.return_value = design.PartExplanations(explanations=["不覆盖", "补充分析"], knowledgePoints=["概括"])
        result = await design.enrich_question_explanation(original)
        self.assertEqual([p["explanation"] for p in result["subQuestions"]], ["原解析", "补充分析"])
        self.assertEqual(result["subQuestions"][1]["answers"], ["第二问"])
        self.assertEqual(original["subQuestions"][1]["explanation"], "")

    async def test_fill_and_enrich_review(self):
        item = dict(self.q, stem="（1）求和（2）核对结果", subQuestions=["旧题"], options=["1", "2"])
        self.model.side_effect = [
            design.QuizSet(questions=[dict(item, explanation="题干有误")]),
            design.QuizSet(questions=[item]),
            design.Explanation(explanation="因此选 A。", knowledgePoints=["加法"]),
            design.Explanation(explanation="因此选 B。", knowledgePoints=["加法"]),
        ]
        filled = await design.fill_gap_questions("数学", "", [], "single", 1, "基础", 3, [])
        self.assertEqual(filled[0]["subQuestions"], [])
        self.assertIn("题干有误", self.model.await_args.args[1])
        enriched = await design.enrich_question_explanation(dict(item, images=["a.png", "../x.png"]))
        self.assertIn("答案与解析结论冲突", self.model.await_args.args[1])
        self.assertEqual(enriched["images"], ["a.png"])
        self.assertEqual(enriched["subQuestions"], [])
        self.assertEqual(enriched["answers"], ["B"])

    async def test_demo_preserves_original(self):
        with patch.object(design, "MODE", "demo"), patch.object(agent, "MODE", "demo"):
            self.assertEqual(self.q, await design.generate_variant(self.q))
            self.assertEqual(self.q, await design.enrich_question_explanation(self.q))
            self.assertEqual([], await design.fill_gap_questions("数学", "", [], "single", 2, "基础", 3, []))
            self.model.assert_not_called()
            self.variant.assert_not_called()

    def test_legacy_and_math_delimiters(self):
        items = [design.sample_item(kind, 4) for kind in design.TYPES]
        design.validate_questions(items, dict.fromkeys(design.TYPES, 1))
        for stem in ("$x", "$$x$", "$x$$y"):
            with self.assertRaises(HTTPException):
                design.validate_questions([design.Question(**dict(self.q, stem=stem))], {"single": 1})


if __name__ == "__main__":
    unittest.main()
