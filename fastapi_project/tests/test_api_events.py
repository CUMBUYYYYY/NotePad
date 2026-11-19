"""
Тесты для API эндпоинтов событий.
"""
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.db.models import Base
from app.core.config import settings
import os

# Используем TestClient для имитации запросов
client = TestClient(app)

def test_get_events_requires_authentication():
    # Проверяем, что список событий доступен
    response = client.get("/api/v1/events")
    assert response.status_code == 401

def test_get_event_requires_authentication():
    # Проверяем обработку несуществующего ID
    response = client.get("/api/v1/events/999999")
    assert response.status_code == 401

def test_create_event_basic(authenticated_client):
    # Тест создания события без файлов (через Form-данные)
    # В реальности мы передаем данные как multipart/form-data
    data = {
        "title": "Новое событие",
        "description": "Тестовое описание",
        "event_date": "2024-12-31T23:59:59"
    }
    response = authenticated_client.post("/api/v1/events/", data=data)
    # Поскольку в текущем сервисе файлы обязательны как список, 
    # этот тест может потребовать уточнения в коде сервиса или передачи пустого списка.
    assert response.status_code in [200, 201]
