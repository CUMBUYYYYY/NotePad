"""
Схемы для событий.
"""
from pydantic import BaseModel, ConfigDict
from datetime import datetime
from typing import Optional, List
from uuid import UUID

class EventBase(BaseModel):
    title: str
    description: Optional[str] = None
    event_date: str

class EventCreate(EventBase):
    pass

class EventUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    event_date: Optional[str] = None

class Event(EventBase):
    id: int
    user_id: Optional[int] = None

    model_config = ConfigDict(from_attributes=True)

class FileSchema(BaseModel):
    id: int
    original_name: str
    stored_name: str
    file_type: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

class EventWithFiles(Event):
    files: List[FileSchema] = []
