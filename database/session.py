from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from dotenv import load_dotenv
import os

load_dotenv()

# Set SQL_ECHO=1 to log every SQL statement.
engine = create_engine(os.getenv('DATABASE_URL'), echo=os.getenv('SQL_ECHO') == '1')

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)
