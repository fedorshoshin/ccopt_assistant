import os
import re
import json
import logging
from datetime import datetime
from pathlib import Path

import requests
import markdown
import pandas as pd
from dotenv import load_dotenv

from flask import Flask, render_template, request, jsonify, redirect
from flask_wtf import FlaskForm
from flask_wtf.csrf import CSRFError, CSRFProtect
from wtforms import StringField, DecimalField, HiddenField, SubmitField
from wtforms.validators import DataRequired, ValidationError, Optional

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

app = Flask(__name__)


# ----------------------------
# Local settings (file-based config)
# ----------------------------
def load_local_settings() -> dict:
    settings_path = os.getenv("LOCAL_SETTINGS_PATH")
    if settings_path:
        p = Path(settings_path)
    else:
        p = Path(__file__).resolve().parent / "local_settings.json"

    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {}


LOCAL_SETTINGS = load_local_settings()


def get_setting(name: str, default=None):
    if name in LOCAL_SETTINGS and LOCAL_SETTINGS[name] not in (None, ""):
        return LOCAL_SETTINGS[name]
    return os.getenv(name, default)


# ----------------------------
# Security
# ----------------------------
# Signs the session cookie that CSRF tokens are tied to. Must be the same for
# every worker, so it can't be generated at startup.
SECRET_KEY = get_setting("GUI_SECRET_KEY")
if not SECRET_KEY:
    raise RuntimeError(
        "GUI_SECRET_KEY is required. Generate one with:\n"
        "  python -c \"import secrets; print(secrets.token_hex(32))\"\n"
        "and put it in .env as GUI_SECRET_KEY=..."
    )

# Served over HTTPS (directly, or behind a proxy that terminates TLS)?
HTTPS = get_setting("GUI_HTTPS") == "1" or bool(get_setting("GUI_SSL_CERT") and get_setting("GUI_SSL_KEY"))

app.config.update(
    SECRET_KEY=SECRET_KEY,
    # Lax: the browser won't send the session cookie on cross-site POSTs,
    # a second line of defence next to the CSRF token.
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=HTTPS,  # Secure cookies are never sent over plain HTTP
    SESSION_COOKIE_HTTPONLY=True,
    # Tokens are bound to the session; no extra expiry, so tabs left open keep working.
    WTF_CSRF_TIME_LIMIT=None,
    MAX_CONTENT_LENGTH=16 * 1024 * 1024,
)

# Checks the token on every POST, including routes that don't validate a form
# (chat follow-ups, new chat) and the JSON /delete_thread endpoint.
csrf = CSRFProtect(app)

API_BASE_URL = str(get_setting("CCOPT_API_BASE_URL", "http://localhost:5000")).rstrip("/")
DATA_DIR = Path(__file__).resolve().parent / "datatables"


def validate_date_format(form, field):
    """
    Original GUI expects dd/mm/yyyy.
    We keep it to match the old UI.
    """
    date_pattern = r"^\d{2}/\d{2}/\d{4}$"
    if not re.match(date_pattern, field.data or ""):
        raise ValidationError("Date must be in the format dd/mm/yyyy.")


class AnalysisForm(FlaskForm):
    start_date = StringField("Start Analysis Date", validators=[DataRequired(), validate_date_format])
    end_date = StringField("End Analysis Date", validators=[DataRequired(), validate_date_format])
    workgroup = StringField("Workgroup Name", validators=[DataRequired()])

    sla1 = DecimalField("SLA1", default=30, places=0, rounding=None, validators=[DataRequired()])
    sla2 = DecimalField("SLA2", default=60, places=0, rounding=None, validators=[DataRequired()])
    sla3 = DecimalField("SLA3", default=120, places=0, rounding=None, validators=[DataRequired()])

    analysis_question = StringField("Analyze question", validators=[DataRequired()])
    chat_message = StringField("Chat message", validators=[Optional()])
    thread_id = HiddenField("thread_id")  # returned from /analyze, used for /chat

    submit_analyze = SubmitField("Submit (Analyze)")
    submit_chat = SubmitField("Send (Chat)")
    submit_new_chat = SubmitField("Start new chat")


