from database.models.summary import Summary


class SummaryService:

    def __init__(self, db):
        self.db = db

    def get(self, chat_id):
        summary = self.db.query(Summary).filter_by(chat_id=chat_id).first()
        if not summary:
            return None
        else:
            content = summary.content
            return content

    def create_or_update(self, chat_id, content):
        summary = self.get(chat_id)

        if summary:
            summary.content = content
        else:
            summary = Summary(chat_id=chat_id, content=content)
            self.db.add(summary)

        self.db.commit()
        return summary
