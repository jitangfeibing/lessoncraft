import asyncio
import io
import json
import tempfile
import unittest
from pathlib import Path
from time import monotonic
from unittest.mock import patch
from xml.etree import ElementTree as ET

from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

import ppt_client
import slide_api
import slide_design
import text_recognition
from slide_layout import export_slides, fallback_svg
from slide_models import Slide, SlideImageSlot, TEMPLATE_ALIASES, TEMPLATES, get_template
from svg_pptx import (
    SVG_NS, _path_parts, check_svg_quality, compile_svg_to_slide, extract_svg_texts, normalize_model_svg,
    patch_svg_texts, sanitize_svg,
)


class SlideBatchBTests(unittest.TestCase):
    def test_template_library_previews_and_aliases(self):
        self.assertEqual(len(TEMPLATES), 18)
        response = slide_api.templates()
        self.assertNotRegex(json.dumps(response, ensure_ascii=False).lower(), r"source|github")
        previews = []
        for item in response["templates"]:
            self.assertEqual(item["preview"], item["previews"][0])
            self.assertEqual(len(set(item["previews"])), 3)
            self.assertEqual(len(item["colors"]), 10)
            for svg in item["previews"]:
                self.assertEqual(ET.fromstring(svg).get("viewBox"), "0 0 1280 720")
                self.assertEqual(check_svg_quality(svg), [], item["id"])
                previews.append(svg)
        self.assertEqual(len(set(previews)), 54)
        self.assertEqual(len({item["category"] for item in TEMPLATES}), 6)
        for old, resolved in TEMPLATE_ALIASES.items():
            self.assertEqual(get_template(old)["id"], resolved)

    def test_svg_normalization_and_safety(self):
        schema = f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{{}}</svg>'
        text = """<text x="72" y="170" style="font-family:'Microsoft YaHei', 'Noto Sans CJK SC', sans-serif;
                    font-size:28px; fill:#123456; opacity:75%">观察与解释</text>"""
        geometry = '<path d="M72 207 H414" fill="transparent" stroke="#123456" stroke-linecap="round" opacity=".5"/>'
        svg = schema.format(text + geometry)
        self.assertEqual(check_svg_quality(svg), [])
        normalized = sanitize_svg(svg)
        self.assertIn('font-family="Microsoft YaHei, Noto Sans CJK SC, sans-serif"', normalized)
        self.assertIn('opacity="0.75"', normalized)
        self.assertIn('fill="none"', normalized)
        self.assertIn('stroke-linecap="round"', normalized)
        for notice, unsafe in [
            ("SVG 格式错误", "<svg><text></svg>"),
            ("禁用 SVG 元素", schema.format(text + '<script>bad</script>')),
            ("外部画笔", schema.format(text + '<rect style="fill:url(https://example.invalid/a)"/>')),
            ("ASSET:", schema.format(text + '<image href="https://example.invalid/test.png"/>')),
            ("空文字", schema.format('<text x="72" y="120"/>')),
        ]:
            self.assertIn(notice, " ".join(check_svg_quality(unsafe)))

    def test_markdown_namespaces_normalize_before_quality_and_export(self):
        xlink = "http://www.w3.org/1999/xlink"
        source = (f'<svg xmlns="[{SVG_NS}]({SVG_NS})" xmlns:xlink=\'[{xlink}]({xlink})\' viewBox="0 0 1280 720">'
                  f'<text x="72" y="110">xmlns="[{SVG_NS}]({SVG_NS})"</text>'
                  '<image x="650" y="200" width="320" height="250" xlink:href="ASSET:demo_png.png"/></svg>')
        with self.subTest("Markdown namespaces"):
            self.assertEqual(check_svg_quality(source), [])
            self.assertIn('href="ASSET:demo_png.png"', sanitize_svg(source))
            recovered = normalize_model_svg("课件：\n" + source, "F5F1E7")
            self.assertEqual(ET.fromstring(recovered).tag, f"{{{SVG_NS}}}svg")
            self.assertEqual(check_svg_quality(recovered), [])
            text_node = extract_svg_texts(recovered)[0]["text"]
            self.assertEqual(text_node, f'xmlns="[{SVG_NS}]({SVG_NS})"')
            slide = compile_svg_to_slide(Presentation(), source)
            self.assertTrue(any(shape.shape_type == MSO_SHAPE_TYPE.TEXT_BOX and shape.text == text_node
                                for shape in slide.shapes))
        with self.subTest("HTTPS and safety"):
            https_root = source.replace(f'[{SVG_NS}]({SVG_NS})', SVG_NS.replace("http:", "https:"), 1)
            self.assertEqual(check_svg_quality(https_root), [])
            labeled_root = source.replace(f'[{SVG_NS}]({SVG_NS})', f'[SVG namespace]({SVG_NS})', 1)
            self.assertEqual(check_svg_quality(labeled_root), [])
            self.assertIn("图片只能引用 ASSET: 资源", check_svg_quality(
                source.replace("ASSET:demo_png.png", "https://example.invalid/p.png"),
            ))
            foreign = source.replace(f'[{SVG_NS}]({SVG_NS})', f'[{SVG_NS}](https://example.invalid/svg)', 1)
            self.assertIn("根节点必须是 SVG", check_svg_quality(foreign))

    def test_smooth_curves_and_elliptical_arcs_export_as_freeforms(self):
        paths = [
            "M80 180 C110 120 150 120 180 180 S250 240 280 180 s70 -60 100 0",
            "M80 280 Q130 215 180 280 T280 280 t100 0",
            "M80 460 A50 35 0 01180 460 a50 35 0 10 100 0",
            "M420 460 A10 8 20 0 1 560 500 a0 20 0 0 1 30 10",
        ]
        shapes = "".join(f'<path d="{path}" fill="none" stroke="#272747" stroke-width="3"/>' for path in paths)
        svg = f'<svg viewBox="0 0 1280 720"><text x="72" y="85">曲线与椭圆弧</text>{shapes}</svg>'
        self.assertEqual(check_svg_quality(svg), [])
        presentation = Presentation()
        compile_svg_to_slide(presentation, svg)
        file = io.BytesIO()
        presentation.save(file)
        file.seek(0)
        slide = Presentation(file).slides[0]
        self.assertEqual(sum(shape.shape_type == MSO_SHAPE_TYPE.FREEFORM for shape in slide.shapes), len(paths))

    def test_smooth_control_points_and_arc_geometry(self):
        smooth = "M100 300 C140 250 150 320 200 300 S250 320 300 300 s50 20 100 0 L410 300 S440 300 470 300"
        explicit = ("M100 300 C140 250 150 320 200 300 C250 280 250 320 300 300 C350 280 350 320 400 300 "
                    "L410 300 C410 300 440 300 470 300")
        self.assertEqual(_path_parts(smooth), _path_parts(explicit))
        smooth = "M80 300 Q130 240 180 300 T280 300 t100 0 L410 300 T470 300"
        explicit = "M80 300 Q130 240 180 300 Q230 360 280 300 Q330 240 380 300 L410 300 Q410 300 470 300"
        self.assertEqual(_path_parts(smooth), _path_parts(explicit))
        semicircle = _path_parts("M100 150 A10 10 0 01200 150")[0][0]
        self.assertEqual(semicircle[-1], (200, 150))
        self.assertAlmostEqual(min(y for _, y in semicircle), 100)
        rotated = _path_parts("M130 150 A50 30 90 0 0 190 150")[0][0]
        self.assertAlmostEqual(max(y for _, y in rotated), 200)
        self.assertEqual(_path_parts("M100 150 a0 20 0 01100 0 a30 20 0 010 0"),
                         [([(100, 150), (200, 150)], False)])
        with self.assertRaises(ValueError):
            _path_parts("M100 150 A30 20 0 02 200 150")
        outside = '<svg><text x="72" y="100">示例</text><path d="M100 20 A50 50 0 01200 20"/></svg>'
        self.assertTrue(any("超出画布" in issue for issue in check_svg_quality(outside)))

    def test_fallback_layouts_and_native_pptx_round_trip(self):
        layouts = ("visual", "compare", "timeline", "mindmap", "cards", "infographic")
        template = get_template("chalk-studio")
        with tempfile.TemporaryDirectory() as directory, patch.object(ppt_client, "SLIDE_MEDIA_DIR", Path(directory)):
            buffer = io.BytesIO()
            Image.new("RGB", (24, 18), "#8cb6a4").save(buffer, format="PNG")
            asset = ppt_client.save_uploaded_image(buffer.getvalue())
            pages = []
            for layout in layouts:
                page = Slide(title="观察水量的变化", layout=layout, points=["记录水量", "标记刻度", "讨论变化"],
                             notes="提问学生怎样公平比较", tasks=["给出判断证据"],
                             images=[SlideImageSlot(slot="UPLOAD_1", asset=asset)] if layout == "visual" else [])
                svg = fallback_svg(template, page)
                self.assertEqual(slide_design._page_svg_issues(svg, page), [], layout)
                pages.append(page.model_copy(update={"svg": svg}))
            self.assertEqual(len({page.svg for page in pages}), len(layouts))
            edited = patch_svg_texts(pages[0].svg, {"t1": "核对刻度"})
            self.assertIn("核对刻度", [item["text"] for item in extract_svg_texts(edited)])
            pages[0].svg = edited
            output = io.BytesIO()
            export_slides(output, "实验记录", template["id"], pages, legacy_cover=False)
            output.seek(0)
            deck = Presentation(output)
            self.assertEqual(len(deck.slides), len(layouts))
            shapes = [shape for slide in deck.slides for shape in slide.shapes]
            self.assertTrue(any(shape.shape_type == MSO_SHAPE_TYPE.PICTURE for shape in shapes))
            self.assertTrue(any(shape.shape_type == MSO_SHAPE_TYPE.FREEFORM for shape in shapes))
            self.assertTrue(any(shape.shape_type == MSO_SHAPE_TYPE.TEXT_BOX and shape.text == "核对刻度" for shape in shapes))
            self.assertTrue(all(slide.notes_slide.notes_text_frame.text == "提问学生怎样公平比较" for slide in deck.slides))

    def test_executor_can_repair_twice_and_requires_assigned_image(self):
        template = get_template("ink-notes")
        page = Slide(title="档案关系", layout="mindmap", focus="证据链", points=["现象", "材料"],
                     images=[SlideImageSlot(slot="UPLOAD_1", asset="up_teacher.png")])
        correct = fallback_svg(template, page)
        missing = fallback_svg(template, page.model_copy(update={"images": []}))
        self.assertIn("缺少分配给本页的图片槽 UPLOAD_1", slide_design._page_svg_issues(missing, page))
        payloads = []
        outputs = iter([{"svg": "<svg><"}, {"svg": missing}, {"svg": correct}])

        def respond(prompt, payload, _deadline, **kwargs):
            self.assertIn(template["name"], prompt)
            self.assertIn("贝塞尔思维导图", prompt)
            self.assertIn("<path", prompt)
            self.assertEqual(kwargs["timeout"], 50)
            payloads.append(payload.copy())
            return next(outputs)

        with (patch.object(slide_design, "_json_prompt", side_effect=respond),
              patch.object(ppt_client, "log_generation")):
            result, warning = slide_design._execute_svg(0, page, template, {}, {}, {}, monotonic() + 360,
                                                        {"ready": True, "model": "mock"})
        self.assertEqual(warning, "")
        self.assertEqual(len(payloads), 3)
        self.assertIn("缺少分配给本页的图片槽 UPLOAD_1", payloads[2]["defects"])
        self.assertIn('href="ASSET:up_teacher.png"', result)

    def test_svg_examples_show_complete_canvas(self):
        for name in ("bars", "compare", "editorial", "mindmap", "timeline"):
            with self.subTest(component=name):
                root = ET.fromstring(slide_design._component(name))
                self.assertEqual(root.tag, "svg")
                self.assertEqual(root.get("viewBox"), "0 0 1280 720")

    def test_executor_accepts_wrapped_pages_and_preserves_background(self):
        template = get_template("ink-notes")
        page = Slide(title="档案关系", images=[SlideImageSlot(slot="SLOT_1")])
        background = '<rect width="1280" height="720" fill="#123456"/>'
        body = ('<text x="80" y="160">档案关系</text>'
                '<image x="700" y="200" width="400" height="300" href="ASSET:SLOT_1"/>')
        wrapped_svg = f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{background}{body}</svg>'
        cases = [
            ("fenced prose", f"下面是课件页：\n```svg\n{wrapped_svg}\n```\n图注在右侧。", "#123456"),
            ("outer element", f"<result><page>{wrapped_svg}</page></result>", "#123456"),
            ("group", f'<g xmlns="{SVG_NS}"><g>{body}</g></g>', "#" + template["colors"]["paper"]),
            ("group with background", f"```xml\n<g>{background}{body}</g>\n```", "#123456"),
            ("percentage background", f'<g><rect width="100%" height="100%" fill="#123456"/>{body}</g>', "#123456"),
            ("missing viewBox and namespace", f"<svg>{body}</svg>", "#" + template["colors"]["paper"]),
        ]
        for case, response, fill in cases:
            with (self.subTest(case=case), patch.object(slide_design, "_json_prompt", return_value={"svg": response}) as relay,
                  patch.object(ppt_client, "log_generation")):
                result, warning = slide_design._execute_svg(0, page, template, {}, {}, {}, monotonic() + 360,
                                                            {"ready": True, "model": "mock"})
                self.assertEqual(warning, "")
                self.assertEqual(relay.call_count, 1)
                root = ET.fromstring(result)
                self.assertEqual(root.tag, f"{{{SVG_NS}}}svg")
                self.assertEqual(root.get("viewBox"), "0 0 1280 720")
                backgrounds = [node.get("fill") for node in root.iter(f"{{{SVG_NS}}}rect")]
                self.assertEqual(backgrounds, [fill])
                self.assertEqual(slide_design._page_svg_issues(result, page), [])

    def test_executor_still_repairs_unsafe_or_incomplete_wrapped_pages(self):
        template = get_template("ink-notes")
        page = Slide(title="档案关系", images=[SlideImageSlot(slot="SLOT_1")])
        text = '<text x="80" y="160">档案关系</text>'
        picture = '<image x="700" y="200" width="400" height="300" href="ASSET:SLOT_1"/>'
        correct = f"<g>{text}{picture}</g>"
        cases = [
            (f"课件 <svg>{text}{picture}<script>bad</script></svg>", "禁用 SVG 元素"),
            (f"课件 <svg>{text}{picture}<g></svg>", "SVG 格式错误"),
            (f'<!DOCTYPE svg [<!ENTITY term "不允许的实体">]><svg>{text}{picture}</svg>', "禁止文档类型和实体声明"),
            (correct.replace("ASSET:SLOT_1", "https://example.invalid/test.png"), "图片只能引用 ASSET: 资源"),
            (correct.replace("ASSET:SLOT_1", "ASSET:SLOT_2"), "缺少分配给本页的图片槽 SLOT_1"),
            (correct.replace('x="80"', 'x="1350"'), "超出画布"),
            (correct.replace(">档案关系<", "><"), "空文字元素"),
            (correct.replace("<g>", '<svg viewBox="0 0 640 360">').replace("</g>", "</svg>"), "viewBox 必须是"),
        ]
        for unsafe, issue in cases:
            payloads = []

            def respond(_prompt, payload, *_args, **_kwargs):
                payloads.append(payload.copy())
                return {"svg": unsafe if len(payloads) == 1 else correct}

            with (self.subTest(issue=issue), patch.object(slide_design, "_json_prompt", side_effect=respond),
                  patch.object(ppt_client, "log_generation")):
                result, warning = slide_design._execute_svg(0, page, template, {}, {}, {}, monotonic() + 360,
                                                            {"ready": True, "model": "mock"})
                self.assertEqual(warning, "")
                self.assertEqual(len(payloads), 2)
                self.assertIn(issue, " ".join(payloads[-1]["defects"]))
                self.assertEqual(slide_design._page_svg_issues(result, page), [])

    def test_executor_retries_timed_out_socket_with_50_second_timeout(self):
        page = Slide(title="档案关系")
        template = get_template("ink-notes")
        svg = '<g><text x="80" y="160">档案关系</text></g>'
        response = (200, json.dumps({"choices": [{"message": {"content": json.dumps({"svg": svg})}}]}))
        with (patch.object(ppt_client, "llm_config", return_value=("https://relay.invalid", "mock-key", "mock")),
              patch.object(ppt_client, "_http_post_json", side_effect=[TimeoutError(), response]) as relay,
              patch.object(ppt_client, "log_generation")):
            result, warning = slide_design._execute_svg(0, page, template, {}, {}, {}, monotonic() + 360,
                                                        {"ready": True, "model": "mock"})
        self.assertEqual(warning, "")
        self.assertEqual([call.args[-1] for call in relay.call_args_list], [50, 50])
        self.assertEqual(check_svg_quality(result), [])

    def test_ocr_uses_webp_mime_for_vision(self):
        calls = []

        async def recognize(payload, history, guide):
            calls.append(payload["image"])
            yield "黑板记"
            yield "录"

        with (patch.object(text_recognition, "VISION_SUPPORTED", True),
              patch.object(text_recognition.os, "getenv", return_value=None),
              patch.object(text_recognition.teaching_chat, "model_reply", recognize)):
            self.assertEqual(asyncio.run(text_recognition.recognize_image(b"sample", ".webp")), "黑板记录")
        self.assertEqual(calls, ["data:image/webp;base64,c2FtcGxl"])


if __name__ == "__main__":
    unittest.main()
