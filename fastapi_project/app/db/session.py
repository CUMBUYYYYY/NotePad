"""
Управление сессиями базы данных.
"""
from pathlib import Path
from typing import Generator
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session, sessionmaker
from app.core.config import settings
from app.db.models import Base

DATABASE_URL = f"sqlite:///{Path(settings.APP_DATABASE_PATH).resolve().as_posix()}"
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)

def init_db() -> None:
    Path(settings.APP_DATABASE_PATH).parent.mkdir(parents=True, exist_ok=True)
    Path(settings.APP_UPLOAD_FOLDER).mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    with engine.begin() as connection:
        if "users" in inspector.get_table_names() and "avatar" not in {c["name"] for c in inspector.get_columns("users")}:
            connection.execute(text("ALTER TABLE users ADD COLUMN avatar TEXT NOT NULL DEFAULT ''"))
        if "events" in inspector.get_table_names() and "user_id" not in {c["name"] for c in inspector.get_columns("events")}:
            connection.execute(text("ALTER TABLE events ADD COLUMN user_id INTEGER"))
        if "users" in inspector.get_table_names() and "events" in inspector.get_table_names():
            first_user_id = connection.execute(text("SELECT id FROM users ORDER BY id LIMIT 1")).scalar()
            if first_user_id is not None:
                connection.execute(text("UPDATE events SET user_id = :user_id WHERE user_id IS NULL"), {"user_id": first_user_id})

def get_db_session() -> Generator[Session, None, None]:
    init_db()
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
