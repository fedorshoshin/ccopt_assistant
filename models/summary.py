from .base import Base
import uuid
from sqlalchemy import Column, Text, DateTime, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from datetime import datetime


class Summary(Base):
    __tablename__ = "summaries"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    conversation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        index=True
    )

    content = Column(Text, nullable=False)

    last_message_id = Column(
        UUID(as_uuid=True),
        ForeignKey("messages.id"),
        nullable=True
    )

    created_at = Column(DateTime, default=datetime.utcnow)

    conversation = relationship("Conversation", backref="summaries")
