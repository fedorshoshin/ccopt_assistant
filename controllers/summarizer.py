from .data_controller import get_messages, count_messages, get_summary
from .context_builder import build_summary


def summarize(chat_id, client):
    if (count_messages(chat_id) % 20) != 0:
        return None
    prompt = build_summary(chat_id)
    response = client.responses.create(model="gpt-4.1", input=prompt)
    summary = response.output_text
    return summary
