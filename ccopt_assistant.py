import os
import logging

from dotenv import load_dotenv
from flask import Flask, request, jsonify

from controllers import data_controller
from controllers import summarizer
from controllers.llm_client import LlmClient
from controllers.metrics import InputError, build_metrics

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

app = Flask(__name__)


def _error(message, status):
    return jsonify({"ok": False, "error": message}), status


def _thread_not_found(thread_id):
    return _error(f"Thread '{thread_id}' not found.", 404)


# ----------------------------
# API
# ----------------------------
@app.get("/health")
def health():
    return jsonify({"ok": True, "has_openai_key": bool(os.getenv("OPENAI_API_KEY"))})


@app.get("/threads")
def list_threads():
    """Recent threads, most recently active first: [{id, title, last_activity}]."""
    try:
        limit = min(max(int(request.args.get("limit", 30)), 1), 100)
    except ValueError:
        return _error("limit must be a number", 400)
    try:
        return jsonify({"ok": True, "threads": data_controller.list_chats(limit)})
    except Exception as e:
        logging.exception("Error in /threads")
        return _error(str(e), 500)


@app.get("/threads/<thread_id>/messages")
def thread_messages(thread_id):
    try:
        if not data_controller.chat_exists(thread_id):
            return _thread_not_found(thread_id)
        messages = data_controller.get_messages(thread_id)
        return jsonify({"ok": True, "thread_id": thread_id, "messages": messages})
    except Exception as e:
        logging.exception("Error in /threads/<thread_id>/messages")
        return _error(str(e), 500)


@app.delete("/threads/<thread_id>")
def delete_thread(thread_id: str):
    try:
        if data_controller.delete_chat(thread_id) is None:
            return _thread_not_found(thread_id)
        return jsonify({"ok": True, "thread_id": thread_id})
    except Exception as e:
        logging.exception("Error in DELETE /threads/<thread_id>")
        return _error(str(e), 500)


@app.post("/analyze")
def analyze():
    """
    POST /analyze
    Body JSON:
    {
      "start_date": "05/06/2025",      # dd/mm/yyyy or yyyy-mm-dd
      "end_date": "06/06/2025",
      "workgroup": "US Onboarding",
      "sla1": 20, "sla2": 40, "sla3": 60,   # seconds, optional
      "interval": 1440,                # minutes per breakdown row, optional
      "question": "give overview of agents and queues",
      "thread_id": null                # continue an existing chat, optional
    }

    KPIs are computed over every matching CSV row and sent to the model;
    they are also stored on the chat so /chat follow-ups can use them.
    """
    data = request.get_json(silent=True) or {}
    question = (data.get("question") or "").strip() or "give overview of agents and queues"

    try:
        metrics = build_metrics(
            start_date=data.get("start_date"),
            end_date=data.get("end_date"),
            workgroup=data.get("workgroup"),
            slas=[data.get("sla1"), data.get("sla2"), data.get("sla3")],
            interval=data.get("interval"),
        )
    except InputError as e:
        return _error(str(e), 400)
    except Exception as e:
        logging.exception("Error computing metrics in /analyze")
        return _error(str(e), 500)

    try:
        # Only create the chat once the request is known to be valid.
        chat_id = data_controller.get_or_create_chat(data.get("thread_id"))
        data_controller.set_chat_metrics(chat_id, metrics)

        answer = LlmClient().analyze(chat_id=chat_id, user_input=question, metrics=metrics)
        data_controller.create_message(chat_id=chat_id, role="user", content=question)
        data_controller.create_message(chat_id=chat_id, role="assistant", content=answer)
        summarizer.summarize(chat_id)

        return jsonify({
            "ok": True,
            "thread_id": chat_id,
            "analysis": answer,
            "prompt_text": question,
            "metrics": metrics,
            "coverage": metrics["coverage"],
        })
    except Exception as e:
        logging.exception("Error in /analyze")
        return _error(str(e), 500)


@app.post("/chat")
def chat():
    """
    Continue chat about the previous analysis in the same thread.

    Body JSON:
    {
      "thread_id": "...",
      "message": "Explain the key risks and next steps."
    }
    """
    data = request.get_json(silent=True) or {}
    chat_id = str(data.get("thread_id") or "").strip()
    message = str(data.get("message") or "").strip()
    if not chat_id or not message:
        return _error("thread_id and message are required", 400)

    try:
        if not data_controller.chat_exists(chat_id):
            return _thread_not_found(chat_id)
        answer = LlmClient().chat(chat_id=chat_id, user_input=message)
        data_controller.create_message(chat_id=chat_id, role="user", content=message)
        data_controller.create_message(chat_id=chat_id, role="assistant", content=answer)
        summarizer.summarize(chat_id)
        return jsonify({"ok": True, "thread_id": chat_id, "answer": answer})
    except Exception as e:
        logging.exception("Error in /chat")
        return _error(str(e), 500)


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "0") == "1"
    app.run(host=os.getenv("HOST", "127.0.0.1"), port=port, debug=debug)
