import re
from . import data_controller

STOPWORDS = {
    "the", "is", "at", "which", "on", "for", "a", "an",
    "and", "or", "but", "why", "how", "what", "when",
    "did", "does", "do", "to", "of", "in"
}


RECENT_MESSAGES = 4
MAX_RELEVANT = 20


def find_relevant(chat_id, user_input):
    """
    Picks past messages for the prompt: the last few (so short follow-ups like
    "why?" keep their context) plus older ones sharing keywords with the
    question. Returned in chronological order.
    """
    keywords = __extract_keywords(user_input)
    messages = data_controller.get_messages(chat_id, 100)

    recent = set(range(max(0, len(messages) - RECENT_MESSAGES), len(messages)))
    scored = [
        (i, __score_message(m, keywords))
        for i, m in enumerate(messages)
        if i not in recent
    ]
    scored = [s for s in scored if s[1] > 0]
    scored.sort(key=lambda x: x[1], reverse=True)

    keep = recent | {i for i, _ in scored[:MAX_RELEVANT - len(recent)]}
    return [messages[i] for i in sorted(keep)]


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
