import json
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

import main
import school_dsh
import teaching_chat


class TeachingChatTest(unittest.TestCase):
    def test_formula_delimiters(self):
        with patch.object(teaching_chat, "stream_agent_turn") as stream:
            teaching_chat.model_reply({"prompt": "圆面积公式"}, [])
            instructions = stream.call_args.kwargs["instructions"]
            for rule in ("行内公式统一使用 $...$", "独立公式使用 $$...$$", "禁止使用 §"):
                self.assertIn(rule, instructions)

    def test_history_uses_effective_web_search_setting(self):
        history = [
            {"role": "user", "content": "有几行？", "fileName": "表.csv", "attachment": "虚构学号,99"},
            {"role": "assistant", "content": "一行。"},
        ]
        with patch.object(teaching_chat, "DEFAULT_WEB_SEARCH", True), \
                patch.object(teaching_chat, "stream_agent_turn") as stream:
            for options in ({"webSearch": True}, {}, {"webSearch": False}):
                with self.subTest(options=options):
                    teaching_chat.model_reply({"prompt": "继续", **options}, history)
                    context = json.loads(stream.call_args.args[0])
                    online = options.get("webSearch", True)
                    self.assertEqual(stream.call_args.kwargs["web_search"], online)
                    if online:
                        self.assertEqual(context["history"], [
                            {"role": "user", "content": "有几行？"}, history[1],
                        ])
                    else:
                        self.assertIn("虚构学号,99", context["history"][0]["content"])
        self.assertEqual(history[0]["attachment"], "虚构学号,99")


class ChatStagesTest(unittest.IsolatedAsyncioTestCase):
    async def test_stream_stages(self):
        async def reply(*args, **kwargs):
            yield "正文"

        request = SimpleNamespace(scope={"server": ("localhost", 8000)})
        with patch.object(main, "MODE", "model"), patch.object(teaching_chat, "MODE", "model"), \
                patch.object(teaching_chat, "DEEPSEEK_OFFICIAL", True), patch.object(teaching_chat, "DEEPSEEK_FLASH", True), \
                patch.object(teaching_chat, "stream_agent_turn", reply):
            for stage in ("generating", "thinking", "web", "knowledge"):
                task = main.DialogueStream(kind="chat", school={"ticket": uuid4()},
                    data={"prompt": "示例", "thinking": stage == "thinking", "webSearch": stage == "web"},
                    knowledgeDocuments=[] if stage == "knowledge" else None)
                events = [json.loads(line[6:]) async for line in main.agent(task, request).body_iterator]
                self.assertEqual(events[0]["stage"], stage)
                self.assertTrue(events[0]["label"].startswith("正在"))
                self.assertEqual(events[1], {"delta": "正文"})
                self.assertTrue(events[-1]["done"])

    async def test_mcp_stage_reaches_stream(self):
        ticket = uuid4()
        task = main.DialogueStream(kind="chat", school={"ticket": ticket},
                                   data={"prompt": "查档案", "thinking": False, "webSearch": False})
        request = SimpleNamespace(scope={"server": ("localhost", 8000)})

        def run(prompt, on_notification):
            rpc = school_dsh.RpcRequest(id=1, method="tools/call", params={"name": "query_student_profile"})
            school_dsh.school_tools(rpc, ticket)
            on_notification(SimpleNamespace(method="lessoncraft.text-delta", payload={"text": "正文"}))
            return SimpleNamespace(finish_reason="completed", final_response="正文")

        harness = Mock()
        harness.run.side_effect = run
        with patch.object(main, "MODE", "model"), patch.object(teaching_chat, "MODE", "model"), \
                patch("dsh_runtime.agent_harness", return_value=nullcontext(harness)), \
                patch("urllib.request.urlopen", side_effect=OSError):
            events = [json.loads(line[6:]) async for line in main.agent(task, request).body_iterator
                      if line.startswith("data: ")]
        self.assertEqual(events[1], {"stage": "school", "label": "正在核对权限并查询教务数据"})
        self.assertEqual(events[2], {"delta": "正文"})
        self.assertTrue(events[-1]["done"])
        self.assertNotIn(ticket, school_dsh.active_tools)
