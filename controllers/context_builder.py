import json

from .data_controller import get_chat_metrics, get_messages, get_summary
from .message_filter import find_relevant

ANALYST_INSTRUCTIONS = """\
You are a contact-centre analyst. Answer using METRICS_JSON below.

- METRICS_JSON holds KPIs pre-computed over ALL matching rows of two tables:
  Interactions (queue/contact records) and UserStatus (agent state durations).
  Read "definitions" for how each metric is calculated and "coverage" for how
  much data is behind it.
- Quote concrete numbers, agents, dates and intervals. Convert seconds to
  minutes or hours when that reads better.
- Only state what the metrics support. If a question needs data that isn't in
  METRICS_JSON, say so plainly and suggest what would answer it.
- Keep agent identifiers exactly as given.
- Respond in Markdown with short headings, lists or tables where helpful."""


def _context_messages(chat_id, user_input, metrics):
    system = ANALYST_INSTRUCTIONS
    if metrics:
        system += "\n\nMETRICS_JSON:\n" + json.dumps(metrics, ensure_ascii=False, separators=(",", ":"))
    else:
        system += "\n\nMETRICS_JSON: none available for this chat."

    summary = get_summary(chat_id)
    if summary:
        system += "\n\nSUMMARY OF EARLIER CONVERSATION:\n" + summary

    messages = [{"role": "system", "content": system}]
    messages += find_relevant(chat_id, user_input)
    messages.append({"role": "user", "content": str(user_input)})
    return messages


def build_analysis(chat_id, metrics, user_input):
    return _context_messages(chat_id, user_input, metrics)


def build_chat(chat_id, user_input):
    return _context_messages(chat_id, user_input, get_chat_metrics(chat_id))


def build_summary(chat_id):
    existing_summary = get_summary(chat_id)
    messages = get_messages(chat_id=chat_id, limit=20)
    text_block = "\n".join([
        f"{m['role'].upper()}: {m['content']}"
        for m in messages
    ])
    prompt = f"""
            You are maintaining a concise, structured summary of a conversation.

            Your task is to UPDATE the existing summary using the new messages.

            RULES:
            - Do NOT repeat information already in the summary.
            - Do NOT include irrelevant details or small talk.
            - Preserve important facts, numbers, decisions, and conclusions.
            - Keep the summary short and information-dense.
            - Write in clear bullet points.
            - Prefer facts over explanations.

            STRUCTURE:
            - User goals / questions
            - Key data points (metrics, dates, filters)
            - Important findings / conclusions
            - Decisions or changes in direction

            CURRENT SUMMARY:
            {existing_summary or "None"}

            NEW MESSAGES:
            {text_block}

            OUTPUT:
            Updated summary only. No explanations.
            """
    return prompt
