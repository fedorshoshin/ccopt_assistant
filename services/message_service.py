# services/message_service.py

from database.models.message import Message


class MessageService:

    def __init__(self, db):
        self.db = db

    def create(self, chat_id, role, content, response_id=None):
        msg = Message(
            chat_id=chat_id,
            role=role,
            content=content,
            response_id=response_id
        )
        self.db.add(msg)
        self.db.commit()
        return msg

    def get_count(self, chat_id):
        count = self.db.query(Message).filter_by(chat_id=chat_id).count()
        return count

    def get_recent(self, chat_id, limit=20):
        messages = (
            self.db.query(Message)
            .filter(Message.chat_id == chat_id)
            .order_by(Message.created_at.desc())
            .limit(limit)
            .all()
        )
        return list(reversed(messages))  # chronological

    def get_all(self, chat_id):
        return (
            self.db.query(Message)
            .filter(Message.chat_id == chat_id)
            .order_by(Message.created_at.asc())
            .all()
        )
