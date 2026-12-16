import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from docx import Document
from docx.oxml import parse_xml
from fastapi.testclient import TestClient
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main
import quiz_media
from quiz_blueprint import MAX_BYTES


def docx(*lines):
    doc = Document()
    for line in lines:
        if line == "图表":
            picture = io.BytesIO()
            Image.new("RGB", (20, 20), "blue").save(picture, "PNG")
            doc.add_picture(picture)
            doc.add_table(1, 2).cell(0, 0).text = "边长"
            doc.add_paragraph()._p.append(parse_xml(
                '<m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
                '<m:r><m:t>x</m:t></m:r></m:oMath>'))
        else:
            doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


class FromPaperTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(quiz_media, "IMAGES", self.folder))
        self.client = self.enterContext(TestClient(main.app))

    def upload(self, data, name="测试.DOCX"):
        return self.client.post("/quiz/parse-paper", files={"file": (name, data)})

    def test_original_and_solutions(self):
        papers = []
        for solutions in (False, True):
            response = self.upload(docx(
                "八年级下数学期末卷", "一、选择题（每题4分）", "1．选择偶数", "A．1 B．2 C．3 D．5",
                "【答案】B【点睛】本题考查了偶数。" if solutions else "",
                "二、（本题共计1小题，共计9分）", "2．如图求值", "图表",
                "【答案】4【解析】计算可得" if solutions else ""))
            self.assertEqual(200, response.status_code, response.text)
            paper = response.json()
            self.assertEqual(("八年级下数学期末卷", "初中数学", "八年级下", 13),
                             tuple(paper[k] for k in ("paperTitle", "subject", "grade", "totalScore")))
            self.assertEqual([4, 9], [s["score"] for s in paper["sections"]])
            a, b = paper["slots"]
            self.assertEqual(["1", "2", "3", "5"], a["options"])
            self.assertEqual(["B"] if solutions else [], a["answers"])
            self.assertEqual(["偶数"] if solutions else [], a["knowledgePoints"])
            self.assertEqual((2, 1, "open", "挑战"), (b["questionNo"], b["sectionIndex"], b["type"], b["difficulty"]))
            self.assertIn("$x$", b["stem"])
            self.assertIn("| 边长 |", b["stem"])
            self.assertTrue((self.folder / b["images"][0]).is_file())
            papers.append([a["fingerprint"], b["fingerprint"]])
        self.assertEqual(*papers)

    def test_numeric_answer_line_is_not_a_question(self):
        paper = self.upload(docx("数学练习", "学科：初中数学 年级：七年级上", "一、填空题（共2题，每题4分）",
                                 "1．计算2×4=___", "【答案】", "8．", "【解析】相乘。", "【知识点】乘法、运算",
                                 "2．计算3×3=___", "【答案】9")).json()
        self.assertEqual("七年级上", paper["grade"])
        self.assertEqual(2, len(paper["slots"]))
        self.assertEqual(["8．"], paper["slots"][0]["answers"])
        self.assertEqual(["乘法", "运算"], paper["slots"][0]["knowledgePoints"])
        self.assertEqual("相乘。", paper["slots"][0]["explanation"])

    def test_mixed_points(self):
        paper = self.upload(docx("一、解答题（共2题，共16分）", "1.（6 分）求值", "2.（本题10分）证明")).json()
        self.assertEqual([6, 10], paper["sections"][0]["scores"])
        self.assertEqual(16, paper["totalScore"])

    def test_chinese_subject_and_detection(self):
        data = docx("七年级上期末卷", "一、现代文阅读（共2小题，共6分）", "春日", "风吹过校园。",
                    "1. 描绘画面。（2分）", "2. 抒发什么情感？（4分）", "二、作文（50分）", "写一篇记叙文。")
        for params in ({}, {"subject": "初中语文"}):
            response = self.client.post("/quiz/parse-paper", params=params, files={"file": ("file.docx", data)})
            self.assertEqual(200, response.status_code, response.text)
            paper = response.json()
            self.assertEqual(("初中语文", 56), (paper["subject"], paper["totalScore"]))
            self.assertEqual(["composite", "essay"], [q["type"] for q in paper["slots"]])
            self.assertEqual(2, len(paper["slots"][0]["subQuestions"]))
            with patch.object(main, "generate_variant", return_value={}) as variant:
                for item in paper["slots"]:
                    self.assertEqual(200, self.client.post("/quiz/variant", json={"question": item}).status_code)
                self.assertEqual(2, variant.await_count)

    def test_chinese_reading_range_and_math_word_problem(self):
        paper = self.upload(docx("初中语文", "二、现代文阅读", "（一）阅读文章，完成15-16题。（6分）",
                                 "有一棵树。", "15. 概括。（2分）", "16. 评价。（4分）")).json()
        self.assertEqual(6, paper["totalScore"])
        self.assertEqual([15, 16], [part["no"] for part in paper["slots"][0]["subQuestions"]])
        math = self.upload(docx("七年级数学期中卷", "一、填空题", "1. 语文90分，数学80分，两科总分为____。")).json()
        self.assertEqual("初中数学", math["subject"])

    def test_without_answers_is_variant_source_only(self):
        item = self.upload(docx("一、填空题", "1. 求和____")).json()["slots"][0]
        with patch.object(main, "generate_variant", return_value=item) as variant:
            response = self.client.post("/quiz/variant", json={"question": item})
            self.assertEqual(200, response.status_code)
            variant.assert_awaited_once()
        self.assertEqual(422, self.client.post("/quiz/enrich", json={"question": item}).status_code)

    def test_invalid_files(self):
        for data, name, code in [(b"", "a.doc", 415), (b"x" * (MAX_BYTES + 1), "a.docx", 413),
                                 (b"bad", "a.docx", 422), (docx("通知"), "a.docx", 422),
                                 (docx("一、填空题（共3题）", "1．填空"), "a.docx", 422),
                                 (docx("一、解答题（共15分）", "1．（6分）求值"), "a.docx", 422)]:
            with self.subTest(name=name, code=code):
                self.assertEqual(code, self.upload(data, name).status_code)
