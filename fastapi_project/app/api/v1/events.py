"""
Event routes.
"""
"""
Event routes.
"""
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Form
from typing import List, Optional
from datetime import datetime
from sqlalchemy.orm import Session
from app.db.session_dep import get_db
from app.schemas.event import EventCreate, EventUpdate, Event
from app.services.event_service import EventService

router = APIRouter()

def require_api_auth(request: Request) -> int:
    if not request.session.get("logged_in"):
        raise HTTPException(status_code=401, detail="Authentication required")
    return request.session.get("user_id")

@router.get("/", response_model=List[Event])
def get_events(user_id: int = Depends(require_api_auth), db: Session = Depends(get_db)):
    return EventService.get_all_events(db, user_id)

@router.get("/{event_id}", response_model=Event)
def get_event(event_id: int, user_id: int = Depends(require_api_auth), db: Session = Depends(get_db)):
    event = EventService.get_event_by_id(db, event_id, user_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    return event

@router.post("/", response_model=Event, status_code=201)
async def create_event(
    user_id: int = Depends(require_api_auth),
    title: str = Form(...),
    description: Optional[str] = Form(None),
    event_date: str = Form(...),
    files: List[UploadFile] = File(default=[]),
    db: Session = Depends(get_db)
):
    event_data = EventCreate(
        title=title,
        description=description,
        event_date=event_date
    )
    
    file_list = []
    for file_obj in files:
        file_list.append((file_obj, file_obj.filename))
        
    new_event = EventService.create_event(db, event_data, file_list, user_id)
    return new_event

@router.put("/{event_id}", response_model=Event)
def update_event(
    event_id: int,
    user_id: int = Depends(require_api_auth),
    title: Optional[str] = Form(None),
    description: Optional[str] = Form(None),
    event_date: Optional[str] = Form(None),
    db: Session = Depends(get_db)
):
    updated_event = EventService.update_event(
        db, 
        event_id, 
        EventUpdate(title=title, description=description, event_date=event_date if event_date else None),
        user_id,
    )
    if not updated_event:
        raise HTTPException(status_code=404, detail="Event not found")
    return updated_event

@router.delete("/{event_id}", status_code=204)
def delete_event(event_id: int, user_id: int = Depends(require_api_auth), db: Session = Depends(get_db)):
    success = EventService.delete_event(db, event_id, user_id)
    if not success:
        raise HTTPException(status_code=404, detail="Event not found")
    return None