def get_last_update_label() -> str:
    try:
        csv_files = list(DATA_DIR.glob("*.csv"))
        if not csv_files:
            return ""
        newest = max(csv_files, key=lambda p: p.stat().st_mtime)
        dt = datetime.fromtimestamp(newest.stat().st_mtime)
        return dt.strftime("%H:%M %d/%m/%Y")
    except Exception:
        return ""


_DEFAULTS_CACHE: dict = {}


def get_filter_defaults() -> dict:
    """
    Date range and workgroup used by the (hidden) filter fields.

    GUI_DEFAULT_START_DATE / GUI_DEFAULT_END_DATE / GUI_DEFAULT_WORKGROUP win;
    otherwise use the data's full date range and the workgroup with the most
    incoming contacts, so the GUI works with whatever CSVs are in datatables/.
    """
    defaults = {"start_date": "01/01/2024", "end_date": "31/12/2025", "workgroup": ""}
    path = DATA_DIR / "Interactions.csv"
    try:
        mtime = path.stat().st_mtime
        if _DEFAULTS_CACHE.get("mtime") != mtime:
            df = pd.read_csv(path, usecols=["OnDate", "Workgroup", "Direction"])
            dates = pd.to_datetime(df["OnDate"], format="%d/%m/%Y", errors="coerce").dropna()
            incoming = df.loc[df["Direction"] == "Incoming", "Workgroup"].dropna()
            _DEFAULTS_CACHE.update(mtime=mtime, values={
                "start_date": f"{dates.min():%d/%m/%Y}" if len(dates) else None,
                "end_date": f"{dates.max():%d/%m/%Y}" if len(dates) else None,
                "workgroup": incoming.value_counts().index[0] if len(incoming) else None,
            })
        defaults.update({k: v for k, v in _DEFAULTS_CACHE["values"].items() if v})
    except Exception:
        app.logger.exception("Could not derive filter defaults from %s", path)
    for key in defaults:
        override = get_setting(f"GUI_DEFAULT_{key.upper()}")
        if override:
            defaults[key] = override
    return defaults


def _markdown_to_html(md_text: str) -> str:
    return markdown.markdown(md_text or "", extensions=["tables", "fenced_code", "sane_lists"])


_LIST_ITEM = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+")


def _normalize_markdown_text(text: str) -> str:
    """
    Make typical LLM markdown render the way the model meant it.
    Python-Markdown is stricter than most renderers: a list only starts or
    ends at a blank line, and nested items need 4-space indents. Models
    usually write "**Heading:**" with the list on the next line and indent
    nested items by 2 spaces, which otherwise renders as one run-on paragraph.
    """
    cleaned = (text or "").strip()
    if not cleaned:
        return ""
    out, in_code, prev_is_item = [], False, False
    base = 0  # indent of the current list's top-level items, as the model wrote them
    for line in cleaned.split("\n"):
        if line.lstrip().startswith("```"):
            in_code = not in_code
            out.append(line)
            prev_is_item = False
            continue
        if in_code:
            out.append(line)
            continue
        item = _LIST_ITEM.match(line)
        if item:
            indent = len(item.group(1).expandtabs(4))
            if not prev_is_item:
                base = indent  # a new list; it may start indented (e.g. under a bold line)
            if indent <= base:
                line = line.lstrip()  # top-level item; indented by itself it would become a code block
            elif indent - base < 4:
                line = "    " + line.lstrip()  # 2/3-space nesting -> the 4 spaces Markdown needs
        indented = line.startswith((" ", "\t"))
        prev = out[-1] if out else ""
        if prev.strip():
            starts_list = item and not prev_is_item and not prev.startswith((" ", "\t"))
            ends_list = not item and prev_is_item and not indented
            is_rule = re.fullmatch(r"\s*([-*_])(\s*\1){2,}\s*", line) is not None
            if starts_list or ends_list or is_rule:
                out.append("")
        out.append(line)
        prev_is_item = bool(item) or (prev_is_item and indented and bool(line.strip()))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out))


# --------------------------------
# API's
# --------------------------------

