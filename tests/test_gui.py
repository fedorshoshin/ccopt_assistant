"""GUI security tests: CSRF on every POST, cookie flags, required secret key."""
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import requests

os.environ["GUI_SECRET_KEY"] = "test-secret"
os.environ.pop("GUI_HTTPS", None)

import gui  # noqa: E402

THREAD = "1b4e28ba-2fa1-11d2-883f-0016d3cca427"
OTHER = "6fa459ea-ee8a-3ca4-894e-db77e160355e"
ANALYZE = {
    "start_date": "03/03/2025", "end_date": "13/04/2025", "workgroup": "Support",
    "sla1": "30", "sla2": "60", "sla3": "120",
    "analysis_question": "How was service level?", "submit_analyze": "1",
}


class GuiCsrfTest(unittest.TestCase):
    def setUp(self):
        self.api = {
            name: mock.patch.object(gui, name).start()
            for name in ["call_analyze_api", "call_chat_api", "call_messages_api",
                         "call_delete_thread_api", "call_threads_api"]
        }
        self.api["call_threads_api"].return_value = {"ok": True, "threads": [
            {"id": THREAD, "title": "How was service level?", "last_activity": None},
            {"id": OTHER, "title": "Older chat", "last_activity": None},
        ]}
        self.api["call_analyze_api"].return_value = {"ok": True, "thread_id": THREAD}
        self.api["call_messages_api"].return_value = {"ok": True, "messages": []}
        self.api["call_delete_thread_api"].return_value = {"ok": True, "thread_id": THREAD}
        self.client = gui.app.test_client()

    def tearDown(self):
        mock.patch.stopall()

    def _token(self) -> str:
        page = self.client.get("/").get_data(as_text=True)
        return re.search(r'name="csrf-token" content="([^"]+)"', page).group(1)

    def test_post_without_token_is_rejected_without_echoing_its_text(self):
        resp = self.client.post("/", data=ANALYZE)
        self.assertEqual(resp.status_code, 400)
        page = resp.get_data(as_text=True)
        self.assertIn("session expired", page)
        # A rejected request may come from another site: never echo its text back
        textarea = re.search(r'<textarea id="prompt_input"[^>]*>(.*?)</textarea>', page, re.S).group(1)
        self.assertEqual(textarea, "")
        self.assertRegex(page, r'name="csrf-token" content="[^"]+"')  # fresh token to retry
        self.api["call_analyze_api"].assert_not_called()

    def test_post_with_token_goes_through(self):
        resp = self.client.post("/", data={**ANALYZE, "csrf_token": self._token()})
        self.assertEqual(resp.status_code, 302)
        self.assertIn(f"thread_id={THREAD}", resp.headers["Location"])
        self.api["call_analyze_api"].assert_called_once()

    def test_chat_follow_up_is_protected_too(self):
        data = {"thread_id": THREAD, "chat_message": "why?", "submit_chat": "1"}
        self.assertEqual(self.client.post("/", data=data).status_code, 400)
        self.api["call_chat_api"].assert_not_called()
        resp = self.client.post("/", data={**data, "csrf_token": self._token()})
        self.assertEqual(resp.status_code, 302)
        self.api["call_chat_api"].assert_called_once()

    def test_delete_needs_token_header(self):
        resp = self.client.post("/delete_thread", json={"thread_id": THREAD})
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(resp.json["ok"])
        self.api["call_delete_thread_api"].assert_not_called()

        resp = self.client.post("/delete_thread", json={"thread_id": THREAD},
                                headers={"X-CSRFToken": self._token()})
        self.assertEqual(resp.json, {"ok": True, "thread_id": THREAD})

    def test_deleting_an_already_deleted_thread_counts_as_success(self):
        not_found = requests.Response()
        not_found.status_code = 404
        self.api["call_delete_thread_api"].side_effect = requests.HTTPError("gone", response=not_found)
        resp = self.client.post("/delete_thread", json={"thread_id": THREAD},
                                headers={"X-CSRFToken": self._token()})
        self.assertTrue(resp.json["ok"])

    def test_tabs_list_saved_chats_from_the_api(self):
        page = self.client.get(f"/?thread_id={THREAD}").get_data(as_text=True)
        self.assertIn(f'href="?thread_id={THREAD}"', page)
        self.assertIn(f'href="?thread_id={OTHER}"', page)
        self.assertIn("Older chat", page)
        self.assertRegex(page, rf'class="tab active" data-id="{THREAD}"')
        self.assertNotRegex(page, rf'class="tab active" data-id="{OTHER}"')

    def test_new_chat_tab_is_active_without_a_thread(self):
        page = self.client.get("/?new_chat=1").get_data(as_text=True)
        self.assertIn('class="tab-add active"', page)
        self.assertNotIn('class="tab active"', page)

    def test_page_still_loads_when_chat_list_fails(self):
        self.api["call_threads_api"].side_effect = requests.ConnectionError("down")
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn('class="tab ', resp.get_data(as_text=True))

    def test_session_cookie_flags(self):
        cookie = self.client.get("/").headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        self.assertNotIn("Secure", cookie)  # plain HTTP unless GUI_HTTPS=1


class MarkdownTest(unittest.TestCase):
    """LLM-style markdown that Python-Markdown would otherwise mangle."""

    def render(self, text):
        return gui._markdown_to_html(gui._normalize_markdown_text(text))

    def test_list_right_after_a_heading_line(self):
        html = self.render("**Overall:**\n- 20s SLA: 70.4%\n- 60s SLA: 73.1%")
        self.assertIn("<ul>\n<li>20s SLA: 70.4%</li>", html)

    def test_list_ends_without_blank_line(self):
        html = self.render("- one\n- two\n**Next:**\n1. first\n2. second")
        self.assertIn("<p><strong>Next:</strong></p>", html)
        self.assertIn("<ol>", html)

    def test_two_space_nesting(self):
        self.assertIn("<li>parent<ul>\n<li>child</li>", self.render("- parent\n  - child"))

    def test_indented_bullets_under_a_bold_line_are_a_list_not_code(self):
        html = self.render("**1. Optimize scheduling:**\n   - Add agents\n   - Use flex shifts")
        self.assertNotIn("<code>", html)
        self.assertIn("<li>Add agents</li>", html)

    def test_rule_after_table_and_code_blocks_untouched(self):
        html = self.render("| A |\n|---|\n| 1 |\n---\n```\n- not a list\n```")
        self.assertIn("<hr", html)
        self.assertNotIn("<td>---</td>", html)
        self.assertIn("<pre><code>- not a list", html)


class SecretKeyTest(unittest.TestCase):
    def test_gui_refuses_to_start_without_secret_key(self):
        env = {**os.environ, "GUI_SECRET_KEY": ""}
        result = subprocess.run(
            [sys.executable, "-c", "import gui"], env=env, capture_output=True, text=True,
            cwd=Path(__file__).resolve().parent.parent,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("GUI_SECRET_KEY is required", result.stderr)


if __name__ == "__main__":
    unittest.main()
