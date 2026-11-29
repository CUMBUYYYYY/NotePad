"""Search only the events the current user can see."""
from datetime import date, datetime
from fastapi import HTTPException
from sqlalchemy import and_, func, or_
from app.core.event_time import EVENT_TIMEZONE
from app.db.models import Comment, CommentRead, Event, User
from app.services.collaboration import CATEGORIES, check_group, visible_events

SORT_OPTIONS = {'date_asc': 'Сначала ближайшие по дате', 'date_desc': 'Сначала поздние по дате',
                'created_desc': 'Сначала новые'}


def filtered_events(db, user_id, q='', category='', group='', author_id=None,
                    date_from='', date_to='', period='', unread=False, sort='date_asc'):
    q = q.strip()
    if len(q) > 200:
        raise HTTPException(422, 'Поисковый запрос не должен превышать 200 символов.')
    if category and category not in CATEGORIES:
        raise HTTPException(422, 'Неизвестная категория.')
    if period not in ('', 'upcoming', 'past') or sort not in SORT_OPTIONS:
        raise HTTPException(422, 'Неизвестный фильтр или порядок сортировки.')
    for value in (date_from, date_to):
        if value:
            try:
                if date.fromisoformat(value).isoformat() != value:
                    raise ValueError
            except ValueError:
                raise HTTPException(422, 'Укажите корректные границы периода.') from None
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, 'Начало периода должно быть не позже окончания.')
    query = visible_events(db, user_id)
    if q:
        folded = q.casefold()
        query = query.filter(or_(
            func.unicode_casefold(Event.title).contains(folded, autoescape=True),
            func.unicode_casefold(Event.description).contains(folded, autoescape=True),
            Event.author.has(func.unicode_casefold(User.username).contains(folded, autoescape=True)),
        ))
    if category:
        query = query.filter(Event.category == category)
    if group == 'personal':
        query = query.filter(Event.group_id.is_(None))
    elif group:
        try:
            group_id = int(group)
        except ValueError:
            raise HTTPException(422, 'Некорректная группа.') from None
        check_group(db, user_id, group_id)
        query = query.filter(Event.group_id == group_id)
    if author_id is not None:
        query = query.filter(Event.user_id == author_id)
    if date_from:
        query = query.filter(Event.event_date >= date_from)
    if date_to:
        query = query.filter(Event.event_date < date_to + 'T24')
    if period:
        now = datetime.now(EVENT_TIMEZONE).replace(tzinfo=None).isoformat(timespec='minutes')
        query = query.filter(Event.event_date >= now if period == 'upcoming' else Event.event_date < now)
    if unread:
        pending = db.query(Comment.id).outerjoin(CommentRead, and_(
            CommentRead.comment_id == Comment.id, CommentRead.user_id == user_id)).filter(
                Comment.event_id == Event.id, Comment.user_id != user_id, CommentRead.comment_id.is_(None)).exists()
        query = query.filter(pending)
    order = {'date_asc': (Event.event_date.asc(), Event.id.asc()),
             'date_desc': (Event.event_date.desc(), Event.id.desc()),
             'created_desc': (Event.created_at.desc(), Event.id.desc())}[sort]
    return query.order_by(*order)


def visible_authors(db, user_id):
    ids = visible_events(db, user_id).with_entities(Event.user_id)
    return db.query(User.id, User.username).filter(User.id.in_(ids)).order_by(User.username).all()
