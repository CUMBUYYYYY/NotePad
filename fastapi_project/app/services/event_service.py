"""Event API service using the same mutations and history as HTML forms."""
from fastapi import HTTPException
from app.core.event_time import validate_event_datetime
from app.db.models import Event as EventModel, File
from app.services.collaboration import visible_events
from app.services.event_workflow import create_events, update_events, delete_events, remove_file


def require_event_datetime(value: str) -> str:
    try:
        return validate_event_datetime(value)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


class EventService:
    @staticmethod
    def get_event_by_id(db, event_id, user_id=None):
        return visible_events(db, user_id).filter(EventModel.id == event_id).first()

    @staticmethod
    def get_all_events(db, user_id=None):
        return visible_events(db, user_id).all()

    @staticmethod
    def create_event(db, event_data, files, user_id=None, frequency='none', count=1):
        return create_events(db, event_data.model_dump(), user_id,
                             [upload for upload, _ in files], frequency, count)[0]

    @staticmethod
    def update_event(db, event_id, update_data, user_id=None, scope='single'):
        event = db.query(EventModel).filter(EventModel.id == event_id, EventModel.user_id == user_id).first()
        if event is None:
            return None
        return update_events(db, event, update_data.model_dump(exclude_none=True), user_id, scope)

    @staticmethod
    def delete_event(db, event_id, user_id=None, scope='single'):
        event = db.query(EventModel).filter(EventModel.id == event_id, EventModel.user_id == user_id).first()
        if event is None:
            return False
        delete_events(db, event, user_id, scope)
        return True

    @staticmethod
    def delete_event_file(db, event_id, file_id, user_id=None):
        event = db.query(EventModel).filter(EventModel.id == event_id, EventModel.user_id == user_id).first()
        record = db.query(File).filter_by(id=file_id, event_id=event_id).first()
        if event is None or record is None:
            return False
        remove_file(db, event, record, user_id)
        return True
