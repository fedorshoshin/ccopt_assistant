import json

from .data_controller import get_messages, get_summary
from .message_filter import find_relevant


def build_analysis(chat_id, datasets, user_input):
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
            + str(user_input)
    )
    summary = get_summary(chat_id)
    messages = find_relevant(chat_id, user_input)

    messages.append({
        "role": "user",
        "content": prompt_text,
    })
    if summary:
        messages.append({
            "role": "system",
            "content": summary,
        })
    return messages


def build_chat(chat_id, user_input):
    summary = get_summary(chat_id)
    messages = find_relevant(chat_id, user_input)

    messages.append({
        "role": "user",
        "content": user_input,
    })
    if summary:
        messages.append({
            "role": "system",
            "content": summary,
        })
    return messages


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
