import os
import time
import json
import logging
import decimal
from pathlib import Path
from database.session import SessionLocal
from services.chat_service import ChatService
from services.message_service import MessageService
import pandas as pd
from flask import Flask, request, jsonify

# OpenAI Python SDK (new style)
from openai import OpenAI

# ----------------------------
# Logging
# ----------------------------
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

# ----------------------------
# OpenAI / Assistant config
# ----------------------------
# Hardcoded per user request
ASSISTANT_ID = "asst_br9AbWhocR043lSV8Huyxgwa"

# Polling / timeout
OPENAI_TIMEOUT_S = int(os.getenv("OPENAI_TIMEOUT_S", "180"))
OPENAI_POLL_INTERVAL_S = float(os.getenv("OPENAI_POLL_INTERVAL_S", "1.0"))

# Flask
app = Flask(__name__)


# ----------------------------
# Local settings (file-based config)
# ----------------------------
def load_local_settings() -> dict:
    """
    Loads optional local settings from JSON file.
    This is meant for local/dev usage (store secrets in a file instead of env).

    Priority:
    - local_settings.json (if exists)
    - env vars (used as fallback or overrides where file key missing)
    """
    settings_path = os.getenv("LOCAL_SETTINGS_PATH")
    if settings_path:
        p = Path(settings_path)
    else:
        p = Path(__file__).resolve().parent / "local_settings.json"

    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:
            raise RuntimeError(f"Failed to read local settings file: {p} ({e})")
    return {}


LOCAL_SETTINGS = load_local_settings()


def get_setting(name: str, default=None):
    # file first, env fallback
    if name in LOCAL_SETTINGS and LOCAL_SETTINGS[name] not in (None, ""):
        return LOCAL_SETTINGS[name]
    return os.getenv(name, default)


# ----------------------------
# CSV helpers
# ----------------------------
DATA_DIR = Path(__file__).resolve().parent / "datatables"
MAX_RECORDS_PER_DATASET = int(os.getenv("MAX_RECORDS_PER_DATASET", "10"))


def _json_safe_value(x):
    # pandas NaN / NaT
    if pd.isna(x):
        return None
    if isinstance(x, pd.Timestamp):
        return x.isoformat()
    if isinstance(x, decimal.Decimal):
        return float(x)
    return x


def df_to_records(df: pd.DataFrame):
    """
    Converts a DataFrame into JSON-safe list[dict]:
    - Timestamp -> ISO string
    - Decimal -> float
    - NaN/NaT -> None
    """
    if df is None or df.empty:
        return []
    safe = df.map(_json_safe_value)
    return safe.to_dict(orient="records")


def limit_records(records: list[dict], max_records: int) -> list[dict]:
    if not records:
        return records
    return records[:max_records]


def _read_csv(table_name: str) -> pd.DataFrame:
    path = DATA_DIR / table_name
    if not path.exists():
        raise FileNotFoundError(f"CSV not found: {path}")
    print(pd.DataFrame)
    return pd.read_csv(path)


def _parse_date(value: str | None) -> pd.Timestamp | None:
    if not value:
        return None
    return pd.to_datetime(value, errors="coerce")


def _parse_on_date(series: pd.Series | None) -> pd.Series:
    # CSV uses dd/mm/yyyy
    if series is None:
        return pd.Series(dtype="datetime64[ns]")
    return pd.to_datetime(series, errors="coerce", dayfirst=True)


def load_interactions_csv(start_date: str, end_date: str, workgroup: str) -> pd.DataFrame:
    df = _read_csv("Interactions.csv")
    df["OnDate"] = _parse_on_date(df.get("OnDate"))

    start_dt = _parse_date(start_date)
    end_dt = _parse_date(end_date)
    if start_dt is not None:
        df = df[df["OnDate"] >= start_dt]
    if end_dt is not None:
        df = df[df["OnDate"] <= end_dt]

    if workgroup and "Workgroup" in df.columns:
        wg = workgroup.strip().casefold()
        df = df[df["Workgroup"].fillna("").str.strip().str.casefold() == wg]

    return df


def load_user_status_csv(start_date: str, end_date: str) -> pd.DataFrame:
    df = _read_csv("UserStatus.csv")
    df["OnDate"] = _parse_on_date(df.get("OnDate"))

    start_dt = _parse_date(start_date)
    end_dt = _parse_date(end_date)
    if start_dt is not None:
        df = df[df["OnDate"] >= start_dt]
    if end_dt is not None:
        df = df[df["OnDate"] <= end_dt]

    return df


