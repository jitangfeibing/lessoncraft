import base64
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from unittest.mock import patch
from xml.etree import ElementTree as ET

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from pptx import Presentation

import ppt_client
import slide_api
import slide_design
from slide_jobs import SlideJobStore
from slide_layout import export_slides
from slide_models import Slide
from svg_pptx import check_svg_quality, extract_svg_texts


OUTLINE = "# 蒸发\n## 蒸发条件\n- 观察现象\n## 实验\n- 记录水量\n## 分析\n- 比较记录\n## 小结\n- 解释结果"
OFFLINE = {"PPT_API_BASE_URL": "", "PPT_IMAGE_BASE_URL": "", "PPT_API_KEY": "", "PPT_IMAGE_API_KEY": ""}


def relay_json(content):
    if isinstance(content, dict):
        content = json.dumps(content, ensure_ascii=False)
    return 200, json.dumps({"choices": [{"message": {"content": content}}]}, ensure_ascii=False)


def client():
    app = FastAPI()
    app.include_router(slide_api.router)
    return TestClient(app)


def poll(api, job_id, headers, ready):
    deadline = monotonic() + 6
    snapshots = []
    while monotonic() < deadline:
        response = api.get(f"/slides/generate-jobs/{job_id}", headers=headers)
        response.raise_for_status()
        snapshot = response.json()
        snapshots.append(snapshot)
        if ready(snapshot):
            return snapshot, snapshots
        sleep(0.01)
    raise AssertionError("生成任务未在测试时限内到达预期状态")


