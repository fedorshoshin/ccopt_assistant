import uuid

from services.chat_service import ChatService
from services.message_service import MessageService
from services.summary_service import SummaryService
from database.session import SessionLocal


def parse_chat_id(chat_id):
    """Returns a UUID, or None if chat_id is empty or not a valid UUID."""
    try:
        return uuid.UUID(str(chat_id).strip())
    except (TypeError, ValueError, AttributeError):
        return None


def chat_exists(chat_id) -> bool:
    chat_uuid = parse_chat_id(chat_id)
    if chat_uuid is None:
        return False
    with SessionLocal() as db:
        return ChatService(db).get(chat_uuid) is not None


def get_messages(chat_id, limit=100):
    chat_uuid = parse_chat_id(chat_id)
    if chat_uuid is None:
        return []
    with SessionLocal() as db:
        messages = MessageService(db).get_recent(chat_uuid, limit=limit)
        return [{"role": m.role, "content": m.content} for m in messages]


def list_chats(limit=30):
    """Recent chats for the GUI tabs, titled by their first question."""
    with SessionLocal() as db:
        rows = ChatService(db).list_recent(limit)
    return [
        {
            "id": str(chat_id),
            "title": _title(first_question),
            "last_activity": last_activity.isoformat() if last_activity else None,
        }
        for chat_id, first_question, last_activity in rows
    ]


def _title(question, max_length=40):
    text = " ".join(str(question or "").split()) or "Untitled chat"
    return text if len(text) <= max_length else text[: max_length - 1].rstrip() + "…"


def delete_chat(chat_id):
    """Returns the deleted chat id, or None if it didn't exist."""
    chat_uuid = parse_chat_id(chat_id)
    if chat_uuid is None:
        return None
    with SessionLocal() as db:
        return ChatService(db).delete(chat_uuid)


def get_or_create_chat(chat_id):
    """Reuses an existing chat, otherwise creates a new one (also for invalid ids)."""
    chat_uuid = parse_chat_id(chat_id)
    with SessionLocal() as db:
        chat_service = ChatService(db)
        chat_object = chat_service.get(chat_uuid) if chat_uuid else None
        if chat_object is None:
            chat_object = chat_service.create()
        return str(chat_object.id)


def set_chat_metrics(chat_id, metrics):
    """Stores the KPIs a chat is about, so follow-up questions can use them."""
    with SessionLocal() as db:
        ChatService(db).set_meta(parse_chat_id(chat_id), {"metrics": metrics})


def get_chat_metrics(chat_id):
    chat_uuid = parse_chat_id(chat_id)
    if chat_uuid is None:
        return None
    with SessionLocal() as db:
        chat = ChatService(db).get(chat_uuid)
        return (chat.meta or {}).get("metrics") if chat else None


def create_message(chat_id, role, content):
    with SessionLocal() as db:
        MessageService(db).create(parse_chat_id(chat_id), role, content)


def count_messages(chat_id):
    with SessionLocal() as db:
        return MessageService(db).get_count(parse_chat_id(chat_id))


def create_or_update_summary(chat_id, content):
    with SessionLocal() as db:
        SummaryService(db).create_or_update(parse_chat_id(chat_id), content)


def get_summary(chat_id):
    chat_uuid = parse_chat_id(chat_id)
    if chat_uuid is None:
        return None
    with SessionLocal() as db:
        return SummaryService(db).get(chat_uuid)