# ----------------------------
# OpenAI helpers (Assistants)
# ----------------------------
def get_client() -> OpenAI:
    # Reads OPENAI_API_KEY from env (OpenAI SDK handles it)
    api_key = get_setting("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is required (env or local_settings.json).")
    return OpenAI(api_key=api_key, timeout=OPENAI_TIMEOUT_S)


def run_and_wait(client: OpenAI, thread_id: str) -> None:
    run = client.beta.threads.runs.create(
        thread_id=thread_id,
        assistant_id=ASSISTANT_ID
    )

    start = time.time()
    while True:
        r = client.beta.threads.runs.retrieve(thread_id=thread_id, run_id=run.id)
        if r.status in ("completed", "failed", "cancelled", "expired"):
            if r.status != "completed":
                raise RuntimeError(f"Assistant run status={r.status}")
            return

        if time.time() - start > OPENAI_TIMEOUT_S:
            raise TimeoutError(f"Assistant run timed out after {OPENAI_TIMEOUT_S}s (status={r.status})")

        time.sleep(OPENAI_POLL_INTERVAL_S)


def get_latest_assistant_text(client: OpenAI, thread_id: str) -> str:
    msgs = client.beta.threads.messages.list(thread_id=thread_id, limit=20)
    for m in msgs.data:
        if m.role != "assistant":
            continue
        parts = []
        for c in m.content:
            if c.type == "text":
                parts.append(c.text.value)
        if parts:
            return "\n".join(parts).strip()
    return ""


def get_thread_messages(client: OpenAI, thread_id: str, limit: int = 50) -> list[dict]:
    """
    Returns a simplified chat history for GUI:
    [{ "role": "user"|"assistant", "text": "...", "created_at": 1234567890 }]
    """
    msgs = client.beta.threads.messages.list(thread_id=thread_id, limit=limit)
    out: list[dict] = []

    # API returns newest-first; we reverse for ChatGPT-like view
    for m in reversed(msgs.data):
        parts = []
        for c in m.content:
            if c.type == "text":
                parts.append(c.text.value)
        text_value = "\n".join(parts).strip()
        out.append({
            "role": m.role,
            "text": text_value,
            "created_at": getattr(m, "created_at", None)
        })

    return out


# ----------------------------
# API
# ----------------------------
@app.get("/health")
def health():
    return jsonify({
        "ok": True,
        "assistant_id": ASSISTANT_ID,
        "has_openai_key": bool(get_setting("OPENAI_API_KEY")),
        "timeout_s": OPENAI_TIMEOUT_S
    })


@app.get("/threads/<thread_id>/messages")
def thread_messages(thread_id):
    try:
        db = SessionLocal()
        message_instance = MessageService(db)

        messages = message_instance.get_recent(thread_id, limit=100)
        messages_payload = [
            {
                "role": m.role,
                "content": m.content,
                "created_at": m.created_at.isoformat()
            }
            for m in messages
        ]
        return jsonify({"ok": True, "thread_id": thread_id, "messages": messages_payload})
    except Exception as e:
        logging.exception("Error in /threads/<thread_id>/messages")
        return jsonify({"ok": False, "error": str(e)}), 500


@app.delete("/threads/<thread_id>")
def delete_thread(thread_id: str):
    try:
        db = SessionLocal()
        chat_service = ChatService(db)
        chat_service.delete(thread_id)
        return jsonify({"ok": True, "thread_id": thread_id})
    except Exception as e:
        logging.exception("Error in DELETE /threads/<thread_id>")
        return jsonify({"ok": False, "error": str(e)}), 500