def _json_or_raise(resp: requests.Response) -> dict:
    """Like raise_for_status, but keeps the API's own error message."""
    if resp.ok:
        return resp.json()
    try:
        message = resp.json().get("error") or resp.reason
    except ValueError:
        message = resp.reason
    raise requests.HTTPError(message, response=resp)


def call_analyze_api(payload: dict) -> dict:
    url = f"{API_BASE_URL}/analyze"
    resp = requests.post(url, json=payload, headers={"Content-Type": "application/json"}, timeout=180)
    return _json_or_raise(resp)


def call_chat_api(payload: dict) -> dict:
    url = f"{API_BASE_URL}/chat"
    resp = requests.post(url, json=payload, headers={"Content-Type": "application/json"}, timeout=180)
    return _json_or_raise(resp)


def call_threads_api() -> dict:
    resp = requests.get(f"{API_BASE_URL}/threads", timeout=30)
    return _json_or_raise(resp)


def call_messages_api(thread_id: str) -> dict:
    url = f"{API_BASE_URL}/threads/{thread_id}/messages"
    resp = requests.get(url, timeout=30)
    return _json_or_raise(resp)


def call_delete_thread_api(thread_id: str) -> dict:
    url = f"{API_BASE_URL}/threads/{thread_id}"
    resp = requests.delete(url, timeout=30)
    return _json_or_raise(resp)


# --------------------------------
# API's
# --------------------------------
def _extract_user_question(text: str) -> str:
    marker = "USER_QUESTION:"
    if marker not in (text or ""):
        return (text or "").strip()
    _, tail = text.split(marker, 1)
    return tail.strip() or text


def normalize_messages(messages: list[dict]) -> list[dict]:
    out = []
    for m in messages or []:
        if m.get("role") == "user":
            out.append({
                **m,
                "text": _extract_user_question(m.get("content", "")),
                "html": None,
            })
        else:
            text = _normalize_markdown_text(m.get("content", ""))
            out.append({
                **m,
                "text": text,
                "html": _markdown_to_html(text),
            })
    return out


class UserFacingError(Exception):
    """A problem to show in the chat, e.g. an empty message."""


def process_analyze(form: AnalysisForm) -> str:
    """Starts (or continues) a thread with a new analysis. Returns the thread id."""
    api_payload = {
        "start_date": form.start_date.data,
        "end_date": form.end_date.data,
        "workgroup": form.workgroup.data,
        "sla1": str(form.sla1.data),
        "sla2": str(form.sla2.data),
        "sla3": str(form.sla3.data),
        "question": form.analysis_question.data,
        "thread_id": (form.thread_id.data or "").strip() or None,
        # interval (minutes per breakdown row) defaults to 1440 = daily in the API
    }
    app.logger.info("Analyze request payload: %s", api_payload)
    api_response = call_analyze_api(api_payload)
    app.logger.info("Analyze coverage: %s", api_response.get("coverage"))
    return api_response.get("thread_id", "") or ""


def process_chat(form: AnalysisForm) -> None:
    """Sends a follow-up question to an existing thread."""
    thread_id = (form.thread_id.data or "").strip()
    message = (form.chat_message.data or "").strip()
    if not thread_id:
        raise UserFacingError("There's no conversation to continue yet. Ask a first question.")
    if not message:
        raise UserFacingError("Type a question first.")
    app.logger.info("Chat request: thread=%s", thread_id)
    call_chat_api({"thread_id": thread_id, "message": message})


def _form_error_text(form: AnalysisForm) -> str:
    problems = [f"{getattr(form, name).label.text}: {'; '.join(errors)}" for name, errors in form.errors.items()]
    return "Check the analysis filters. " + " ".join(problems)


