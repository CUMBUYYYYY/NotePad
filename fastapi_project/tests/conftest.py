"""Isolated database and real session authentication for every test."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from werkzeug.security import generate_password_hash
from pydantic import SecretStr
import app.main as main_module
from app.main import app, db_dep
from app.db.models import Base, User
from app.db.session_dep import get_db
from app.core.config import settings

@pytest.fixture
def db_session(tmp_path, monkeypatch):
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    monkeypatch.setattr(settings, 'APP_UPLOAD_FOLDER', str(tmp_path))
    monkeypatch.setattr(settings, 'TELEGRAM_BOT_TOKEN', SecretStr('123456789:' + 'A' * 35))
    monkeypatch.setattr(settings, 'TELEGRAM_BOT_USERNAME', 'notepad_test_bot')
    yield session
    session.close()
    engine.dispose()

@pytest.fixture
def users(db_session):
    users = [User(username=name, password_hash=generate_password_hash('test-password')) for name in ('alice', 'bob', 'outsider')]
    db_session.add_all(users)
    db_session.commit()
    return users

@pytest.fixture
def client(db_session, monkeypatch):
    monkeypatch.setattr(settings, 'SESSION_COOKIE_SECURE', False)
    # Startup must not migrate the real calendar or start real notifications.
    monkeypatch.setattr(main_module, 'init_db', lambda: None)
    monkeypatch.setattr(main_module, 'start_notification_scheduler', lambda: None)
    monkeypatch.setattr(settings, 'APP_ENV', 'development')
    def override_db():
        yield db_session
    app.dependency_overrides[db_dep] = override_db
    app.dependency_overrides[get_db] = override_db
    with TestClient(app, base_url='https://testserver') as client:
        yield client
    app.dependency_overrides.clear()

@pytest.fixture
def authenticated_client(client, users):
    response = client.post('/login', data={'username': users[0].username, 'password': 'test-password'}, follow_redirects=False)
    assert response.status_code == 303
    return client
