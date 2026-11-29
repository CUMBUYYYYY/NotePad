"""Per-user comment receipts. Only opening a discussion marks it read."""
from sqlalchemy import and_, case, func
from sqlalchemy.dialects.sqlite import insert
from app.db.models import Comment, CommentRead


def event_comment_counts(db, events, user_id):
    event_ids = {event.id for event in events}
    if not event_ids:
        return {}
    rows = db.query(
        Comment.event_id, func.count(Comment.id),
        func.sum(case((and_(Comment.user_id != user_id, CommentRead.comment_id.is_(None)), 1), else_=0)),
    ).outerjoin(CommentRead, and_(CommentRead.comment_id == Comment.id, CommentRead.user_id == user_id)
    ).filter(Comment.event_id.in_(event_ids)).group_by(Comment.event_id).all()
    totals = {event_id: count for event_id, count, _ in rows}
    unread = {event_id: count for event_id, _, count in rows}
    for event in events:
        event.unread_comment_count = unread.get(event.id, 0)
    return totals


def unread_comment_ids(db, comments, user_id):
    foreign_ids = {comment.id for comment in comments if comment.user_id != user_id}
    if not foreign_ids:
        return set()
    read_ids = {comment_id for (comment_id,) in db.query(CommentRead.comment_id).filter(
        CommentRead.user_id == user_id, CommentRead.comment_id.in_(foreign_ids)).all()}
    return foreign_ids - read_ids


def mark_comments_read(db, comment_ids, user_id):
    if comment_ids:
        db.execute(insert(CommentRead).on_conflict_do_nothing(index_elements=['user_id', 'comment_id']),
                   [{'user_id': user_id, 'comment_id': comment_id} for comment_id in comment_ids])
        db.commit()
