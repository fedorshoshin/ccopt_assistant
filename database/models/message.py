import uuid
from datetime import datetime

from sqlalchemy import String, ForeignKey, Integer, Column, Text, DateTime, Index
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from .base import Base


class Message(Base):
    __tablename__ = "messages"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    chat_id = Column(
        UUID(as_uuid=True),
        ForeignKey("chats.id", ondelete="CASCADE"),
        index=True
    )

    role = Column(String(20), nullable=False)  # user | assistant | system
    content = Column(Text, nullable=False)
    response_id = Column(String, nullable=True)
    tokens = Column(Integer, nullable=True)
    meta = Column(JSONB, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    chat = relationship("Chat", back_populates="messages")

    __table_args__ = (
        Index("idx_messages_chat_id_created_at", "chat_id", "created_at"),
    )
