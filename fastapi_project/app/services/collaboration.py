"""Shared access rules for calendar pages and API endpoints."""
import secrets

from fastapi import HTTPException
from sqlalchemy import false, or_, select
from sqlalchemy.orm import Session

from app.db.models import Comment, Event, Group, GroupMember, User

CATEGORIES = {
    'mailing': 'Рассылка',
    'notification': 'Оповещение',
    'training': 'Обучение',
    'work': 'Работа',
    'meeting': 'Встреча',
    'other': 'Другое',
}


def visible_events(db: Session, user_id: int | None):
    query = db.query(Event)
    if user_id is None:
        return query.filter(false())
    memberships = select(GroupMember.group_id).where(GroupMember.user_id == user_id)
    return query.filter(or_(Event.user_id == user_id, Event.group_id.in_(memberships)))


def user_groups(db: Session, user_id: int):
    return db.query(Group).join(GroupMember).filter(GroupMember.user_id == user_id).order_by(Group.name).all()


def check_group(db: Session, user_id: int | None, group_id: int | None):
    if group_id is not None and (user_id is None or db.get(GroupMember, (group_id, user_id)) is None):
        raise HTTPException(status_code=403, detail='Вы не состоите в этой группе')


def require_event(db: Session, event_id: int, user_id: int, edit: bool = False):
    event = visible_events(db, user_id).filter(Event.id == event_id).first()
    if event is None:
        raise HTTPException(status_code=404, detail='Событие не найдено')
    if edit and event.user_id != user_id:
        raise HTTPException(status_code=403, detail='Изменять событие может только автор')
    return event


def create_group(db: Session, user_id: int, name: str):
    name = name.strip()
    if not 1 <= len(name) <= 100:
        raise HTTPException(status_code=422, detail='Название группы: от 1 до 100 символов')
    group = Group(name=name, owner_id=user_id, invite_code=secrets.token_urlsafe(18))
    db.add(group)
    db.flush()
    db.add(GroupMember(group_id=group.id, user_id=user_id))
    db.commit()
    return group


def join_group(db: Session, user_id: int, invite_code: str):
    group = db.query(Group).filter_by(invite_code=invite_code.strip()).first()
    if group is None:
        raise HTTPException(status_code=404, detail='Группа с таким кодом не найдена')
    if db.get(GroupMember, (group.id, user_id)) is None:
        db.add(GroupMember(group_id=group.id, user_id=user_id))
        db.commit()
    return group


def leave_group(db: Session, user_id: int, group_id: int):
    membership = db.get(GroupMember, (group_id, user_id))
    if membership is None:
        raise HTTPException(status_code=404, detail='Группа не найдена или вы не состоите в ней')
    group = db.get(Group, group_id)
    remaining = db.query(GroupMember).filter(
        GroupMember.group_id == group_id, GroupMember.user_id != user_id,
    ).order_by(GroupMember.user_id).all()
    name = group.name
    if not remaining:
        # Keep events, comments and attachments when the last member leaves.
        db.query(Event).filter(Event.group_id == group_id).update(
            {Event.group_id: None}, synchronize_session='fetch',
        )
        db.delete(group)
    else:
        if group.owner_id == user_id:
            group.owner_id = remaining[0].user_id
        db.delete(membership)
    db.commit()
    return name


def add_comment(db: Session, user_id: int, event_id: int, body: str):
    require_event(db, event_id, user_id)
    body = body.strip()
    if not 1 <= len(body) <= 5000:
        raise HTTPException(status_code=422, detail='Комментарий: от 1 до 5000 символов')
    comment = Comment(event_id=event_id, user_id=user_id, body=body)
    db.add(comment)
    db.commit()
    db.refresh(comment)
    return comment


def delete_comment(db: Session, user_id: int, event_id: int, comment_id: int) -> None:
    require_event(db, event_id, user_id)
    comment = db.query(Comment).filter_by(id=comment_id, event_id=event_id).first()
    if comment is None:
        raise HTTPException(status_code=404, detail='Комментарий не найден')
    user = db.get(User, user_id)
    if user is None or (comment.user_id != user_id and user.username != 'admin'):
        raise HTTPException(status_code=403, detail='Удалять комментарий может только его автор или администратор')
    db.delete(comment)
    db.commit()
