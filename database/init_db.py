from session import engine
from models.base import Base

from models import Chat, Message, Summary


def init_db():
    Base.metadata.create_all(bind=engine)


if __name__ == "__main__":
    init_db()
