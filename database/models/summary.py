from .base import Base
import uuid
from sqlalchemy import Column, Text, DateTime, ForeignKey, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from datetime import datetime


class Summary(Base):
    __tablename__ = "summaries"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    chat_id = Column(
        UUID(as_uuid=True),
        ForeignKey("chats.id", ondelete="CASCADE"),
        index=True
    )
    content = Column(Text, nullable=False)
    last_message_id = Column(
        UUID(as_uuid=True),
        ForeignKey("messages.id"),
        nullable=True
    )
    created_at = Column(DateTime, default=datetime.utcnow)
    chat = relationship("Chat", back_populates="summary")

    __table_args__ = (
        Index("idx_summaries_chat_id", "chat_id"),
    )
