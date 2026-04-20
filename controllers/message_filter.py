import re
from . import data_controller

STOPWORDS = {
    "the", "is", "at", "which", "on", "for", "a", "an",
    "and", "or", "but", "why", "how", "what", "when",
    "did", "does", "do", "to", "of", "in"
}


def find_relevant(chat_id, user_input):
    keywords = __extract_keywords(user_input)
    messages = data_controller.get_messages(chat_id, 100)

    scored = [
        (m, __score_message(m, keywords))
        for m in messages
    ]

    scored = [m for m in scored if m[1] > 0]

    scored.sort(key=lambda x: x[1], reverse=True)

    return [m[0] for m in scored[:20]]


def __extract_keywords(text):
    words = re.findall(r"\b\w+\b", text.lower())
    return [w for w in words if w not in STOPWORDS and len(w) > 2]


def __score_message(message, keywords):
    content = message["content"].lower()
    score = 0

    for kw in keywords:
        if kw in content:
            score += 1

    return score
