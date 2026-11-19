"""
Настройки для тестирования (Fixtures).
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient
from starlette.requests import Request
from app.main import app
from app.api.v1.api import require_api_auth
from app.db.models import Base
from app.core.config import settings

# Используем отдельную БД для тестов
TEST_DATABASE_URL = "sqlite:///./test_db.sqlite"
engine = create_engine(TEST_DATABASE_URL, connect_args={"check_same_thread": False})
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

@pytest.fixture(scope="session", autouse=True)
def setup_test_db():
    # Создаем таблицы
    Base.metadata.create_all(bind=engine)
    yield
    # Удаляем таблицы после завершения всех тестов
    Base.metadata.drop_all(bind=engine)

@pytest.fixture
def db_session():
    connection = TestingSessionLocal()
    yield connection
    connection.close()

@pytest.fixture
def client():
    # Переопределяем настройки БД только для тестов, если это необходимо
    # В данном случае мы просто используем стандартный TestClient
    return TestClient(app)

@pytest.fixture
def authenticated_client():
    def fake_auth(request: Request):
        request.state.user_id = None
    app.dependency_overrides[require_api_auth] = fake_auth
    yield TestClient(app)
    app.dependency_overrides.pop(require_api_auth, None)
