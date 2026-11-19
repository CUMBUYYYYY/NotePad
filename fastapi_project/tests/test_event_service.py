"""
Тесты для EventService.
"""
import pytest
from app.services.event_service import EventService
from app.schemas.event import EventCreate
from sqlalchemy.orm import Session
from app.db.models import Event

def test_create_event(db_session: Session):
    # Тест создания события
    event_data = EventCreate(
        title="Тестовое событие",
        description="Описание для теста",
        event_date="2023-12-31T23:59:59"
    )
    
    # Вызываем сервис (без файлов для простоты теста логики БД)
    new_event = EventService.create_event(db_session, event_data, [])
    
    assert new_event.id is not None
    assert new_event.title == "Тестовое событие"
    
    # Проверяем, что запись сохранилась в БД
    db_event = db_session.query(Event).filter(Event.id == new_event.id).first()
    assert db_event is not None
    assert db_event.title == "Тестовое событие"

def test_get_event_by_id(db_session: Session):
    # Сначала создаем событие
    event_data = EventCreate(
        title="Событие для получения",
        description="Описание",
        event_date="2023-12-31T23:59:59"
    )
    created_event = EventService.create_event(db_session, event_data, [])
    
    # Тестируем получение
    retrieved_event = EventService.get_event_by_id(db_session, created_event.id)
    assert retrieved_event is not None
    assert retrieved_event.id == created_event.id
    assert retrieved_event.title == "Событие для получения"

def test_get_event_not_found(db_session: Session):
    # Тест получения несуществующего события
    event = EventService.get_event_by_id(db_session, 99999)
    assert event is None

def test_delete_event(db_session: Session):
    # Тест удаления события
    event_data = EventCreate(
        title="Событие для удаления",
        description="Описание",
        event_date="2023-12-31T23:59:59"
    )
    created_event = EventService.create_event(db_session, event_data, [])
    
    # Удаляем
    success = EventService.delete_event(db_session, created_event.id)
    assert success is True
    
    # Проверяем, что в БД его больше нет
    deleted_event = db_session.query(Event).filter(Event.id == created_event.id).first()
    assert deleted_event is None
