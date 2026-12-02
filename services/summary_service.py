from database.models.summary import Summary


class SummaryService:

    def __init__(self, db):
        self.db = db

    def _get_row(self, chat_id):
        return self.db.query(Summary).filter_by(chat_id=chat_id).first()

    def get(self, chat_id):
        summary = self._get_row(chat_id)
        return summary.content if summary else None

    def create_or_update(self, chat_id, content):
        summary = self._get_row(chat_id)

        if summary:
            summary.content = content
        else:
            summary = Summary(chat_id=chat_id, content=content)
            self.db.add(summary)

        self.db.commit()
        return summary
