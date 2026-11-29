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
from app.schemas.event import EventCreate, EventUpdate, Event, Category, CommentSchema
from app.services.event_service import EventService, require_event_datetime
from app.services.collaboration import add_comment, require_event
from app.db.models import Comment

router = APIRouter()

def require_api_auth(request: Request) -> int:
    if not request.session.get("logged_in") or not request.session.get('user_id'):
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
    category: Category = Form('other'),
    group_id: Optional[int] = Form(None),
    repeat: str = Form('none'),
    repeat_count: int = Form(10),
    files: List[UploadFile] = File(default=[]),
    db: Session = Depends(get_db)
):
    event_data = EventCreate(
        title=title,
        description=description,
        event_date=require_event_datetime(event_date),
        category=category,
        group_id=group_id,
    )
    
    file_list = []
    for file_obj in files:
        file_list.append((file_obj, file_obj.filename))
        
    new_event = EventService.create_event(db, event_data, file_list, user_id, repeat, repeat_count)
    return new_event

@router.put("/{event_id}", response_model=Event)
def update_event(
    event_id: int,
    user_id: int = Depends(require_api_auth),
    title: Optional[str] = Form(None),
    description: Optional[str] = Form(None),
    event_date: Optional[str] = Form(None),
    category: Optional[Category] = Form(None),
    scope: str = Form('single'),
    db: Session = Depends(get_db)
):
    updated_event = EventService.update_event(
        db, 
        event_id, 
        EventUpdate(title=title, description=description, event_date=require_event_datetime(event_date) if event_date is not None else None, category=category),
        user_id,
        scope,
    )
    if not updated_event:
        raise HTTPException(status_code=404, detail="Event not found")
    return updated_event

@router.delete("/{event_id}", status_code=204)
def delete_event(event_id: int, scope: str = 'single', user_id: int = Depends(require_api_auth), db: Session = Depends(get_db)):
    success = EventService.delete_event(db, event_id, user_id, scope)
    if not success:
        raise HTTPException(status_code=404, detail="Event not found")
    return None


@router.get('/{event_id}/comments', response_model=List[CommentSchema])
def get_comments(event_id: int, user_id: int = Depends(require_api_auth), db: Session = Depends(get_db)):
    require_event(db, event_id, user_id)
    return db.query(Comment).filter_by(event_id=event_id).order_by(Comment.created_at, Comment.id).all()


@router.post('/{event_id}/comments', response_model=CommentSchema, status_code=201)
def create_comment(event_id: int, body: str = Form(...), user_id: int = Depends(require_api_auth), db: Session = Depends(get_db)):
    return add_comment(db, user_id, event_id, body)

