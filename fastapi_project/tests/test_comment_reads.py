import re

import pytest

from app.db.models import Comment, CommentRead, Event
from app.services.collaboration import create_group, join_group, delete_comment
from app.services.comment_reads import mark_comments_read


@pytest.fixture
def discussion(db_session, users):
    group = create_group(db_session, users[0].id, 'Команда')
    join_group(db_session, users[1].id, group.invite_code)
    event = Event(title='Обсуждение', event_date='2026-11-28T15:00', user_id=users[0].id, group_id=group.id)
    db_session.add(event)
    db_session.flush()
    own = Comment(event_id=event.id, user_id=users[0].id, body='Моё сообщение')
    other = Comment(event_id=event.id, user_id=users[1].id, body='Сообщение коллеги')
    db_session.add_all([own, other])
    db_session.commit()
    return event, own, other


def link_is_unread(page, event_id):
    link = re.search(rf'<a[^>]+href="/event/{event_id}/comments[^>]*>', page)
    assert link is not None
    return 'has-unread' in link[0]


def test_only_opening_discussion_marks_foreign_comments_read(authenticated_client, db_session, users, discussion):
    event, own, other = discussion
    client = authenticated_client
    paths = ['/day/2026-11-28', '/events', '/calendar/2026/11',
             '/?from_year=2026&from_month=11&to_year=2026&to_month=11', f'/event/{event.id}']
    for path in paths:
        assert link_is_unread(client.get(path).text, event.id)
    assert client.get(f'/api/v1/events/{event.id}/comments').status_code == 200
    assert db_session.query(CommentRead).count() == 0
    page = client.get(f'/event/{event.id}/comments').text
    assert page.count('event-comment is-unread') == 1 and 'Новое' in page
    assert db_session.query(CommentRead).count() == 1
    receipt = db_session.query(CommentRead).one()
    assert (receipt.user_id, receipt.comment_id) == (users[0].id, other.id)
    assert 'event-comment is-unread' not in client.get(f'/event/{event.id}/comments').text
    for path in paths:
        assert not link_is_unread(client.get(path).text, event.id)
    # Receipt is in the database, not a per-browser cookie.
    client.post('/logout')
    client.post('/login', data={'username': 'alice', 'password': 'test-password'})
    assert not link_is_unread(client.get('/events').text, event.id)


def test_read_status_is_personal_and_new_comments_reactivate_badge(authenticated_client, db_session, users, discussion):
    event, own, other = discussion
    client = authenticated_client
    client.get(f'/event/{event.id}/comments')
    client.post('/login', data={'username': 'bob', 'password': 'test-password'})
    assert link_is_unread(client.get('/events').text, event.id)
    assert 'event-comment is-unread' in client.get(f'/event/{event.id}/comments').text
    assert {(row.user_id, row.comment_id) for row in db_session.query(CommentRead)} == {
        (users[0].id, other.id), (users[1].id, own.id)}
    db_session.add(Comment(event_id=event.id, user_id=users[0].id, body='Новый ответ'))
    db_session.commit()
    assert link_is_unread(client.get('/events').text, event.id)
    page = client.get(f'/event/{event.id}/comments').text
    assert page.count('event-comment is-unread') == 1
    assert not link_is_unread(client.get('/events').text, event.id)


def test_own_comments_are_not_unread(authenticated_client, db_session, users):
    event = Event(title='Личное', event_date='2026-11-28T15:00', user_id=users[0].id)
    db_session.add(event)
    db_session.flush()
    db_session.add(Comment(event_id=event.id, user_id=users[0].id, body='Моя заметка'))
    db_session.commit()
    assert not link_is_unread(authenticated_client.get('/events').text, event.id)
    assert 'event-comment is-unread' not in authenticated_client.get(f'/event/{event.id}/comments').text
    assert db_session.query(CommentRead).count() == 0


def test_unauthorized_open_does_not_mark_read(client, db_session, users, discussion):
    event, _, _ = discussion
    assert client.get(f'/event/{event.id}/comments', follow_redirects=False).status_code == 303
    client.post('/login', data={'username': 'outsider', 'password': 'test-password'})
    assert client.get(f'/event/{event.id}/comments').status_code == 404
    assert db_session.query(CommentRead).count() == 0


def test_receipts_are_idempotent_and_deleted_with_comment_or_event(authenticated_client, db_session, users, discussion):
    event, own, other = discussion
    client = authenticated_client
    client.get(f'/event/{event.id}/comments')
    mark_comments_read(db_session, {other.id}, users[0].id)
    assert db_session.query(CommentRead).count() == 1
    old_id = other.id
    delete_comment(db_session, users[1].id, event.id, other.id)
    assert db_session.query(CommentRead).count() == 0
    # SQLite may reuse the last deleted row ID; it must still count as new.
    replacement = Comment(event_id=event.id, user_id=users[1].id, body='Новое сообщение')
    db_session.add(replacement)
    db_session.commit()
    assert replacement.id == old_id
    assert link_is_unread(client.get('/events').text, event.id)
    client.get(f'/event/{event.id}/comments')
    db_session.delete(event)
    db_session.commit()
    assert db_session.query(CommentRead).count() == 0
