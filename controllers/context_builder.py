import json
from .db_controller import get_messages, get_summary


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
    messages = get_messages(chat_id=chat_id, limit=20)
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
