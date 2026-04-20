from services.chat_service import ChatService
from services.message_service import MessageService
from services.summary_service import SummaryService
from database.session import SessionLocal
import context_builder


def get_messages(chat_id, limit=100):
    db = SessionLocal()
    message_instance = MessageService(db)

    messages = message_instance.get_recent(chat_id, limit=limit)
    messages_payload = [
        {
            "role": m.role,
            "content": m.content,
        }
        for m in messages
    ]
    db.close()
    return messages_payload


def delete_chat(chat_id):
    db = SessionLocal()
    chat_service = ChatService(db)
    chat_service.delete(chat_id)
    db.close()


def get_or_create_chat(chat_id):
    db = SessionLocal()
    chat_service = ChatService(db)

    chat_object = chat_service.get(chat_id)

    if chat_object is None:
        chat_object = chat_service.create()

    chat_id = str(chat_object.id)
    db.close()
    return chat_id


def create_message(chat_id, role, content):
    db = SessionLocal()
    message_service = MessageService(db)
    message = message_service.create(chat_id, role, content)
    db.close()
    return message


def summarize(chat_id, client):
    db = SessionLocal()
    message_service = MessageService(db)
    if (message_service.get_count(chat_id) % 20) != 0:
        return
    prompt = context_builder.build_summary(chat_id)
    response = client.responses.create(
        model="gpt-4.1",
        input=prompt
    )
    new_summary = response.output_text
    summary_service = SummaryService(db)
    summary_service.create_or_update(chat_id, new_summary)
    db.close()


def get_summary(chat_id):
    db = SessionLocal()
    summary_service = SummaryService(db)
    summary = summary_service.get(chat_id)
    return summary