def _chat_page(template_name: str):
    """GET shows a thread; POST sends a question, then redirects back to the thread."""
    form = AnalysisForm()
    error_message = None
    pending_question = ""
    thread_id = (form.thread_id.data or "").strip() or None
    q_thread_id = (request.args.get("thread_id") or "").strip()
    if q_thread_id:
        form.thread_id.data = q_thread_id
        thread_id = q_thread_id
    if request.args.get("new_chat"):
        form.thread_id.data = ""
        thread_id = None

    if request.method == "POST":
        if form.submit_new_chat.data:
            return redirect(f"{request.path}?new_chat=1")
        try:
            if form.submit_chat.data:
                pending_question = form.chat_message.data or ""
                process_chat(form)  # dates/workgroup aren't needed for follow-ups
            elif form.validate_on_submit():
                pending_question = form.analysis_question.data or ""
                thread_id = process_analyze(form) or thread_id
                form.thread_id.data = thread_id
            else:
                pending_question = form.analysis_question.data or ""
                error_message = _form_error_text(form)
        except UserFacingError as e:
            error_message = str(e)
        except requests.exceptions.RequestException as e:
            app.logger.exception("API request failed")
            error_message = f"Couldn't get an answer: {e}"
        # On success redirect, so a refresh doesn't resend the question.
        if thread_id and not error_message:
            return redirect(f"{request.path}?thread_id={thread_id}")

    return _render_chat(template_name, form, thread_id, error_message, pending_question)


def _load_chats() -> list[dict]:
    """Saved chats for the tab bar; an unreachable API just means no tabs."""
    try:
        return call_threads_api().get("threads") or []
    except requests.exceptions.RequestException:
        app.logger.exception("Could not load the chat list")
        return []


def _render_chat(template_name, form, thread_id, error_message=None, pending_question="", status=200):
    messages = []
    if thread_id:
        try:
            resp = call_messages_api(thread_id)
            messages = normalize_messages(resp.get("messages") or [])
        except requests.exceptions.RequestException as e:
            app.logger.exception("Could not load thread %s", thread_id)
            error_message = error_message or f"Couldn't load this conversation: {e}"

    return render_template(
        template_name,
        form=form,
        messages=messages,
        chats=_load_chats(),
        error_message=error_message,
        pending_question=pending_question if error_message else "",
        current_thread_id=thread_id or "",
        last_update_label=get_last_update_label(),
        defaults=get_filter_defaults(),
    ), status


@app.errorhandler(CSRFError)
def handle_csrf_error(e):
    """
    Missing or invalid token: the session cookie was cleared, the secret key
    changed, or the request came from another site. Nothing is sent and the
    page is shown again with a fresh token.

    The rejected request's text is deliberately NOT put back in the input:
    it may have been written by another site, and pre-filling it would invite
    the user to send it themselves.
    """
    app.logger.warning("CSRF check failed on %s: %s", request.path, e.description)
    message = ("Nothing was sent: the security check failed, usually because your session "
               "expired. Please type your question again.")
    if request.path == "/delete_thread" or request.is_json:
        return jsonify({"ok": False, "error": message.replace("type your question", "try")}), 400
    form = AnalysisForm(formdata=None)
    thread_id = (request.args.get("thread_id") or "").strip() or None
    return _render_chat("index.html", form, thread_id, message, status=400)


@app.route("/", methods=["GET", "POST"])
def index():
    return _chat_page("index.html")


@app.post("/delete_thread")
def delete_thread():
    data = request.get_json(force=True) or {}
    thread_id = (data.get("thread_id") or "").strip()
    if not thread_id:
        return jsonify({"ok": False, "error": "thread_id is required"}), 400
    try:
        return jsonify(call_delete_thread_api(thread_id))
    except requests.exceptions.HTTPError as e:
        if e.response is not None and e.response.status_code == 404:
            return jsonify({"ok": True, "thread_id": thread_id})  # already gone
        return jsonify({"ok": False, "error": str(e)}), 502
    except requests.exceptions.RequestException as e:
        return jsonify({"ok": False, "error": f"Couldn't reach the API: {e}"}), 502

if __name__ == "__main__":
    # Optional HTTPS (same as old GUI). If not provided, runs HTTP.
    cert = os.getenv("GUI_SSL_CERT")
    key = os.getenv("GUI_SSL_KEY")

    host = os.getenv("GUI_HOST", "0.0.0.0")
    port = int(os.getenv("GUI_PORT", "5001"))

    if cert and key:
        app.run(ssl_context=(cert, key), debug=True, port=port, host=host)
    else:
        app.run(debug=True, port=port, host=host)