@app.post("/analyze")
def analyze():
    """
    POST /analyze
    Body JSON:
    {
      "start_date": "2025-06-05",
      "end_date": "2025-06-06",
      "workgroup": "US Onboarding",
      "sla1": 20,
      "sla2": 40,
      "sla3": 60,
      "interval": 1440,
      "question": "give overview of agents and queues",
      "thread_id": null
    }

    Returns:
    {
      "ok": true,
      "thread_id": "...",
      "analysis": "....",
      "datasets": {...}
    }
    """
    db = SessionLocal()
    data = request.get_json(force=True) or {}

    start_date = data.get("start_date")
    end_date = data.get("end_date")
    workgroup = data.get("workgroup")
    sla1 = data.get("sla1")
    sla2 = data.get("sla2")
    sla3 = data.get("sla3")
    interval = data.get("interval", 1440)  # default: daily
    question = data.get("question", "give overview of agents and queues")
    chat_id = (data.get("thread_id") or "").strip() or None

    if not start_date or not end_date or not workgroup:
        return jsonify({"ok": False, "error": "start_date, end_date, workgroup are required"}), 400

    try:
        df_intervals = load_interactions_csv(
            start_date=start_date,
            end_date=end_date,
            workgroup=workgroup
        )
        df_prod = load_user_status_csv(
            start_date=start_date,
            end_date=end_date
        )
        print(df_intervals)
        intervals_records = df_to_records(df_intervals)
        prod_records = df_to_records(df_prod)
        datasets = {
            "Interactions": limit_records(
                intervals_records,
                MAX_RECORDS_PER_DATASET
            ),
            "UserStatus": limit_records(
                prod_records,
                MAX_RECORDS_PER_DATASET
            )
        }
        dataset_meta = {
            "Interactions": {
                "total_rows": len(intervals_records),
                "sent_rows": min(len(intervals_records), MAX_RECORDS_PER_DATASET),
                "limit": MAX_RECORDS_PER_DATASET,
            },
            "UserStatus": {
                "total_rows": len(prod_records),
                "sent_rows": min(len(prod_records), MAX_RECORDS_PER_DATASET),
                "limit": MAX_RECORDS_PER_DATASET,
            },
        }

        chat_instance = ChatService(db)
        client = get_client()
        chat_id = chat_instance.get_or_create(chat_id)

        prompt_text = (
                "DATASETS_JSON:\n"
                + json.dumps(datasets, ensure_ascii=False, separators=(",", ":"))
                + "\n\n"
                + "Data transmission complete. You must analyze the provided DATASETS_JSON above to answer.\n"
                + "DATASETS_JSON contains only two CSV tables from datatables: Interactions and UserStatus.\n"
                + "Do not claim you cannot process the data or JSON.\n"
                + "Do not ask to upload or preprocess data; use what is provided.\n"
                + "Be specific: reference fields, counts, and dates when relevant.\n\n"
                + "Respond in Markdown. Use clear structure with headings, lists, or tables when helpful.\n\n"
                + "USER_QUESTION:\n"
                + str(question)
        )

        # Put data + question into the thread. We keep it simple: one message.
        message_instance = MessageService(db)
        message_instance.create(chat_id=chat_id, role="user", content=prompt_text)

        response = client.responses.create(
            model="gpt-4.1",
            input=[
                {"role": "system", "content": "You are a data analyst"},
                {"role": "user", "content": prompt_text}
            ]
        )

        answer = response.output[0].content[0].text
        message_instance.create(chat_id, "assistant", answer)
        messages = message_instance.get_all(chat_id)
        messages_payload = [
            {
                "role": m.role,
                "content": m.content,
                "created_at": m.created_at.isoformat()
            }
            for m in messages
        ]
        return jsonify({
            "ok": True,
            "thread_id": chat_id,
            "assistant_id": ASSISTANT_ID,
            "analysis": answer,
            "prompt_text": prompt_text,
            "datasets": datasets,
            "dataset_meta": dataset_meta,
            "messages": messages_payload
        })

    except Exception as e:
        logging.exception("Error in /analyze")
        return jsonify({"ok": False, "error": str(e)}), 500
    finally:
        db.close()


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
    data = request.get_json(force=True) or {}
    chat_id = (data.get("thread_id") or "").strip()
    message = data.get("message")
    print(message)

    if not chat_id or not message:
        return jsonify({"ok": False, "error": "thread_id and message are required"}), 400

    try:
        client = get_client()

        response = client.responses.create(
            model="gpt-4.1",
            input=[
                {"role": "system", "content": "You are a data analyst"},
                {"role": "user", "content": message}
            ]
        )
        answer = response.output[0].content[0].text
        db = SessionLocal()
        message_instance = MessageService(db)
        message_instance.create(chat_id=chat_id, role="user", content=message)
        message_instance.create(chat_id, "assistant", answer)
        messages = message_instance.get_recent(chat_id, 100)

        return jsonify({
            "ok": True,
            "thread_id": chat_id,
            "assistant_id": ASSISTANT_ID,
            "answer": answer,
            "messages": messages
        })

    except Exception as e:
        logging.exception("Error in /chat")
        return jsonify({"ok": False, "error": str(e)}), 500
    finally:
        db.close()


if __name__ == "__main__":
    # Example:
    #   set OPENAI_API_KEY=...
    #   python ccopt_assistant.py
    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=True)
