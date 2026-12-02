"""API tests with the database and OpenAI mocked out."""
import os
import unittest
from functools import partial
from unittest import mock

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@127.0.0.1:1/test")

import ccopt_assistant  # noqa: E402
from controllers import message_filter  # noqa: E402
from controllers.metrics import build_metrics  # noqa: E402
from tests.fixtures import write_fixture_csvs  # noqa: E402

CHAT_ID = "1b4e28ba-2fa1-11d2-883f-0016d3cca427"
VALID = {"start_date": "05/06/2025", "end_date": "06/06/2025", "workgroup": "Support",
         "sla1": "30", "question": "How did we do?"}


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = write_fixture_csvs()
        self.dc = mock.patch.object(ccopt_assistant, "data_controller").start()
        self.dc.get_or_create_chat.return_value = CHAT_ID
        self.llm = mock.patch.object(ccopt_assistant, "LlmClient").start()
        self.llm.return_value.analyze.return_value = "analysis"
        self.llm.return_value.chat.return_value = "answer"
        mock.patch.object(ccopt_assistant, "summarizer").start()
        mock.patch.object(ccopt_assistant, "build_metrics",
                          partial(build_metrics, data_dir=self.tmp.name)).start()
        self.client = ccopt_assistant.app.test_client()

    def tearDown(self):
        mock.patch.stopall()
        self.tmp.cleanup()

    def test_analyze_sends_full_metrics_and_stores_them(self):
        resp = self.client.post("/analyze", json=VALID)
        self.assertEqual(resp.status_code, 200, resp.json)
        self.assertEqual(resp.json["coverage"]["interaction_records_analysed"], 5)
        metrics = self.llm.return_value.analyze.call_args.kwargs["metrics"]
        self.assertEqual(metrics["interactions"]["incoming"]["offered"], 4)
        self.dc.set_chat_metrics.assert_called_once_with(CHAT_ID, metrics)

    def test_invalid_analyze_creates_no_chat(self):
        for body in [{}, {**VALID, "start_date": "nope"}, {**VALID, "workgroup": "Nope"}]:
            with self.subTest(body=body):
                resp = self.client.post("/analyze", json=body)
                self.assertEqual(resp.status_code, 400)
                self.assertFalse(resp.json["ok"])
        self.dc.get_or_create_chat.assert_not_called()
        self.llm.assert_not_called()

    def test_unknown_thread_is_404(self):
        self.dc.chat_exists.return_value = False
        self.dc.delete_chat.return_value = None
        self.assertEqual(self.client.post("/chat", json={"thread_id": "x", "message": "hi"}).status_code, 404)
        self.assertEqual(self.client.get("/threads/x/messages").status_code, 404)
        self.assertEqual(self.client.delete("/threads/x").status_code, 404)
        self.llm.assert_not_called()

    def test_chat_on_existing_thread(self):
        self.dc.chat_exists.return_value = True
        resp = self.client.post("/chat", json={"thread_id": CHAT_ID, "message": "why?"})
        self.assertEqual(resp.json, {"ok": True, "thread_id": CHAT_ID, "answer": "answer"})


class MessageFilterTest(unittest.TestCase):
    def test_keeps_recent_and_relevant_in_order(self):
        history = [{"role": "user", "content": f"msg {i}"} for i in range(10)]
        history[1]["content"] = "abandon rate question"
        with mock.patch.object(message_filter.data_controller, "get_messages", return_value=history):
            picked = message_filter.find_relevant(CHAT_ID, "why?")  # no keywords
            self.assertEqual([m["content"] for m in picked], ["msg 6", "msg 7", "msg 8", "msg 9"])
            picked = message_filter.find_relevant(CHAT_ID, "what about abandon?")
            self.assertEqual(picked[0]["content"], "abandon rate question")
            self.assertEqual(len(picked), 5)


if __name__ == "__main__":
    unittest.main()