class SlideBatchATests(unittest.TestCase):
    def test_sync_generation_remains_compatible_and_job_failure_is_reported(self):
        history = SlideJobStore(workers=1)
        self.addCleanup(history._pool.shutdown)
        with patch.dict(os.environ, OFFLINE), patch.object(slide_api, "slide_jobs", history), client() as api:
            legacy = api.post("/slides/generate-deck", json={"outline": [{"title": "示例", "keyPoints": ["观察"]}]})
            self.assertEqual(legacy.status_code, 200)
            self.assertEqual(len(legacy.json()["slides"]), 1)
            modern = api.post("/slides/generate-deck", json={"outlineMarkdown": OUTLINE})
            self.assertEqual(modern.status_code, 200)
            self.assertEqual(len(modern.json()["slides"]), 5)
            self.assertTrue(all(page["svg"] for page in modern.json()["slides"]))
            with patch.object(slide_design, "_local_svg", side_effect=RuntimeError("Authorization: Bearer hidden-worker")):
                started = api.post("/slides/generate-jobs", json={"outlineMarkdown": OUTLINE})
                failed, _ = poll(api, started.json()["jobId"], {}, lambda state: state["status"] != "running")
            self.assertEqual((failed["status"], failed["stage"]), ("failed", "failed"))
            self.assertTrue(failed["error"])
            self.assertNotIn("hidden-worker", json.dumps(failed))

    def test_job_publishes_pages_while_an_image_is_pending(self):
        release = Event()
        history = SlideJobStore(history_limit=1, workers=1)
        self.addCleanup(history._pool.shutdown)
        headers = {"X-Slide-Owner": "test-teacher"}

        def make_asset(index, image, *_):
            if index == 0:
                if not release.wait(7):
                    raise TimeoutError()
                raise RuntimeError("Bearer fake-job-token https://relay.invalid/private")
            return f"fake_{image.slot}.png"

        with (patch.dict(os.environ, OFFLINE), patch.object(slide_api, "slide_jobs", history),
              patch.object(ppt_client, "image_status", return_value={"ready": True, "model": "offline-image"}),
              patch.object(slide_design, "_generate_slot", side_effect=make_asset), client() as api):
            try:
                started = api.post("/slides/generate-jobs", headers=headers, json={"outlineMarkdown": OUTLINE})
                self.assertEqual(started.status_code, 202)
                self.assertEqual(started.json()["status"], "running")
                job_id = started.json()["jobId"]
                self.assertRegex(job_id, r"^[a-f0-9]{12,32}$")
                self.assertEqual(api.get(f"/slides/generate-jobs/{job_id}").status_code, 404)
                self.assertEqual(api.get("/slides/generate-jobs/not-valid", headers=headers).status_code, 404)
                self.assertEqual(api.post("/slides/generate-jobs", headers=headers, json={}).status_code, 503)
                live, earlier = poll(api, job_id, headers, lambda state: state["completedPages"] > 0)
                self.assertEqual(live["status"], "running")
                self.assertEqual(live["slides"][0]["renderState"], "pending")
                self.assertFalse(live["slides"][0]["svg"])
                self.assertTrue(any(page["renderState"] == "ready" and not check_svg_quality(page["svg"])
                                    for page in live["slides"][1:]))
            finally:
                release.set()
            done, later = poll(api, job_id, headers, lambda state: state["status"] != "running")
            progress = [state["progress"] for state in earlier + later]
            self.assertEqual(progress, sorted(progress))
            self.assertEqual((done["status"], done["stage"], done["progress"]), ("done", "done", 100))
            self.assertEqual((done["totalPages"], done["completedPages"]), (5, 5))
            self.assertEqual((done["totalImages"], done["completedImages"], done["failedImages"]), (3, 2, 1))
            self.assertTrue(all(page["renderState"] == "ready" and not check_svg_quality(page["svg"])
                                for page in done["slides"]))
            for stage in ("构思课件。", "生成教学配图。", "逐页绘制。", "整理课件。", "课件已生成。"):
                self.assertIn(stage, [event["message"] for event in done["events"]])
            failure = next(item for item in done["diagnostics"] if item["kind"] == "image")
            self.assertEqual((failure["pageId"], failure["pageIndex"], failure["slot"]),
                             (done["slides"][0]["id"], 0, "SLOT_1"))
            self.assertNotIn("fake-job-token", json.dumps(done["diagnostics"]))

            second = api.post("/slides/generate-jobs", headers=headers, json={"outlineMarkdown": OUTLINE}).json()
            self.assertEqual(api.get(f"/slides/generate-jobs/{job_id}", headers=headers).status_code, 404)
            poll(api, second["jobId"], headers, lambda state: state["status"] != "running")

    def test_delete_ninth_and_add_to_seventh_offline(self):
        pages = [{"id": str(i), "title": f"第 {i + 1} 张", "points": ["保留这个要点"]} for i in range(10)]
        variants = [
            "第九页删去，然后第七页增加一个小点，这样平衡一点",
            "删除第9页，然后给第7页添加一个要点：比较实验结果",
            "去掉第九页，第7页补充对照实验的条件",
        ]
        with patch.dict(os.environ, OFFLINE):
            for instruction in variants:
                with self.subTest(instruction=instruction):
                    result = slide_design.chat_edit_deck({"slides": pages, "instruction": instruction})
                    self.assertEqual([p["id"] for p in result["slides"]], [p["id"] for p in pages if p["id"] != "8"])
                    self.assertEqual(result["updatedIndices"], [6])
                    changed = result["slides"][6]
                    self.assertEqual(len(changed["points"]), 2)
                    self.assertIn(changed["points"][-1], " ".join(x["text"] for x in extract_svg_texts(changed["svg"])))
                    self.assertFalse(check_svg_quality(changed["svg"]))
            refused = slide_design.chat_edit_deck({"slides": pages[:1], "instruction": "删除第1页"})
            self.assertEqual(len(refused["slides"]), 1)
            self.assertIn("至少保留一页", " ".join(refused["warnings"]))
            unrelated = slide_design.chat_edit_deck({"slides": pages, "instruction": "删除第九页的配图"})
            self.assertEqual(len(unrelated["slides"]), 10)

    def test_model_structure_after_json_retry_uses_original_indices(self):
        calls = []
        supplied = {
            "deleteIndices": [8],
            "insertPages": [{"afterIndex": 8, "title": "新练习", "role": "练习", "layout": "practice", "points": ["分组练习"]}],
            "reorder": [6, 0, 1, 2, 3, 4, 5, 7, 9],
            "pages": [{"index": 6, "updates": {"points": ["原有要点", "补充要点"]}}],
        }

        def mock_relay(url, headers, payload, timeout):
            system, user = payload["messages"]
            if system["content"] == slide_design.EDIT_STRATEGIST_PROMPT:
                calls.append((json.loads(user["content"]), timeout))
                return relay_json('{"pages": [broken]}') if len(calls) == 1 else relay_json(supplied)
            return relay_json({"svg": ""})

        env = {**OFFLINE, "PPT_API_BASE_URL": "https://relay.invalid", "PPT_API_KEY": "fake-model-key-01"}
        pages = [{"id": str(i), "title": f"第 {i + 1} 张", "points": ["原有要点"]} for i in range(10)]
        with patch.dict(os.environ, env), patch.object(ppt_client, "_http_post_json", side_effect=mock_relay):
            response = slide_design.chat_edit_deck({
                "slides": pages, "instruction": "调整页序并增加练习", "sourceText": "DO_NOT_FORWARD_" * 1000,
            })
        self.assertEqual([timeout for _, timeout in calls], [90, 90])
        self.assertNotIn("sourceText", calls[0][0])
        self.assertEqual(set(calls[0][0]["pages"][0]), {"index", "title", "layout", "visibleText", "imageSlotCount"})
        self.assertTrue(response["structuralChanged"])
        self.assertEqual(response["updatedIndices"], [0, 8])
        self.assertEqual(response["slides"][0]["id"], "6")
        self.assertEqual(response["slides"][8]["title"], "新练习")
        self.assertEqual(response["slides"][9]["id"], "9")
        self.assertNotIn("8", [p["id"] for p in response["slides"]])

        output = io.BytesIO()
        export_slides(output, "修订课件", "", [Slide.model_validate(p) for p in response["slides"]], legacy_cover=False)
        output.seek(0)
        self.assertEqual(len(Presentation(output).slides), len(response["slides"]))

    def test_retry_one_slot_then_redraw_same_page(self):
        png = io.BytesIO()
        Image.new("RGB", (10, 10), "white").save(png, format="PNG")
        image = {"data": [{"b64_json": base64.b64encode(png.getvalue()).decode()}]}
        img_env = {**OFFLINE, "PPT_IMAGE_BASE_URL": "https://relay.invalid", "PPT_IMAGE_API_KEY": "fake-image-key-02",
                   "PPT_IMAGE_API_FORMAT": "openai_images"}
        with patch.dict(os.environ, OFFLINE):
            deck = slide_design.generate_deck_v2({"outlineMarkdown": OUTLINE})
        page = deck["slides"][0]
        body = {"page": page, "pageIndex": 0, "slot": "SLOT_1"}
        with (tempfile.TemporaryDirectory() as folder, patch.object(ppt_client, "SLIDE_MEDIA_DIR", Path(folder)),
              patch.dict(os.environ, img_env),
              patch.object(ppt_client, "_http_post_json", return_value=(200, json.dumps(image))) as relay, client() as api):
            retried = api.post("/slides/retry-page", json=body)
            self.assertEqual(retried.status_code, 200)
            updated = retried.json()["page"]
            self.assertEqual(updated["id"], page["id"])
            self.assertTrue(updated["images"][0]["asset"])
            self.assertEqual(relay.call_count, 1)
            self.assertEqual(relay.call_args.args[2]["size"], page["images"][0]["size"])
            self.assertTrue(ET.fromstring(updated["svg"]).findall(".//{*}image"))
            self.assertFalse(check_svg_quality(updated["svg"]))
            redrawn = api.post("/slides/retry-page", json={"page": updated, "pageIndex": 0})
            self.assertEqual(redrawn.status_code, 200)
            self.assertEqual(redrawn.json()["page"]["images"], updated["images"])
            self.assertIn("本地安全排版", redrawn.json()["warnings"][0])
            self.assertEqual(relay.call_count, 1)

    def test_generation_log_keeps_diagnostics_and_excludes_credentials(self):
        log = ppt_client.GENERATION_LOG
        start = log.stat().st_size if log.exists() else 0
        key, image_key, password, token = ("fake-ppt-key-03", "fake-image-key-03", "fake-db-password-03", "fake-bearer-03")
        raw_url = "https://relay.invalid/path?secret=raw-query-03"
        raw = f"Authorization: Bearer {token} PPT_API_KEY={key} password={password} {raw_url}"
        env = {**OFFLINE, "PPT_API_BASE_URL": raw_url, "PPT_API_KEY": key, "PPT_IMAGE_API_KEY": image_key,
               "PPT_LLM_MODEL": key, "PPT_IMAGE_MODEL": "offline-image", "PPT_IMAGE_API_FORMAT": "auto",
               "DB_PASSWORD": password}

        def relay(url, headers, payload, timeout):
            if url.endswith("/images/generations"):
                return 404, raw
            if url.endswith(":generateContent"):
                return 401, raw
            prompt = payload["messages"][0]["content"]
            if prompt == slide_design.EDIT_STRATEGIST_PROMPT:
                return relay_json('{"pages": [' + raw + ']}')
            if prompt.startswith(slide_design.EXECUTOR_PROMPT):
                return relay_json({"svg": f'<svg viewBox="0 0 1280 720"><script>{raw}</script></svg>'})
            return relay_json({})

        with patch.dict(os.environ, env), patch.object(ppt_client, "_http_post_json", side_effect=relay):
            generated = slide_design.generate_deck_v2({"outlineMarkdown": OUTLINE})
            edited = slide_design.chat_edit_deck({"slides": generated["slides"], "instruction": "删除第5页"})
        with log.open("rb") as file:
            file.seek(start)
            logged = file.read().decode("utf-8")
        diagnostics = json.dumps([generated["diagnostics"], edited["warnings"]], ensure_ascii=False)
        for forbidden in (key, image_key, password, token, raw_url, "Authorization", "PPT_API_KEY"):
            self.assertNotIn(forbidden, logged)
            self.assertNotIn(forbidden, diagnostics)
        records = [json.loads(line) for line in logged.splitlines()]
        self.assertTrue(all(set(record) >= {"timestamp", "stage", "model", "slot", "pageIndex",
                                           "elapsedMs", "httpStatus", "error"} for record in records))
        stages = {record["stage"] for record in records}
        self.assertTrue({"planning.strategist", "image.openai_images", "image.gemini_native", "image.fallback",
                         "svg.quality", "svg.retry", "svg.fallback", "edit.strategist", "edit.retry",
                         "edit.fallback"} <= stages)
        self.assertTrue(any(record["httpStatus"] == 401 and record["slot"] for record in records))
        self.assertTrue(any("禁用 SVG 元素" in record.get("reasons", []) for record in records))
        self.assertIn("JSON 解析失败", diagnostics)


if __name__ == "__main__":
    unittest.main()
