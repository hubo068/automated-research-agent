import json
from threading import Event
import unittest
from unittest.mock import patch

import guided_research
import research


SERVICE = {"aiBaseUrl": "https://ai.example.org/v1", "aiModel": "test-model", "apiKey": "placeholder"}
MESSAGE = [{"role": "user", "text": "实验现在进行到哪一步？"}]
CONTEXT = {"datasetAliases": [], "availableActions": [{"id": "run_experiment", "label": "运行实验"}]}


def completion(content):
    return {"choices": [{"finish_reason": "stop", "message": {"content": content}}]}


class ResearchConversationTests(unittest.TestCase):
    def test_context_exposes_current_stage_and_live_logs_without_inventing_run_results(self):
        task = {
            "title": "Compare local models", "goal": "Evaluate a candidate",
            "status": "running", "phase": "准备数据", "attempt": 2, "progress": None,
            "updatedAt": "2026-12-08T21:19:00",
            "activity": {"label": "正在核对视频", "kind": "prepare", "startedAt": "2026-12-08T21:18:00"},
            "logs": [
                {"message": "任务已出队，开始第 2 轮研究。", "source": "system"},
                {"message": "开始分析标注字段。", "source": "ai", "level": "info", "time": "2026-12-08T21:19:00"},
            ],
            "metrics": [{"name": "Accuracy", "value": 0.83, "attempt": 1}],
            "guided": {
                "stage": "data", "dataPreparation": {"status": "running", "message": "正在准备共享数据。"},
                "candidateImplementation": {"status": "queued"},
                "missingResources": [{"kind": "video", "label": "视频", "status": "待核对"}],
                "automaticResources": [{"kind": "data", "id": "annotation", "state": "ready",
                                        "serverPath": "/data/assets/annotations.json", "revision": "a" * 40}],
            },
        }
        actions = [{"id": "stop", "label": "停止当前工作"}]
        context = guided_research.research_conversation_context(
            task, guided_research.experiment_assessment(task), actions=actions,
        )
        self.assertEqual(context["taskState"]["stage"], "data")
        self.assertEqual(context["taskState"]["activity"]["label"], "正在核对视频")
        self.assertNotIn("progress", context["taskState"])
        self.assertEqual(context["dataPreparation"]["status"], "running")
        self.assertEqual(context["recentTaskLogs"][-1]["message"], "开始分析标注字段。")
        self.assertEqual(context["automaticResources"][0]["serverPath"], "/data/assets/annotations.json")
        self.assertEqual(context["missingResources"][0]["label"], "视频")
        self.assertEqual(context["resultEvidence"]["metricCount"], 0)
        self.assertIsNone(context["resultEvidence"]["executionReached"])
        self.assertEqual(context["availableActions"], actions)

    @patch.object(guided_research, "_decision_model_reply")
    def test_proposed_action_is_limited_to_current_controller_actions(self, model):
        context = {"datasetAliases": [], "availableActions": [
            {"id": "regenerate_candidate", "label": "重新生成新方法", "parameters": "instruction optional"},
        ]}
        conversation = [{"role": "user", "text": "按整视频划分重写新方法代码。"}]
        proposal = {"action": "regenerate_candidate", "reason": "按整视频划分更新实验代码。",
                    "parameters": {"instruction": "按整视频划分。"}}
        model.return_value = ("可重新生成代码。", {"actionProposal": proposal})
        reply, suggestions, action = guided_research.discuss_research_task({}, context, conversation)
        self.assertEqual((reply, suggestions, action), ("可重新生成代码。", [], proposal))
        self.assertIn("最新消息明确要求", model.call_args.args[3])
        self.assertIn("动作提议不代表已排队", model.call_args.args[3])

        for invalid in ({"action": "shell", "parameters": {"command": "shutdown"}},
                        {"action": "regenerate_candidate", "parameters": "任意文本"}):
            with self.subTest(invalid=invalid):
                model.return_value = ("需要检查请求。", {"actionProposal": invalid})
                self.assertIsNone(guided_research.discuss_research_task({}, context, conversation)[2])

    @patch.object(guided_research, "_ask")
    def test_follow_up_uses_platform_action_receipts_from_chat_history(self, ask):
        ask.return_value = {"reply": "上一步已提交运行。"}
        context = {"datasetAliases": [], "availableActions": []}
        turn = {"role": "assistant", "text": "已提交运行",
                "taskAction": {"action": "run_experiment", "label": "运行实验"},
                "actionProposal": {"id": "proposal", "action": "run_experiment", "label": "运行实验",
                                   "status": "executed", "detail": "研究者已确认", "unrelated": "ignored"}}
        guided_research.discuss_research_task({}, context, [turn, {"role": "user", "text": "上一步做了什么？"}])
        observed = ask.call_args.args[3]["conversation"][0]
        self.assertEqual(observed["taskAction"], turn["taskAction"])
        self.assertEqual(observed["actionProposal"]["status"], "executed")
        self.assertNotIn("unrelated", observed["actionProposal"])

    @patch.object(research, "_stream_response")
    def test_completed_plain_text_is_visible_without_promoting_embedded_actions(self, stream):
        body = '当前正在核对标注。\n{"actionProposal":{"action":"run_experiment"}}'
        stream.return_value = completion(body)
        reply, suggestions, proposal = guided_research.discuss_research_task(SERVICE, CONTEXT, MESSAGE)
        self.assertEqual((reply, suggestions, proposal), (body, [], None))
        stream.assert_called_once()

        with self.assertRaises(research.ModelReplyFormatError):
            research._model_json({}, SERVICE, "Return JSON for experiment generation", {},
                                 stream=True, raise_on_failure=True)

    @patch.object(research, "_stream_response")
    def test_chat_retries_truncated_json_once_and_validates_a_complete_proposal(self, stream):
        proposed = {"action": "run_experiment", "reason": "确认使用当前计划。"}
        stream.side_effect = [
            completion('{"reply":"需要重新整理'),
            completion(json.dumps({"reply": "可按当前计划运行。", "actionProposal": proposed})),
        ]
        message = [{"role": "user", "text": "请按当前计划运行实验。"}]
        reply, suggestions, proposal = guided_research.discuss_research_task(SERVICE, CONTEXT, message)
        self.assertEqual((reply, suggestions, proposal), ("可按当前计划运行。", [], proposed))
        self.assertEqual(stream.call_count, 2)

    @patch.object(research, "_stream_response")
    def test_chat_retries_a_broken_gateway_envelope_in_buffered_mode(self, stream):
        stream.side_effect = [research.ModelReplyFormatError("response"), completion("正在准备数据。")]
        reply, _, _ = guided_research.discuss_research_task(SERVICE, CONTEXT, MESSAGE)
        self.assertEqual(reply, "正在准备数据。")
        first, retry = [json.loads(call.args[0].data) for call in stream.call_args_list]
        self.assertTrue(first["stream"])
        self.assertNotIn("stream", retry)
        self.assertIn("简短答复", retry["messages"][0]["content"])

    @patch.object(research, "_stream_response")
    def test_chat_keeps_connection_errors_and_cancellation_outside_format_retry(self, stream):
        stream.side_effect = research.ModelRequestError("大模型接口认证失败（HTTP 401）。", status_code=401)
        with self.assertRaisesRegex(research.ModelRequestError, "HTTP 401"):
            guided_research.discuss_research_task(SERVICE, CONTEXT, MESSAGE)
        stream.assert_called_once()

        stop = Event()
        stream.reset_mock()

        def cancel(*_args, **_kwargs):
            stop.set()
            raise research.ModelReplyFormatError("content")

        stream.side_effect = cancel
        with self.assertRaises(InterruptedError):
            guided_research.discuss_research_task(SERVICE, CONTEXT, MESSAGE, stop=stop)
        stream.assert_called_once()

    @patch.object(research, "_stream_response")
    def test_chat_reports_an_actionable_error_after_two_format_failures(self, stream):
        stream.return_value = completion('{"reply": "不完整')
        with self.assertRaisesRegex(research.ModelRequestError, "已重试一次"):
            guided_research.discuss_research_task(SERVICE, CONTEXT, MESSAGE)
        self.assertEqual(stream.call_count, 2)

        stream.reset_mock()
        stream.side_effect = research.ModelReplyFormatError("response")
        with self.assertRaisesRegex(research.ModelRequestError, "测试本任务的 AI 连接"):
            guided_research.discuss_research_task(SERVICE, CONTEXT, MESSAGE)
        self.assertEqual(stream.call_count, 2)


if __name__ == "__main__":
    unittest.main()
