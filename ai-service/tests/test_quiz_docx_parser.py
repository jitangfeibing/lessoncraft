import hashlib
import io
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

from lxml import etree as ET
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai-service"))
sys.path.insert(0, str(ROOT / "scripts"))

from import_math_bank import main
from mtef_latex import mtef_to_latex, omml_to_latex
from quiz_docx_parser import _knowledge, parse_paper_blueprint, parse_quiz_docx


def chars(text):
    return b"".join(b"\x02\x00\x83" + c.encode("utf-16le") for c in text)


def line(content):
    return b"\x01\x00" + content + b"\x00"


def template(kind, slots, variation=0):
    return bytes([3, 0, kind, variation, 0]) + slots + b"\0"


def stream(content):
    return b"\x05\x01\x00\x06\x09DSMT6\0\0\x0a" + line(content) + b"\0"


def power(exp):
    return template(28, b"\x0b\x01\x01" + line(exp)) + b"\x0a"


def compound(mtef, regular=False):
    """构造 CFB v3，短流首扇区故意放在末尾，防止按字节搜索误通过。"""
    end, free = 0xfffffffe, 0xffffffff
    raw = struct.pack("<HHII16x", 28, 0, 0xc3650002, len(mtef)) + mtef
    header = bytearray(512)
    header[:8] = bytes.fromhex("d0cf11e0a1b11ae1")
    struct.pack_into("<5H", header, 24, 62, 3, 0xfffe, 9, 6)
    struct.pack_into("<8I", header, 44, 1, 1, 0, 4096, end if regular else 2,
                     0 if regular else 1, end, 0)
    struct.pack_into("<109I", header, 76, 0, *([free] * 108))

    def entry(name, kind, index, size):
        buf = bytearray(128)
        label = (name + "\0").encode("utf-16le")
        buf[:len(label)] = label
        struct.pack_into("<HBBIII", buf, 64, len(label), kind, 1, free, free, 1 if kind == 5 else free)
        struct.pack_into("<IQ", buf, 116, index, size)
        return bytes(buf)

    def fat(ids):
        return struct.pack("<128I", *ids, *([free] * (128 - len(ids))))

    if regular:
        directory = entry("Root Entry", 5, end, 0) + entry("Equation Native", 2, 2, 4096)
        return header + fat([0xfffffffd, end, *range(3, 10), end]) + directory.ljust(512, b"\0") + raw.ljust(4096, b"\0")
    count = (len(raw) + 63) // 64
    assert 1 <= count <= 8
    directory = entry("Root Entry", 5, 3, count * 64) + entry("Equation Native", 2, count - 1, len(raw))
    mini = [*range(1, count - 1), end, 0] if count > 1 else [end]
    pool = raw.ljust(count * 64, b"\0")[64:] + raw[:64]
    return header + fat([0xfffffffd, end, end, end]) + directory.ljust(512, b"\0") + fat(mini) + pool.ljust(512, b"\0")


MATH = "http://schemas.openxmlformats.org/officeDocument/2006/math"
BASE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
OLE = """<w:r><w:object><v:shape><v:imagedata r:id="preview"/></v:shape>
<o:OLEObject ProgID="Equation.DSMT4" r:id="eq"/></w:object></w:r>"""
OMML = """<m:oMath><m:f><m:num><m:r><m:t>1</m:t></m:r></m:num>
<m:den><m:r><m:t>2</m:t></m:r></m:den></m:f></m:oMath>"""
IMAGE = '<w:r><w:drawing><a:blip r:embed="pic"/></w:drawing></w:r>'
TABLE = """<w:tbl><w:tr><w:tc><w:p><w:r><w:t>次数</w:t></w:r></w:p></w:tc>
<w:tc><w:p><w:r><w:t>数值</w:t></w:r></w:p></w:tc></w:tr>
<w:tr><w:tc><w:p><w:r><w:t>一</w:t></w:r></w:p></w:tc>
<w:tc><w:p>""" + OMML + """</w:p></w:tc></w:tr></w:tbl>"""


def png(color, size=(4, 4), mode="RGB"):
    buf = io.BytesIO()
    Image.new(mode, size, color).save(buf, format="PNG")
    return buf.getvalue()


def p(text, extra="", auto=False):
    numbering = '<w:pPr><w:numPr><w:numId w:val="1"/></w:numPr></w:pPr>' if auto else ""
    return f"<w:p>{numbering}<w:r><w:t>{text}</w:t></w:r>{extra}</w:p>"


