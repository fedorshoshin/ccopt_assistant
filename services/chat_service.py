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

    def get_or_create(self, chat_id):
        chat = self.get(chat_id)
        if chat is None:
            return self.create().id
        return chat.id

    def delete(self, chat_id):
        chat = self.get(chat_id)

        if not chat:
            return None

        self.db.delete(chat)
        self.db.commit()

        return chat_id
