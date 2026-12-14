"""Database setup: connection, table and the session dependency."""

import os

from sqlalchemy import Column, Float, Integer, String, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

# By default the database is a local file. Docker changes this with an
# environment variable, so the code is the same in both places.
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./predictions.db")

# check_same_thread=False is needed because FastAPI can handle one request
# in more than one thread, and SQLite does not allow that by default.
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()


class Prediction(Base):
    """One row per text analysed by the API."""

    __tablename__ = "predictions"

    id = Column(Integer, primary_key=True)
    text = Column(String, nullable=False)
    prediction = Column(String, nullable=False)
    confidence = Column(Float, nullable=False)


def get_db():
    """Give each request its own session and always close it at the end.

    The code after `yield` runs when the request finishes, even if the
    endpoint raised an error, so connections are never left open.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
