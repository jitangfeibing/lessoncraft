import asyncio
import json
import os
import re
from collections.abc import AsyncIterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from anyio import CancelScope
from deepseek_harness import DeepSeekHarness, RunResult


# 工作台按功能开放工具，关闭 SDK 最小配置自带的本地执行和日志上传。
RUNTIME_PATCH = """- id: persistent-bash
  disabled: true
- id: persistent-pwsh
  disabled: true
- id: tool-fs
  disabled: true
- id: tool-working-directory
  disabled: true
- id: session-log-deepseek
  disabled: true
- id: plugin-package-inventory-deepseek
  disabled: true
"""


@contextmanager
def agent_harness(instructions, model, base_url, api_key, max_tokens, profile_patch, reasoning_effort):
    # Windows SDK 从非系统盘启动时曾无法加载原生模块，应用工作目录仍可在其他盘。
    runtime_cwd = Path(os.environ["SystemRoot"]).anchor if os.name == "nt" else None
    with TemporaryDirectory(prefix="lessoncraft-dsh-") as directory:
        workspace = Path(directory) / "workspace"
        workspace.mkdir()
        profile = Path(directory) / "profile.yml"
        profile.write_text(RUNTIME_PATCH + profile_patch, encoding="utf-8")
        yield DeepSeekHarness(
            provider="deepseek-official", model=model, max_tokens=max_tokens,
            base_url=anthropic_base(base_url), api_key=api_key,
            profile="sdk-minimal", patches=(str(profile),), cwd=str(workspace),
            dsh_home=str(Path(directory) / "home"), runtime_cwd=runtime_cwd,
            env={"DSH_SYSTEM_PROMPT": instructions}, reasoning_effort=reasoning_effort,
        )


def anthropic_base(base_url: str) -> str:
    return base_url.removesuffix("/v1").removesuffix("/anthropic") + "/anthropic"


async def stream_agent_turn(
    prompt: str | list[dict],
    *,
    instructions: str, model: str, base_url: str, api_key: str,
    thinking: bool = False, web_search: bool = False, tools_patch: str = "",
    events: asyncio.Queue | None = None,
) -> AsyncIterator[str | dict | None]:
    patch = streaming_profile(thinking, web_search, base_url, model) + tools_patch
    loop = asyncio.get_running_loop()
    queue = events if events is not None else asyncio.Queue()

    def collect(notification):
        if notification.method == "lessoncraft.text-delta":
            loop.call_soon_threadsafe(queue.put_nowait, notification.payload["text"])

    reasoning = None if thinking else "off"
    with agent_harness(instructions, model, base_url, api_key, 16384 if thinking else 8192, patch, reasoning) as harness:
        startup = asyncio.create_task(asyncio.to_thread(harness.start))
        stopped = False

        async def execute():
            try:
                await startup
                if not stopped:
                    return await asyncio.to_thread(harness.run, prompt, on_notification=collect)
            finally:
                queue.put_nowait(None)

        running = asyncio.create_task(execute())
        try:
            deadline = loop.time() + (150 if thinking else 95)
            received_text = False
            while loop.time() < deadline:
                try:
                    delta = await asyncio.wait_for(queue.get(), timeout=1)
                except TimeoutError:
                    yield None
                    continue
                if delta is None:
                    break
                if isinstance(delta, str):
                    received_text |= bool(delta.strip())
                yield delta
            else:
                raise TimeoutError("DSH turn timed out")
            result = await running
            if result.finish_reason != "completed" or not received_text or not result.final_response.strip():
                raise ValueError("incomplete DSH reply")
            if web_search and (citations := web_citations(result)):
                yield citations
        finally:
            stopped = True
            with CancelScope(shield=True):
                # SDK 完成启动后再关闭，防止断线时遗漏正在创建的子进程。
                await asyncio.gather(startup, return_exceptions=True)
                await asyncio.to_thread(harness.client.close)
                await asyncio.gather(running, return_exceptions=True)


def streaming_profile(thinking: bool, web_search: bool, base_url: str, model: str) -> str:
    plugin = json.dumps(Path(__file__).with_name("dsh_live.mjs").resolve().as_posix())
    policy = f"""- id: llm-deepseek
  config:
    thinking: {"enabled" if thinking else "disabled"}
    streamIdleTimeoutMs: {60000 if thinking else 30000}
- id: llm-retry
  disabled: true
- id: session-title
  disabled: true
- id: image-offload
  disabled: true
- insert:
    - id: lessoncraft-live
      name: {plugin}
"""
    if not web_search:
        return policy
    return policy + f"""    - id: web
      name: '@deepseek-ai/dsh-web'
      config:
        searchProvider: deepseek-official
    - id: deepseek-auth
      name: '@deepseek-ai/dsh-deepseek-auth'
    - id: web-search-deepseek
      name: '@deepseek-ai/dsh-web-search-deepseek'
      config:
        apiKeyEnv: DEEPSEEK_API_KEY
        baseURL: {json.dumps(anthropic_base(base_url) + "/v1")}
        model: {json.dumps(model)}
        maxUses: 2
    - id: tool-web
      name: '@deepseek-ai/dsh-tool-web'
      config:
        search: true
        fetch: false
"""


def web_citations(result: RunResult) -> str:
    sources = {}
    for event in result.events:
        if event.get("type") != "tool/result":
            continue
        for source in event["data"].get("meta", {}).get("sources", []):
            url = source.get("url", "")
            if re.fullmatch(r"https?://[^\s<>'\"\\]+", url):
                title = " ".join((source.get("title") or "来源").split())
                sources[url] = re.sub(r"([\\\[\]()*_<>])", r"\\\1", title)
    if not sources:
        return ""
    return "\n\n**联网来源**\n" + "\n".join(f"- {title} · <{url}>" for url, title in sources.items())
