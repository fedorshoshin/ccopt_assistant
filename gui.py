import os
import re
import json
import logging
from datetime import datetime
from pathlib import Path

import requests
import markdown
import pandas as pd

from flask import Flask, render_template, request, jsonify, redirect
from flask_wtf import FlaskForm
from wtforms import StringField, DecimalField, HiddenField, SubmitField
from wtforms.validators import DataRequired, ValidationError, Optional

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


# You can override via env var for production usage
app.config["SECRET_KEY"] = get_setting("GUI_SECRET_KEY", "dev_secret_key_change_me")

# Set session cookie options for iframe compatibility (keep as in original)
app.config.update(
    SESSION_COOKIE_SAMESITE="None",
    SESSION_COOKIE_SECURE=True,
)

# Optionally increase the maximum request size to handle larger responses (16MB)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024

# Disable CSRF Protection for development/debugging purposes (keep as in original)
app.config["WTF_CSRF_ENABLED"] = False

API_BASE_URL = str(get_setting("CCOPT_API_BASE_URL", "http://localhost:5000")).rstrip("/")
DATA_DIR = Path(__file__).resolve().parent / "datatables"
LOG_CACHE: dict[str, list[str]] = {}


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
    return markdown.markdown(md_text or "", extensions=["tables"])


def _normalize_markdown_text(text: str) -> str:
    cleaned = (text or "").strip()
    if not cleaned:
        return ""
    return re.sub(r"\n{3,}", "\n\n", cleaned)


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
    raise requests.HTTPError(f"{message} (HTTP {resp.status_code})", response=resp)


def call_analyze_api(payload: dict) -> dict:
    url = f"{API_BASE_URL}/analyze"
    resp = requests.post(url, json=payload, headers={"Content-Type": "application/json"}, timeout=180)
    return _json_or_raise(resp)


def call_chat_api(payload: dict) -> dict:
    url = f"{API_BASE_URL}/chat"
    resp = requests.post(url, json=payload, headers={"Content-Type": "application/json"}, timeout=180)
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


def process_analyze(form: AnalysisForm) -> tuple[str, str, list[str]]:
    """
    Returns: (html_message, thread_id, log_lines)
    """
    api_payload = {
        "start_date": form.start_date.data,
        "end_date": form.end_date.data,
        "workgroup": form.workgroup.data,
        # Keep as string to match old behavior
        "sla1": str(form.sla1.data),
        "sla2": str(form.sla2.data),
        "sla3": str(form.sla3.data),
        "question": form.analysis_question.data,
        # optional thread_id passthrough
        "thread_id": (form.thread_id.data or "").strip() or None,
        # interval (minutes per breakdown row) defaults to 1440 = daily in the API
    }

    app.logger.info("Analyze request payload: %s", api_payload)
    api_response = call_analyze_api(api_payload)
    app.logger.info("Analyze response keys: %s", list(api_response.keys()))

    analysis_text = _normalize_markdown_text(api_response.get("analysis", "No analysis available"))
    html = _markdown_to_html(analysis_text)
    thread_id = api_response.get("thread_id", "") or ""
    log_lines = [
        f"API: {API_BASE_URL}/analyze",
        f"Thread: {thread_id or '(new)'}",
    ]
    coverage = api_response.get("coverage") or {}
    if coverage:
        log_lines.append(
            f"Interactions analysed: {coverage.get('interaction_records_analysed')} records, "
            f"{coverage.get('agents_in_interactions')} agents"
        )
        log_lines.append(
            f"UserStatus analysed: {coverage.get('status_records_analysed')} records, "
            f"{coverage.get('agents_with_status_data')} agents with status data"
        )
    prompt_text = api_response.get("prompt_text") or ""
    if prompt_text:
        log_lines.append("PROMPT:")
        log_lines.append(prompt_text)
    if analysis_text:
        log_lines.append("ANSWER:")
        log_lines.append(analysis_text)
    if thread_id:
        LOG_CACHE[thread_id] = log_lines
    return html, thread_id, log_lines


def process_chat(form: AnalysisForm) -> tuple[str, list[str]]:
    """
    Returns: html_message (assistant answer), log_lines
    """
    thread_id = (form.thread_id.data or "").strip()
    if not thread_id:
        return "<b>Error:</b> thread_id is empty. First run Analyze to get a thread.", [
            "Chat error: missing thread_id",
        ]

    message = (form.chat_message.data or "").strip()
    if not message:
        return "<b>Error:</b> Chat message is empty.", ["Chat error: empty message"]

    api_payload = {
        "thread_id": thread_id,
        "message": message,
    }

    app.logger.info("Chat request payload: %s", api_payload)
    api_response = call_chat_api(api_payload)
    app.logger.info("Chat response keys: %s", list(api_response.keys()))

    answer_text = _normalize_markdown_text(api_response.get("answer", "No answer available"))
    log_lines = [
        f"API: {API_BASE_URL}/chat",
        f"Thread: {thread_id}",
        "PROMPT:",
        message,
        "ANSWER:",
        answer_text,
    ]
    LOG_CACHE[thread_id] = log_lines
    return _markdown_to_html(answer_text), log_lines


