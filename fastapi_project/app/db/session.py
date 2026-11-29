"""
Управление сессиями базы данных.
"""
from pathlib import Path
import sqlite3
import secrets
from typing import Generator
from sqlalchemy import create_engine, inspect, text, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from app.core.config import settings
from app.db.models import Base, Event, ReminderDelivery


@event.listens_for(Engine, 'connect')
def sqlite_search_functions(connection, record):
    if isinstance(connection, sqlite3.Connection):
        connection.create_function('unicode_casefold', 1, lambda value: (value or '').casefold(), deterministic=True)

DATABASE_URL = f"sqlite:///{Path(settings.APP_DATABASE_PATH).resolve().as_posix()}"
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)

def init_db() -> None:
    Path(settings.APP_DATABASE_PATH).parent.mkdir(parents=True, exist_ok=True)
    Path(settings.APP_UPLOAD_FOLDER).mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    with engine.begin() as connection:
        if 'notifications_enabled' not in {c['name'] for c in inspector.get_columns('group_members')}:
            connection.execute(text('ALTER TABLE group_members ADD COLUMN notifications_enabled INTEGER NOT NULL DEFAULT 1'))
        legacy_ledger = 'reminder_deliveries_legacy' in inspector.get_table_names()
        if 'reminder_slot' not in {c['name'] for c in inspector.get_columns('reminder_deliveries')}:
            # Rebuild the composite key, preserving successful deliveries across upgrades.
            connection.execute(text('ALTER TABLE reminder_deliveries RENAME TO reminder_deliveries_legacy'))
            ReminderDelivery.__table__.create(connection)
            legacy_ledger = True
        if legacy_ledger:
            connection.execute(text('''INSERT OR IGNORE INTO reminder_deliveries
                (user_id, event_id, event_time, chat_id, reminder_slot, status, claimed_at)
                SELECT user_id, event_id, event_time, chat_id, 'primary', status, claimed_at
                FROM reminder_deliveries_legacy'''))
            connection.execute(text('DROP TABLE reminder_deliveries_legacy'))
        user_columns = {c['name'] for c in inspector.get_columns('users')}
        if 'reminder_minutes' not in user_columns:
            connection.execute(text('ALTER TABLE users ADD COLUMN reminder_minutes INTEGER NOT NULL DEFAULT 60'))
        for column in ('telegram_token_encrypted', 'telegram_chat_id'):
            if column not in user_columns:
                connection.execute(text(f"ALTER TABLE users ADD COLUMN {column} TEXT NOT NULL DEFAULT ''"))
        event_columns = {c['name'] for c in inspector.get_columns('events')}
        if 'series_id' not in event_columns:
            connection.execute(text('ALTER TABLE events ADD COLUMN series_id TEXT REFERENCES event_series(id)'))
        if 'category' not in event_columns:
            connection.execute(text("ALTER TABLE events ADD COLUMN category TEXT NOT NULL DEFAULT 'other'"))
        if 'group_id' not in event_columns:
            connection.execute(text('ALTER TABLE events ADD COLUMN group_id INTEGER REFERENCES groups(id)'))
            # Preserve the previous shared calendar for existing users, once only.
            users = connection.execute(text('SELECT id FROM users ORDER BY id')).scalars().all()
            if users:
                result = connection.execute(text('INSERT INTO groups (name, invite_code, owner_id) VALUES (:name, :code, :owner)'), {'name': 'Общая группа', 'code': secrets.token_urlsafe(18), 'owner': users[0]})
                group_id = result.lastrowid
                for user_id in users:
                    connection.execute(text('INSERT INTO group_members (group_id, user_id) VALUES (:group_id, :user_id)'), {'group_id': group_id, 'user_id': user_id})
                connection.execute(text('UPDATE events SET group_id = :group_id'), {'group_id': group_id})
        if "users" in inspector.get_table_names() and "avatar" not in {c["name"] for c in inspector.get_columns("users")}:
            connection.execute(text("ALTER TABLE users ADD COLUMN avatar TEXT NOT NULL DEFAULT ''"))
        if "events" in inspector.get_table_names() and "user_id" not in {c["name"] for c in inspector.get_columns("events")}:
            connection.execute(text("ALTER TABLE events ADD COLUMN user_id INTEGER"))
        if "users" in inspector.get_table_names() and "events" in inspector.get_table_names():
            first_user_id = connection.execute(text("SELECT id FROM users ORDER BY id LIMIT 1")).scalar()
            if first_user_id is not None:
                connection.execute(text("UPDATE events SET user_id = :user_id WHERE user_id IS NULL"), {"user_id": first_user_id})
        for index in Event.__table__.indexes:
            index.create(connection, checkfirst=True)

def get_db_session() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
