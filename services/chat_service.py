from datetime import datetime

from sqlalchemy import exists, func, select

from database.models.chat import Chat
from database.models.message import Message


class ChatService:

    def __init__(self, db):
        self.db = db

    def get(self, chat_id):
        return self.db.get(Chat, chat_id)

    def create(self):
        convo = Chat()
        self.db.add(convo)
        self.db.commit()
        return convo

    def set_meta(self, chat_id, meta):
        chat = self.get(chat_id)
        if not chat:
            return None
        chat.meta = {**(chat.meta or {}), **meta}  # new dict so SQLAlchemy sees the change
        chat.updated_at = datetime.utcnow()
        self.db.commit()
        return chat

    def list_recent(self, limit=30):
        """
        Chats that have at least one message, most recently active first.
        Each row: (id, first user question, time of the last message).
        """
        first_question = (
            select(Message.content)
            .where(Message.chat_id == Chat.id, Message.role == "user")
            .order_by(Message.created_at)
            .limit(1)
            .correlate(Chat)
            .scalar_subquery()
        )
        last_activity = (
            select(func.max(Message.created_at))
            .where(Message.chat_id == Chat.id)
            .correlate(Chat)
            .scalar_subquery()
        )
        query = (
            select(Chat.id, first_question.label("first_question"), last_activity.label("last_activity"))
            .where(exists().where(Message.chat_id == Chat.id))
            .order_by(last_activity.desc())
            .limit(limit)
        )
        return self.db.execute(query).all()

    def delete(self, chat_id):
        chat = self.get(chat_id)

        if not chat:
            return None

        self.db.delete(chat)
        self.db.commit()

        return chat_id