@app.route("/", methods=["GET", "POST"])
def index():
    form = AnalysisForm()
    api_response_message = None
    messages = []
    thread_id = (form.thread_id.data or "").strip() or None
    ui_logs: list[str] = []
    q_thread_id = (request.args.get("thread_id") or "").strip()
    if q_thread_id:
        form.thread_id.data = q_thread_id
        thread_id = q_thread_id
    if request.args.get("new_chat"):
        form.thread_id.data = ""
        thread_id = None

    if request.method == "POST":
        try:
            if form.submit_new_chat.data:
                form.thread_id.data = ""
                thread_id = None
                api_response_message = None
                return redirect(f"{request.path}?new_chat=1")
            if form.submit_chat.data:
                # For chat, don't force-validate date/workgroup fields
                api_response_message, ui_logs = process_chat(form)
            else:
                if form.validate_on_submit():
                    api_response_message, new_thread_id, ui_logs = process_analyze(form)
                    if new_thread_id:
                        form.thread_id.data = new_thread_id
                        thread_id = new_thread_id
                else:
                    app.logger.info("Form validation failed: %s", form.errors)
        except requests.exceptions.RequestException as e:
            app.logger.exception("API request failed")
            api_response_message = f"API request failed: {e}"
            ui_logs = [f"API error: {e}"]
        if thread_id:
            return redirect(f"{request.path}?thread_id={thread_id}")

    # Always try to show chat history if we have a thread_id
    if thread_id:
        try:
            resp = call_messages_api(thread_id)
            messages = normalize_messages(resp.get("messages") or [])
        except Exception:
            messages = []
        if not ui_logs:
            ui_logs = LOG_CACHE.get(thread_id, [])

    return render_template(
        "index.html",
        form=form,
        api_response_message=api_response_message,
        messages=messages,
        thread_id=thread_id,
        api_base_url=API_BASE_URL,
        ui_logs=ui_logs,
        current_thread_id=thread_id or "",
        last_update_label=get_last_update_label(),
        defaults=get_filter_defaults(),
    )


def _region_route(template_name: str):
    form = AnalysisForm()
    api_response_message = None
    messages = []
    thread_id = (form.thread_id.data or "").strip() or None
    ui_logs: list[str] = []
    q_thread_id = (request.args.get("thread_id") or "").strip()
    if q_thread_id:
        form.thread_id.data = q_thread_id
        thread_id = q_thread_id
    if request.args.get("new_chat"):
        form.thread_id.data = ""
        thread_id = None

    if request.method == "POST":
        try:
            if form.submit_new_chat.data:
                form.thread_id.data = ""
                thread_id = None
                api_response_message = None
                return redirect(f"{request.path}?new_chat=1")
            if form.submit_chat.data:
                api_response_message, ui_logs = process_chat(form)
            else:
                if form.validate_on_submit():
                    api_response_message, new_thread_id, ui_logs = process_analyze(form)
                    if new_thread_id:
                        form.thread_id.data = new_thread_id
                        thread_id = new_thread_id
                else:
                    app.logger.info("Form validation failed: %s", form.errors)
        except requests.exceptions.RequestException as e:
            app.logger.exception("API request failed")
            api_response_message = f"API request failed: {e}"
            ui_logs = [f"API error: {e}"]
        if thread_id:
            return redirect(f"{request.path}?thread_id={thread_id}")

    if thread_id:
        try:
            resp = call_messages_api(thread_id)
            messages = normalize_messages(resp.get("messages") or [])
        except Exception:
            messages = []
        if not ui_logs:
            ui_logs = LOG_CACHE.get(thread_id, [])

    return render_template(
        template_name,
        form=form,
        api_response_message=api_response_message,
        messages=messages,
        thread_id=thread_id,
        api_base_url=API_BASE_URL,
        ui_logs=ui_logs,
        current_thread_id=thread_id or "",
        last_update_label=get_last_update_label(),
        defaults=get_filter_defaults(),
    )


@app.post("/delete_thread")
def delete_thread():
    data = request.get_json(force=True) or {}
    thread_id = (data.get("thread_id") or "").strip()
    if not thread_id:
        return jsonify({"ok": False, "error": "thread_id is required"}), 400
    try:
        resp = call_delete_thread_api(thread_id)
        LOG_CACHE.pop(thread_id, None)
        return jsonify(resp)
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


# <editor-fold desc="locales">
@app.route("/index_il", methods=["GET", "POST"])
def index_il():
    return _region_route("index_il.html")


@app.route("/index_us", methods=["GET", "POST"])
def index_us():
    return _region_route("index_us.html")


@app.route("/index_de", methods=["GET", "POST"])
def index_de():
    return _region_route("index_de.html")


@app.route("/index_uk", methods=["GET", "POST"])
def index_uk():
    return _region_route("index_uk.html")


# </editor-fold>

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