def make_doc(path, body, images=None):
    xml = f"""<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
 xmlns:o="urn:schemas-microsoft-com:office:office" xmlns:v="urn:schemas-microsoft-com:vml"
 xmlns:m="{MATH}" xmlns:r="{BASE}" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
 <w:body>{body}</w:body></w:document>"""
    files = {
        "eq": ("embeddings/eq.bin", compound(stream(chars("x") + power(chars("2"))))),
        "bad": ("embeddings/bad.bin", compound(stream(b"\x30"))),
        "preview": ("media/image.wmf", b"MathType"),
        "pic": ("media/question.png", png("blue")),
        "other": ("media/solution.png", png("red")),
    }
    if images:
        files.update({rid: (f"media/{rid}.png", data) for rid, data in images.items()})
    rel_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
    rels = ET.Element("Relationships", xmlns=rel_ns)
    with ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", """<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
        <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
        <Default Extension="bin" ContentType="application/vnd.openxmlformats-officedocument.oleObject"/>
        <Default Extension="wmf" ContentType="image/x-wmf"/><Default Extension="png" ContentType="image/png"/>
        <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>""")
        z.writestr("_rels/.rels", f'<Relationships xmlns="{rel_ns}"><Relationship Id="rId1" Type="{BASE}/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", xml)
        for rid, (target, payload) in files.items():
            kind = "oleObject" if target.endswith(".bin") else "image"
            ET.SubElement(rels, "Relationship", Id=rid, Type=f"{BASE}/{kind}", Target=target)
            z.writestr("word/" + target, payload)
        z.writestr("word/_rels/document.xml.rels", ET.tostring(rels))


class FormulaTests(unittest.TestCase):
    def test_templates_and_real_sector_chains(self):
        frac = template(11, line(chars("3")) + line(chars("4")))
        absolute = template(4, line(chars("m")) + chars("\uec07\uec08"), 3)
        sub = template(27, line(chars("1")) + b"\x01\x01")
        cases = template(2, b"\x04\x00\x01\x01" + line(chars("x=1")) + line(chars("y=2")) + b"\0", 1)
        samples = [
            (chars("2") + frac, r"2\frac{3}{4}"),
            (chars("x") + power(absolute + chars("−1")), "x^{|m|-1}"),
            (template(1, line(chars("−3")), 3) + power(chars("3")), "(-3)^3"),
            (chars("3.27×10") + power(chars("9")), r"3.27\times10^9"),
            (chars("a") + sub, "a_1"),
            (template(10, line(frac) + b"\x01\x01"), r"\sqrt{\frac{3}{4}}"),
            (template(13, line(chars("AB"))), r"\overline{AB}"),
            (cases, r"\begin{cases}x=1\\y=2\end{cases}"),
        ]
        for content, expected in samples:
            for regular in (False, True):
                with self.subTest(expected=expected, regular=regular):
                    self.assertEqual(mtef_to_latex(compound(stream(content), regular)), (expected, []))

    def test_preferences_ruler_and_wmf(self):
        # EQN_PREFS 分别有奇数和偶数个半字节，后面是带制表位的 LINE。
        prefs = bytes.fromhex("12 00 08 21 2f 45 8f 44 2f 41 50 f4 10 0f 47 5f 41 50 f2 1f 00 00")
        records = prefs + bytes.fromhex("0a 01 02 01 00 84 03 02 04 86 12 22 2d") + chars("75") + b"\0\0"
        header = b"\x05\x01\x00\x06\x09DSMT6\0\x01"
        source = b"TeX Input Language\0-75\0"
        data = header + bytes([102, len(source)]) + source + records
        self.assertEqual(mtef_to_latex(compound(data)), ("-75", []))
        comment = b"AppsMFCC\x01\x00" + bytes(8) + b"INSI" + records
        wmf = struct.pack("<H", len(comment)) + comment
        self.assertEqual(mtef_to_latex(wmf, wmf=True), ("-75", []))
        self.assertTrue(mtef_to_latex(wmf[:-1], wmf=True)[1])

    def test_single_left_brace_is_not_an_empty_system(self):
        left = template(2, b"\x01\x01", 1)
        self.assertEqual(mtef_to_latex(stream(left)), (r"\{", []))

    def test_symbols(self):
        for c, name in zip("×÷≠≤≥±∠⊥∥△≅∼∵∴π", "times div neq le ge pm angle perp parallel triangle cong sim because therefore pi".split(), strict=True):
            self.assertEqual(mtef_to_latex(stream(chars(c))), ("\\" + name, []))
        self.assertEqual(mtef_to_latex(stream(chars("90°"))), (r"90^\circ", []))

    def test_omml(self):
        xml = f"""<m:oMath xmlns:m="{MATH}"><m:rad><m:e><m:sSup><m:e><m:r><m:t>x</m:t></m:r></m:e>
        <m:sup><m:r><m:t>2</m:t></m:r></m:sup></m:sSup></m:e></m:rad></m:oMath>"""
        self.assertEqual(omml_to_latex(ET.fromstring(xml)), (r"\sqrt{x^2}", []))

    def test_corrupt_or_unknown(self):
        broken = compound(stream(chars("x")))
        struct.pack_into("<I", broken, 516, 1)
        for data in (broken, stream(b"\x31"), stream(chars("a"))[:-1], b"", b"\xd0\xcf"):
            latex, warnings = mtef_to_latex(data)
            self.assertFalse(latex)
            self.assertIn("MTEF", warnings[0])



class ParserTests(unittest.TestCase):
    def test_knowledge_cleans_prefixes_and_page_counts_before_deduplication(self):
        points = _knowledge(Path("第3章 一元一次方程（应用题）/测验.docx"),
                            "专题3.2-3.3解一元一次方程", "4.1.2 几何图形（本专题共64页）",
                            "本题考查第3章 一元一次方程（应用题）、几何图形（共20页）、（共20页）、-1的相反数。")
        self.assertEqual(points, ["一元一次方程（应用题）", "几何图形", "-1的相反数", "解一元一次方程"])
        self.assertEqual(_knowledge(Path("a.docx"), "", "-3.3", ""), [])
        self.assertEqual(_knowledge(Path("4.1.2 直线（共20页）/a.docx"), "专题4.1.2 直线", "", ""), ["直线"])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "第一章 有理数" / "七年级上期中（解析版）.docx"
        self.path.parent.mkdir()
        self.media = self.root / "media"

    def test_known_watermarks_and_text_strip_are_not_extracted(self):
        logos = {
            "logo": png("yellow", (162, 54)),
            "poster": png("white", (750, 1213)),
            "banner": png("orange", (218, 110)),
        }
        prefixes = dict(zip(logos.values(), (
            "ab8e14b3a9bcb80ee2939690",
            "9dcaa6c955c4aa487e113e54",
            "8f958c184455a16b2543ce54",
        ), strict=True))
        sha256 = hashlib.sha256

        def image_hash(data):
            if data in prefixes:
                return Mock(hexdigest=lambda: prefixes[data] + "0" * 40)
            return sha256(data)

        make_doc(self.path, p("一、解答题") +
                 p("1. 求角度", IMAGE.replace("pic", "logo") + IMAGE.replace("pic", "strip")) +
                 p("【答案】30°") +
                 p("【详解】由图得", IMAGE.replace("pic", "poster") + IMAGE.replace("pic", "banner")),
                 {**logos, "strip": png((0, 0, 0, 64), (247, 27), "RGBA")})
        with patch("quiz_docx_parser.hashlib.sha256", side_effect=image_hash):
            result = parse_quiz_docx(self.path, self.media)
        self.assertEqual(result["rejected"], [])
        question, = result["questions"]
        self.assertEqual((question["stem"], question["explanation"]), ("求角度", "由图得"))
        self.assertEqual((question["images"], question["explanationImages"]), ([], []))
        self.assertFalse(self.media.exists())

    def test_repetition_counts_distinct_questions_and_preserves_math_images(self):
        assets = {
            "decor": png("yellow", (162, 54)),
            "decor_copy": png("yellow", (162, 54)),
            "symbol": png("black", (42, 21)),
            "geometry": png("blue", (180, 140)),
        }

        def picture(rid):
            return IMAGE.replace("pic", rid)

        symbol = picture("symbol")
        decor = picture("decor")
        geometry = picture("geometry")
        make_doc(self.path, p("一、解答题") +
                 p("1. 观察", symbol + decor + geometry * 3) +
                 p("【答案】30°") + p("【详解】见图", decor + geometry) +
                 p("2. 观察", symbol + geometry) +
                 p("【答案】60°") + p("【详解】见图", picture("decor_copy")) +
                 p("二、解答题") +
                 p("1. 观察", symbol + decor) + p("【答案】90°"), assets)
        result = parse_quiz_docx(self.path, self.media)
        self.assertEqual(result["rejected"], [])
        first, second, third = result["questions"]
        symbol_name, geometry_name = [
            hashlib.sha256(assets[rid]).hexdigest() + ".png" for rid in ("symbol", "geometry")
        ]
        self.assertEqual([q["images"] for q in (first, second, third)],
                         [[symbol_name, geometry_name], [symbol_name, geometry_name], [symbol_name]])
        self.assertEqual([q["explanationImages"] for q in (first, second, third)],
                         [[geometry_name], [], []])
        self.assertEqual(third["stem"], f"观察![配图]({symbol_name})")
        self.assertEqual(second["explanation"], "见图")
        self.assertEqual({file.name: file.read_bytes() for file in self.media.iterdir()},
                         {symbol_name: assets["symbol"], geometry_name: assets["geometry"]})

    def test_paper(self):
        make_doc(self.path, "".join([
            p("七年级数学上册期中试卷"),
            p("一、选择题（本题共计 6 小题，每题 3 分，共计 18 分）"),
            p("1．（2020·福建七年级月考）若", OLE + "<w:r><w:t>等于</w:t></w:r>" + OMML + IMAGE),
            p("A.正数 B.负数"), p("C.零"), p("D.未知"), p("【答案】a"),
            p("二、填空题（每题4分）"), p("2、观察下表并填写____", IMAGE), TABLE,
            p("【答案】", OMML), p("【分析】观察"), p("【详解】推导", IMAGE.replace("pic", "other")),
            p("【解析】如下"), TABLE, p("【点睛】本题考查了有理数、绝对值，熟悉定义是关键。"),
            p("（本题共计1小题，每小题6分，共计6分）", auto=True),
            p("3. 计算", OLE), p("【答案】", OLE), p("【详解】计算过程"),
            p("解答题（每题8分）", auto=True), p("4. 推理【答案】成立【解析】理由"),
            p("（本题共计1小题，每题9分）", auto=True), p("5. 求证【答案】同上"),
            p("六、（本题共计1小题，每题12分）"), p("6. 最值【答案】3"),
        ]))
        result = parse_quiz_docx(self.path, self.media)
        self.assertEqual(result["rejected"], [])
        self.assertEqual(result["formulaStats"], {"ole": 3, "omml": 4})
        self.assertEqual(result["sections"][2]["title"][:2], "三、")
        first, blank, *others = result["questions"]
        self.assertEqual((first["grade"], first["paperCategory"]), ("七年级上", "期中"))
        self.assertEqual(first["originTag"], "2020·福建七年级月考")
        self.assertTrue(first["stem"].startswith(r"若$x^2$等于$\frac{1}{2}$![配图]"))
        self.assertEqual(first["options"], ["正数", "负数", "零", "未知"])
        self.assertEqual(first["answers"], ["A"])
        self.assertTrue(first["needsExplanation"])
        self.assertEqual(blank["type"], "blank")
        self.assertEqual(blank["score"], 4)
        self.assertEqual(blank["answers"], [r"$\frac{1}{2}$"])
        self.assertIn("| 次数 | 数值 |\n| --- | --- |", blank["stem"])
        self.assertIn(r"| 一 | $\frac{1}{2}$ |", blank["explanation"])
        self.assertIn("观察\n推导", blank["explanation"])
        self.assertEqual(blank["knowledgePoints"], ["有理数", "绝对值"])
        self.assertEqual(blank["images"], [hashlib.sha256(png("blue")).hexdigest() + ".png"])
        self.assertEqual(blank["explanationImages"], [hashlib.sha256(png("red")).hexdigest() + ".png"])
        self.assertEqual(len(list(self.media.iterdir())), 2)
        self.assertEqual([q["score"] for q in others], [6, 8, 9, 12])
        self.assertEqual([q["difficulty"] for q in others], ["基础", "进阶", "挑战", "挑战"])
        self.assertEqual(others[0]["answers"], ["$x^2$"])
        self.assertEqual(others[1]["explanation"], "理由")

    def test_multiple_and_fingerprints(self):
        make_doc(self.path, p("一、多项选择题") +
                 p("1. 问题 A.甲 B.乙 C.丙【答案】a、c") +
                 p("2. （2022·上海期末）问 题") + p("A．甲 B．乙 C．丙【答案】B") +
                 p("3. 问题 A.甲 B.乙 C.丁【答案】A"))
        a, b, c = parse_quiz_docx(self.path)["questions"]
        self.assertEqual(a["type"], "multiple")
        self.assertEqual(a["answers"], ["A", "C"])
        self.assertEqual(a["fingerprint"], b["fingerprint"])
        self.assertNotEqual(a["fingerprint"], c["fingerprint"])

    def test_rejections(self):
        make_doc(self.path, p("一、选择题") + p("1. 求值 A.甲【答案】A") +
                 p("2. 求值 A.甲 B.乙【答案】D") + p("3. A.甲 B.乙【答案】A") +
                 p("二、填空题") + p("4. ____【分析】无答案") +
                 p("5. 计算", OLE.replace('"eq"', '"bad"')) + p("【答案】1"))
        result = parse_quiz_docx(self.path)
        self.assertEqual(result["questions"], [])
        self.assertEqual(len(result["rejected"]), 5)
        for q, reason in zip(result["rejected"], ["选项不足", "字母越界", "缺少题干", "缺少答案", "公式"]):
            self.assertIn(reason, "".join(q["reasons"]))
        self.assertIn("未知 MTEF 记录", result["rejected"][-1]["warnings"][0])

    def test_mixed_topic(self):
        make_doc(self.path, p("专题01 数轴") + p("1.知识点定义") + p("题型1 数轴上的点") +
                 p("例1. 点A、B在数轴上，求距离【答案】2") +
                 p("【变式训练1】请选择 A.甲【答案】A") +
                 p("2. 选择 A.甲 B.乙") + p("【答案】解：计算后故选：B．", IMAGE))
        result = parse_quiz_docx(self.path)
        self.assertEqual(len(result["rejected"]), 1)
        a, b = result["questions"]
        self.assertEqual(a["type"], "open")
        self.assertIn("点A、B", a["stem"])
        self.assertEqual(b["answers"], ["B"])
        self.assertEqual(len(b["explanationImages"]), 1)
        self.assertIn("计算后", b["explanation"])

    def test_blueprint(self):
        make_doc(self.path, p("九年级下期末卷") + p("一、选择题（每题4分）") +
                 p("1．选择 A.甲 B.乙") + p("（本题共计1小题，共计9分）", auto=True) + p("2.求值", OLE))
        self.assertEqual(len(parse_quiz_docx(self.path)["rejected"]), 2)
        paper = parse_paper_blueprint(self.path)
        self.assertEqual(len(paper["sections"]), 2)
        self.assertEqual([x["questionNo"] for x in paper["questions"]], [1, 2])
        self.assertEqual(paper["questions"][1]["score"], 9)
        self.assertEqual(paper["questions"][1]["stem"], "求值$x^2$")

    def test_batch(self):
        make_doc(self.path, p("一、填空题") + p("1. 计算____", IMAGE) + p("【答案】1")
                 + p("【详解】见图", IMAGE) + p("2. 无答案"))
        for name in ("~$解析.docx", "解析.doc", "原卷.docx"):
            (self.root / name).touch()
        out, report = self.root / "out.jsonl", self.root / "report.json"
        args = ["--source", str(self.root), "--out", str(out), "--report", str(report),
                "--media-dir", str(self.media), "--grade", "七年级上"]
        self.assertEqual(main(args + ["--dry-run"]), 0)
        self.assertFalse(any(p.exists() for p in (out, report, self.media)))
        asset = hashlib.sha256(png("blue")).hexdigest()[:24] + ".png"
        url = "/api/quiz/media/images/" + asset
        imported = []

        def post(endpoint, body, token=None, content_type=None):
            if endpoint.endswith("/auth/login"):
                return {"token": "test-token"}
            self.assertEqual(token, "test-token")
            if endpoint.endswith("/quiz/media/upload"):
                self.assertIn(png("blue"), body)
                return {"asset": asset, "url": url}
            self.assertTrue(endpoint.endswith("/quiz/bank/import"))
            imported.extend(body["items"])
            return {"total": 1, "inserted": 1, "updated": 0, "skipped": 0}

        with patch("import_math_bank._post", side_effect=post) as requests:
            self.assertEqual(main(args + ["--password", "test-only"]), 0)
            self.assertEqual(main(["--input-jsonl", str(out), "--password", "test-only"]), 0)
            self.assertEqual(requests.call_count, 6)
        self.assertEqual(len(imported), 2)
        self.assertEqual(imported[0], imported[1])
        self.assertIn(url, imported[0]["stem"])
        self.assertEqual(imported[0]["images"], [asset])
        self.assertIn(url, imported[0]["explanation"])
        self.assertEqual(imported[0]["explanationImages"], [asset])
        self.assertEqual(json.loads(out.read_text("utf8"))["answers"], ["1"])
        data = json.loads(report.read_text("utf8"))
        self.assertEqual(data["summary"]["files"], 1)
        self.assertEqual(data["rejected"][0]["reasons"], ["缺少答案"])


if __name__ == "__main__":
    unittest.main()

