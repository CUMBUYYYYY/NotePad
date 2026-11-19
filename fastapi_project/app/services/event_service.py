"""
Сервисы для работы с событиями.
"""
import os
from typing import List, Optional
from datetime import datetime
from sqlalchemy.orm import Session
from app.db.models import Event as EventModel, File, User
from app.schemas.event import EventCreate, EventUpdate, Event as EventSchema, FileSchema
from app.core.config import settings
from fastapi import HTTPException, UploadFile, File as FastAPIFile

ALLOWED_UPLOAD_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp", "application/pdf", "text/plain"}

class EventService:
    @staticmethod
    def get_event_by_id(db: Session, event_id: int, user_id: int | None = None) -> Optional[EventModel]:
        query = db.query(EventModel).filter(EventModel.id == event_id)
        if user_id is not None: query = query.filter(EventModel.user_id == user_id)
        return query.first()

    @staticmethod
    def get_all_events(db: Session, user_id: int | None = None) -> List[EventModel]:
        query = db.query(EventModel)
        if user_id is not None: query = query.filter(EventModel.user_id == user_id)
        return query.all()

    @staticmethod
    def create_event(db: Session, event_data: EventCreate, files: List[tuple], user_id: int | None = None) -> EventModel:
        # event_data contains title, description, event_date
        new_event = EventModel(
            title=event_data.title,
            description=event_data.description,
            event_date=event_data.event_date,
            user_id=user_id
        )
        db.add(new_event)
        db.commit()
        db.refresh(new_event)

        # Handle file uploads
        for file_obj, original_name in files:
            if file_obj.filename == "":
                continue
            if (file_obj.content_type or "").lower() not in ALLOWED_UPLOAD_TYPES:
                raise HTTPException(status_code=415, detail="Unsupported file type")
            
            ext = os.path.splitext(original_name)[1]
            stored_name = f"{new_event.id}_{datetime.now().strftime('%Y%m%d%H%M%S%f')}{ext}"
            file_path = os.path.join(settings.APP_UPLOAD_FOLDER, stored_name)
            
            with open(file_path, "wb") as buffer:
                data = file_obj.file.read(settings.MAX_CONTENT_LENGTH + 1)
                if len(data) > settings.MAX_CONTENT_LENGTH:
                    raise HTTPException(status_code=413, detail="File is too large")
                buffer.write(data)
            
            new_file = File(
                event_id=new_event.id,
                original_name=original_name,
                stored_name=stored_name,
                file_type=file_obj.content_type or 'application/octet-stream'
            )
            db.add(new_file)
            
        db.commit()
        db.refresh(new_event)
        return new_event

    @staticmethod
    def update_event(db: Session, event_id: int, update_data: EventUpdate, user_id: int | None = None) -> Optional[EventModel]:
        query = db.query(EventModel).filter(EventModel.id == event_id)
        if user_id is not None: query = query.filter(EventModel.user_id == user_id)
        event = query.first()
        if not event:
            return None
        
        if update_data.title is not None:
            event.title = update_data.title
        if update_data.description is not None:
            event.description = update_data.description
        if update_data.event_date is not None:
            event.event_date = update_data.event_date
            
        db.commit()
        db.refresh(event)
        return event

    @staticmethod
    def delete_event(db: Session, event_id: int, user_id: int | None = None) -> bool:
        query = db.query(EventModel).filter(EventModel.id == event_id)
        if user_id is not None: query = query.filter(EventModel.user_id == user_id)
        event = query.first()
        if not event:
            return False
        
        # Delete files from disk
        files = db.query(File).filter(File.event_id == event_id).all()
        for f in files:
            file_path = os.path.join(settings.APP_UPLOAD_FOLDER, f.stored_name)
            if os.path.exists(file_path):
                os.remove(file_path)
            db.delete(f)
            
        db.delete(event)
        db.commit()
        return True

    @staticmethod
    def delete_event_file(db: Session, event_id: int, file_id: int) -> bool:
        file_record = db.query(File).filter(File.id == file_id, File.event_id == event_id).first()
        if not file_record:
            return False
        
        file_path = os.path.join(settings.APP_UPLOAD_FOLDER, file_record.stored_name)
        if os.path.exists(file_path):
            os.remove(file_path)
        
        db.delete(file_record)
        db.commit()
        return True
