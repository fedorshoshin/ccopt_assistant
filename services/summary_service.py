from database.models.summary import Summary


class SummaryService:

    def __init__(self, db, client):
        self.db = db
        self.client = client

    def get(self, chat_id):
        summary = self.db.query(Summary).filter_by(chat_id=chat_id).first()
        if not summary:
            return None
        else:
            content = summary.content
            return content

    def upsert(self, chat_id, content):
        summary = self.get(chat_id)

        if summary:
            summary.content = content
        else:
            summary = Summary(chat_id=chat_id, content=content)
            self.db.add(summary)

        self.db.commit()
        return summary

    def build_summary(self, messages, existing_summary=None):
        text_block = "\n".join([
            f"{m.role.upper()}: {m.content}"
            for m in messages
        ])
        prompt = f"""
        You are maintaining a concise, structured summary of a conversation.

        Your task is to UPDATE the existing summary using the new messages.

        RULES:
        - Do NOT repeat information already in the summary.
        - Do NOT include irrelevant details or small talk.
        - Preserve important facts, numbers, decisions, and conclusions.
        - Keep the summary short and information-dense.
        - Write in clear bullet points.
        - Prefer facts over explanations.

        STRUCTURE:
        - User goals / questions
        - Key data points (metrics, dates, filters)
        - Important findings / conclusions
        - Decisions or changes in direction

        CURRENT SUMMARY:
        {existing_summary or "None"}

        NEW MESSAGES:
        {text_block}

        OUTPUT:
        Updated summary only. No explanations.
        """

        response = self.client.responses.create(
            model="gpt-4.1-mini",
            input=prompt
        )

        return response.output_text

    def update_summary(self, chat_id, messages):
        existing = self.get(chat_id)
        existing_text = existing.content if existing else None

        new_summary = self.build_summary(messages, existing_text)

        return self.upsert(chat_id, new_summary)
