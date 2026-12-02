from datetime import datetime

from database.models.chat import Chat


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

    def delete(self, chat_id):
        chat = self.get(chat_id)

        if not chat:
            return None

        self.db.delete(chat)
        self.db.commit()

        return chat_id
