from .data_controller import count_messages, create_or_update_summary
from .llm_client import LlmClient


def summarize(chat_id):
    count = count_messages(chat_id)
    if (count % 20) != 0:
        return None
    client = LlmClient()
    summary = client.summarize(chat_id)
    create_or_update_summary(chat_id, summary)
    return summary
