from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
from threading import Lock
from time import monotonic
from uuid import uuid4

from ppt_client import log_generation, relay_error
from slide_design import generate_deck_v2


STAGE_LABELS = {
    "planning": "构思课件", "assets": "生成教学配图", "rendering": "逐页绘制",
    "finalizing": "整理课件", "done": "课件已生成", "failed": "课件生成失败",
}
JOB_TIMEOUT = 360


class SlideJobStore:
    def __init__(self, *, history_limit=16, workers=2):
        self._jobs = OrderedDict()
        self._lock = Lock()
        self._limit = history_limit
        self._workers = workers
        self._running = 0
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="ppt-job")

    def create(self, data, owner):
        with self._lock:
            if self._running >= self._workers:
                return None
            while len(self._jobs) >= self._limit:
                finished_id = next((key for key, (_, job) in self._jobs.items() if job["status"] != "running"), None)
                if finished_id is None:
                    return None
                del self._jobs[finished_id]
            job_id = uuid4().hex
            job = {
                "jobId": job_id, "status": "running", "stage": "planning", "stageLabel": STAGE_LABELS["planning"],
                "progress": 0, "totalPages": 0, "completedPages": 0, "totalImages": 0, "completedImages": 0,
                "failedImages": 0, "events": [], "slides": [], "warnings": [], "diagnostics": [],
                "content": "", "llmModel": "", "imageModel": "", "error": "",
            }
            self._event(job, "已提交课件生成任务。")
            self._jobs[job_id] = (owner, job)
            self._running += 1
            initial = deepcopy(job)
            self._pool.submit(self._run, job, deepcopy(data), monotonic() + JOB_TIMEOUT)
            return initial

    def get(self, job_id, owner):
        with self._lock:
            stored = self._jobs.get(job_id)
            return deepcopy(stored[1]) if stored and stored[0] == owner else None

    @staticmethod
    def _event(job, message):
        job["events"].append({
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "message": message,
        })
        del job["events"][:-30]

    def _report(self, job, event, **data):
        with self._lock:
            if event in STAGE_LABELS:
                job.update(stage=event, stageLabel=STAGE_LABELS[event])
                self._event(job, STAGE_LABELS[event] + "。")
            if event in ("planning", "assets"):
                job["slides"] = [{**page.model_dump(), "renderState": "pending"} for page in data["pages"].values()]
                job["totalPages"] = len(job["slides"])
            if event == "planning":
                job.update(llmModel=data["llm_model"], imageModel=data["image_model"], progress=5)
            elif event == "assets":
                job.update(totalImages=data["total_images"], progress=20)
            elif event == "image":
                job["completedImages" if data["success"] else "failedImages"] += 1
                action = "已生成" if data["success"] else "未生成"
                self._event(job, f"第 {data['index'] + 1} 页配图 {data['slot']}{action}。")
            elif event == "page":
                index = data["index"]
                job["slides"][index] = {**data["page"].model_dump(), "renderState": "ready"}
                job["completedPages"] += 1
                self._event(job, f"第 {index + 1} 页已绘制。")
            elif event == "diagnostic":
                diagnostic = data["diagnostic"]
                job["diagnostics"].append(diagnostic)
                job["warnings"].append(diagnostic["message"])
                self._event(job, diagnostic["message"])
            elif event == "finalizing":
                job["progress"] = 96
            if event in ("assets", "image", "page", "rendering"):
                images = job["completedImages"] + job["failedImages"]
                image_share = images / job["totalImages"] if job["totalImages"] else 1
                page_share = job["completedPages"] / max(1, job["totalPages"])
                job["progress"] = max(job["progress"], 20 + round(20 * image_share + 54 * page_share))

    def _run(self, job, data, deadline):
        try:
            result = generate_deck_v2(data, lambda event, **values: self._report(job, event, **values),
                                      deadline=deadline)
        except Exception as exc:
            reason = relay_error(exc)
            log_generation("job.failed", error=reason)
            with self._lock:
                job.update(status="failed", stage="failed", stageLabel=STAGE_LABELS["failed"], error=reason)
                self._event(job, f"{STAGE_LABELS['failed']}（{reason}）。")
                self._running -= 1
        else:
            with self._lock:
                job.update(status="done", stage="done", stageLabel=STAGE_LABELS["done"], progress=100,
                           content=result["content"])
                self._event(job, "课件已生成。")
                self._running -= 1


slide_jobs = SlideJobStore()
