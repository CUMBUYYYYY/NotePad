"""
Схемы для событий.
"""
from pydantic import AfterValidator, BaseModel, ConfigDict, field_serializer
from datetime import datetime
from typing import Optional, List
from uuid import UUID
from typing import Annotated, Literal
from app.core.event_time import to_event_timezone, validate_event_datetime

Category = Literal['mailing', 'notification', 'training', 'work', 'meeting', 'other']
EventDate = Annotated[str, AfterValidator(validate_event_datetime)]

class EventBase(BaseModel):
    title: str
    description: Optional[str] = None
    event_date: str
    category: Category = 'other'
    group_id: Optional[int] = None

class EventCreate(EventBase):
    event_date: EventDate

class EventUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    event_date: Optional[EventDate] = None
    category: Optional[Category] = None

class Event(EventBase):
    id: int
    user_id: Optional[int] = None
    created_at: datetime
    author_name: str
    group_name: Optional[str] = None
    series_id: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

    @field_serializer('created_at')
    def serialize_created_at(self, value: datetime) -> datetime:
        return to_event_timezone(value)

class FileSchema(BaseModel):
    id: int
    original_name: str
    stored_name: str
    file_type: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

class EventWithFiles(Event):
    files: List[FileSchema] = []

class CommentSchema(BaseModel):
    id: int
    event_id: int
    user_id: int
    body: str
    created_at: datetime
    author_name: str
    model_config = ConfigDict(from_attributes=True)

    @field_serializer('created_at')
    def serialize_created_at(self, value: datetime) -> datetime:
        return to_event_timezone(value)
