import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from test_quiz_docx_parser import IMAGE, make_doc, p, png
from import_quiz_bank import main
from quiz_chinese_parser import parse_chinese_docx, parse_chinese_paper_blueprint
from quiz_docx_parser import parse_quiz_docx


def paragraphs(*lines):
    return "".join(map(p, lines))


def drawing(prop, rid="pic"):
    return (f'<w:r><w:drawing><wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
            f'<wp:docPr {prop}/><a:blip r:embed="{rid}"/></wp:inline></w:drawing></w:r>')


class ChineseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "专题01 语言运用" / "初一语文上册期中（解析版）.docx"
        self.path.parent.mkdir()
        self.media = self.root / "media"

    def parse(self, body, images=None):
        make_doc(self.path, body, images)
        return parse_chinese_docx(self.path, self.media)

    def test_basic_and_tags(self):
        result = self.parse(paragraphs(
            "七年级语文上册期中卷", "一、基础积累",
            "1. 下列注音正确的一项是（ ）（2分）", "A．春 B．夏 C．秋 D．冬",
            "【答案】Ｂ【解析】本题考查字音、字音。",
            "2、默写古诗文（5分）", "（1）春眠不觉晓，______。", "【答案】处处闻啼鸟",
            "3. 名著阅读。说说你对人物的看法。", "【答案】坚持不懈。"))
        self.assertFalse(result["rejected"])
        self.assertEqual((result["subject"], result["grade"], result["paperCategory"]), ("初中语文", "七年级上", "期中"))
        a, b, c = result["questions"]
        self.assertEqual((a["type"], a["answers"], a["score"]), ("single", ["B"], 2))
        self.assertEqual(a["options"], list("春夏秋冬"))
        self.assertEqual(a["knowledgePoints"], ["字音", "语言运用"])
        self.assertEqual((b["type"], b["score"]), ("blank", 5))
        self.assertIn("古诗文默写", b["knowledgePoints"])
        self.assertEqual(c["type"], "open")
        self.assertIn("名著阅读", c["knowledgePoints"])

    def test_grouped_answers_and_conflict(self):
        data = self.parse(paragraphs(
            "二、文言文阅读", "（一）阅读文言文，完成3—4题。（共7分）", "【甲】甲文", "【乙】乙文",
            "4．选择正确解释（3分） A.甲 B.乙 C.丙 D.丁", "5. （2分）请翻译。（4分）",
            "【答案】4．A 5. 翻译内容", "【解析】4. 解释字义", "5．本题考查文言翻译。"))
        self.assertFalse(data["rejected"])
        item, = data["questions"]
        self.assertEqual(item["type"], "composite")
        self.assertEqual(item["score"], 7)
        self.assertTrue(item["warnings"])
        self.assertIn("【甲】甲文\n【乙】乙文", item["stem"])
        self.assertNotIn("请翻译", item["stem"])
        self.assertEqual(item["answers"], ["4. A", "5. 翻译内容"])
        self.assertIn("文言翻译", item["knowledgePoints"])
        self.assertIn("文言文阅读", item["knowledgePoints"])
        a, b = item["subQuestions"]
        self.assertEqual((a["no"], a["answers"], a["explanation"]), (4, ["A"], "解释字义"))
        self.assertEqual((b["no"], b["answers"], b["explanation"]), (5, ["翻译内容"], "本题考查文言翻译。"))

    def test_poem_parentheses_and_plain_answer_numbers(self):
        data = self.parse(paragraphs(
            "二、古诗文积累与阅读", "8. 古诗词默写。", "（1）春眠不觉晓，____。", "【答案】处处闻啼鸟",
            "9、阅读下面一首诗，完成小题。（6分）", "山中", "远山迎朝霞。",
            "（1）下列理解正确的一项是（ ） A．甲 B．乙", "（2）分析意象。",
            "【答案】1. B", "2. 朝霞", "【详解】1. 理由甲", "2. 理由乙"))
        blank, poem = data["questions"]
        self.assertEqual(blank["type"], "blank")
        self.assertEqual((poem["questionNo"], poem["score"]), (9, 6))
        self.assertEqual([(s["no"], s["answers"], s["explanation"]) for s in poem["subQuestions"]],
                         [(1, ["B"], "理由甲"), (2, ["朝霞"], "理由乙")])

    def test_framed_columns_before_answer(self):
        def frame(text, x):
            props = (f'<w:pPr><w:framePr w:x="{x}" w:y="4200"/>'
                     '<w:spacing w:before="100" w:line="200" w:lineRule="exact"/></w:pPr>')
            return p(text).replace("<w:p>", "<w:p>" + props)

        data = self.parse(p("1. 选择正确的一项。") +
                          "".join(frame(s, 100) for s in ["A.春", "B.夏", "【答案】A"]) +
                          frame("花", 1200) + frame("雨", 1200))
        q, = data["questions"]
        self.assertEqual(q["options"], ["春\n花", "夏\n雨"])
        self.assertEqual(q["answers"], ["A"])

    def test_open_multiple_prompts_and_missing_subanswer(self):
        data = self.parse(paragraphs(
            "1. 完成语段任务。", "（1）拟题。（2分）", "【答案】春日", "【解析】点题",
            "（2）说说理由。（3分）", "【答案】呼应", "【解析】首尾呼应",
            "二、现代文阅读", "一篇文章", "2. 说说标题的作用。", "3. 赏析。", "【答案】2. 线索"))
        q, = data["questions"]
        self.assertEqual((q["type"], q["score"]), ("open", 5))
        self.assertIn("说说理由", q["stem"])
        self.assertNotIn("说说理由", q["explanation"])
        rejected, = data["rejected"]
        self.assertIn("第3题缺少答案", rejected["reasons"])

    def test_per_question_and_late_material(self):
        data = self.parse(paragraphs(
            "二、现代文阅读", "阅读下面文章，完成10-11题。", "原文内容。",
            "10. 作者是谁？（2分）【答案】甲【详解】署名甲",
            "11. 比较两文。", "【链接材料一】", "链接原文。", "【链接材料二】另文。",
            "【答案】不同", "【解析】文体不同"))
        item, = data["questions"]
        a, b = item["subQuestions"]
        self.assertEqual((a["answers"], b["answers"]), (["甲"], ["不同"]))
        self.assertEqual((a["explanation"], b["explanation"]), ("署名甲", "文体不同"))
        self.assertEqual(b["stem"], "比较两文。")
        self.assertIn("【链接材料一】\n链接原文。\n【链接材料二】另文。", item["stem"])
        self.assertEqual(item["score"], a["score"] + b["score"])
        self.assertIn("11. 文体不同", item["explanation"])

    def test_picture_metadata_table_and_diagram(self):
        table = ("<w:tbl><w:tr><w:tc>" + p("途径") + "</w:tc><w:tc>" + p("占比") +
                 "</w:tc></w:tr><w:tr><w:tc>" + p("报纸") + "</w:tc><w:tc>" + p("37%") + "</w:tc></w:tr></w:tbl>")
        diagram = png("green", (500, 200))
        vml = '<w:r><w:pict><v:imagedata r:id="pic" o:title="学科网"/></w:pict></w:r>'
        body = (p("七年级语文上册期中卷", IMAGE) + p("三、非连续性文本阅读") +
                p("【材料一】", drawing('descr="学科网"') + drawing('name="ZxxK"') + vml) +
                table + p("【材料二】传播途径图") + p("更多资料添加微信号：示例") +
                p("", drawing('name="统计图"', "graph")) +
                paragraphs("12．比较两组数据。", "【答案】报纸占37%。"))
        data = self.parse(body, {"graph": diagram})
        item, = data["questions"]
        self.assertEqual(data["watermarkStats"], {"description": 3, "title": 1})
        self.assertIn("| 途径 | 占比 |\n| --- | --- |\n| 报纸 | 37% |", item["stem"])
        self.assertIn("非连续性文本", item["knowledgePoints"])
        name = hashlib.sha256(diagram).hexdigest() + ".png"
        self.assertEqual(item["images"], [name])
        self.assertEqual(list(self.media.iterdir()), [self.media / name])
        self.assertEqual((self.media / name).read_bytes(), diagram)

    def test_essay_forms(self):
        for title, prompt, answer, score in [
            ("三、题目：我心中的____", "补全题目。", "【范文】文章甲\n第二段【点评】生动", 50),
            ("四、写作（55分）", "24. 按要求作文。阅读材料，写一篇文章。", "【答案】文章乙", 55),
        ]:
            with self.subTest(title=title):
                data = self.parse(paragraphs(title, prompt, "要求：不少于600字。", answer,
                                             "【解析】审题与立意", "1.选材", "2.构思"))
                item, = data["questions"]
                self.assertEqual((item["type"], item["score"]), ("essay", score))
                self.assertIn("不少于600字", item["stem"])
                self.assertNotIn("文章甲", item["stem"])
                self.assertIn("2.构思", item["explanation"])
                self.assertIn("写作", item["knowledgePoints"])
                if score == 50:
                    self.assertIn("我心中的____", item["stem"])
                    self.assertEqual(item["answers"], ["文章甲\n第二段"])
                    self.assertIn("生动", item["explanation"])
                else:
                    self.assertEqual((item["questionNo"], item["answers"]), (24, ["文章乙"]))

    def test_numbering_and_blueprint(self):
        make_doc(self.path, paragraphs("一、古诗鉴赏", "春日", "日照山河。") +
                 p("描绘画面。（2分）", auto=True) + p("抒发什么情感？", auto=True))
        with ZipFile(self.path, "a") as archive:
            archive.writestr("word/numbering.xml", """
            <w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
              <w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:start w:val="1"/>
              <w:numFmt w:val="decimal"/><w:lvlText w:val="%1．"/></w:lvl></w:abstractNum>
              <w:num w:numId="1"><w:abstractNumId w:val="0"/>
              <w:lvlOverride w:ilvl="0"><w:startOverride w:val="10"/></w:lvlOverride></w:num>
            </w:numbering>""")
        self.assertFalse(parse_chinese_docx(self.path)["questions"])
        data = parse_chinese_paper_blueprint(self.path)
        item, = data["sections"][0]["questions"]
        self.assertEqual([s["no"] for s in item["subQuestions"]], [10, 11])
        self.assertEqual(item["answers"], [])
        self.assertIn("古诗鉴赏", item["knowledgePoints"])
        self.assertEqual([q["questionNo"] for q in parse_quiz_docx(self.path)["rejected"]], [10, 11])

    def test_reject_invalid(self):
        data = self.parse(paragraphs("一、选择题", "1. A.甲 B.乙【答案】A", "2. 选择 A.甲 C.乙【答案】A",
                                     "3. 选择 A.甲 B.乙【答案】AB", "二、填空题", "4. 默写____",
                                     "三、现代文阅读", "原文，没有小题。", "四、写作", "按要求作文。【解析】审题"))
        self.assertFalse(data["questions"])
        self.assertEqual(len(data["rejected"]), 6)
        for item, reason in zip(data["rejected"], ["题干", "选项", "单选", "答案", "无有效小题", "范文"]):
            self.assertIn(reason, "".join(item["reasons"]))

    def test_local_export_and_mock_upload(self):
        make_doc(self.path, p("一、现代文阅读") + p("原文") + p("1. 看图", IMAGE)
                 + p("【答案】示例") + p("【解析】见图", IMAGE) + p("二、作文") + p("题目：春【范文】春天来了。"))
        out, report = self.root / "data.jsonl", self.root / "report.json"
        with patch("import_math_bank._post") as post:
            args = ["--subject", "初中语文", "--limit", "1", "--dry-run", "--source", str(self.root)]
            self.assertEqual(main(args + ["--out", str(out), "--report", str(report)]), 0)
            post.assert_not_called()
            self.assertEqual(json.loads(report.read_text("utf8"))["summary"]["accepted"], 2)
            batches = []

            def fake_post(endpoint, body, *args):
                if endpoint.endswith("/login"):
                    return {"token": "test"}
                if endpoint.endswith("/upload"):
                    return {"asset": "diagram", "url": "/diagram"}
                batches.append(list(body["items"]))
                return {"total": 1, "inserted": 1}

            post.side_effect = fake_post
            self.assertEqual(main(["--subject", "初中语文", "--input-jsonl", str(out),
                                   "--password", "fake", "--batch-size", "1"]), 0)
            self.assertEqual(post.call_count, 4)
            sub = batches[0][0]["subQuestions"][0]
            self.assertIn("/diagram", sub["stem"])
            self.assertIn("/diagram", sub["explanation"])
            self.assertEqual(batches[1][0]["type"], "essay")
