import re

import pytest

from app.db.models import Comment, Event
from app.services.collaboration import create_group, join_group


def login(client, username):
    response = client.post('/login', data={'username': username, 'password': 'test-password'}, follow_redirects=False)
    assert response.status_code == 303


@pytest.fixture
def discussion(db_session, users):
    group = create_group(db_session, users[0].id, 'Discussion')
    join_group(db_session, users[1].id, group.invite_code)
    event = Event(title='Discussion', event_date='2026-11-27', user_id=users[0].id, group_id=group.id)
    db_session.add(event)
    db_session.flush()
    comment = Comment(event_id=event.id, user_id=users[1].id, body='Comment to delete')
    other = Comment(event_id=event.id, user_id=users[0].id, body='Keep this comment')
    db_session.add_all([comment, other])
    db_session.commit()
    return event.id, comment.id, other.id


def token(client):
    page = client.get('/groups')
    return re.search(r'name="csrf_token" value="([^"]+)"', page.text)[1]


def path(event_id, comment_id):
    return f'/event/{event_id}/comments/{comment_id}/delete'


def test_author_deletes_own_comment_only(authenticated_client, db_session, users, discussion):
    event_id, comment_id, other_id = discussion
    client = authenticated_client
    login(client, 'bob')
    page = client.get(f'/event/{event_id}/comments').text
    assert path(event_id, comment_id) in page
    assert path(event_id, other_id) not in page
    response = client.post(path(event_id, comment_id), data={'csrf_token': token(client)}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers['location'] == f'/event/{event_id}/comments#comments'
    assert db_session.get(Comment, comment_id) is None
    assert db_session.get(Comment, other_id) is not None
    assert 'Comment to delete' not in client.get(f'/event/{event_id}/comments').text
    assert client.post(path(event_id, comment_id), data={'csrf_token': token(client)}).status_code == 404


def test_event_owner_cannot_delete_another_authors_comment(authenticated_client, db_session, discussion):
    event_id, comment_id, _ = discussion
    client = authenticated_client
    assert path(event_id, comment_id) not in client.get(f'/event/{event_id}/comments').text
    assert client.post(path(event_id, comment_id), data={'csrf_token': token(client)}).status_code == 403
    assert db_session.get(Comment, comment_id) is not None


def test_admin_can_delete_visible_comment(authenticated_client, db_session, users, discussion):
    event_id, comment_id, _ = discussion
    users[0].username = 'admin'
    db_session.commit()
    client = authenticated_client
    login(client, 'admin')
    assert path(event_id, comment_id) in client.get(f'/event/{event_id}/comments').text
    assert client.post(path(event_id, comment_id), data={'csrf_token': token(client)}).status_code == 200
    assert db_session.get(Comment, comment_id) is None


def test_outsider_and_wrong_event_are_rejected(authenticated_client, db_session, users, discussion):
    event_id, comment_id, _ = discussion
    client = authenticated_client
    login(client, 'outsider')
    assert client.post(path(event_id, comment_id), data={'csrf_token': token(client)}).status_code == 404
    login(client, 'bob')
    other_event = Event(title='Other', event_date='2026-11-27', user_id=users[1].id)
    db_session.add(other_event)
    db_session.commit()
    assert client.post(path(other_event.id, comment_id), data={'csrf_token': token(client)}).status_code == 404
    assert db_session.get(Comment, comment_id) is not None


def test_deletion_requires_csrf_and_post(authenticated_client, db_session, discussion):
    event_id, comment_id, _ = discussion
    client = authenticated_client
    login(client, 'bob')
    url = path(event_id, comment_id)
    assert client.get(url).status_code == 405
    assert client.post(url, data={'csrf_token': 'bad'}).status_code == 403
    assert client.post(url).status_code == 422
    assert db_session.get(Comment, comment_id) is not None


def test_unauthenticated_user_cannot_delete(client, db_session, discussion):
    event_id, comment_id, _ = discussion
    response = client.post(path(event_id, comment_id), data={'csrf_token': 'bad'}, follow_redirects=False)
    assert response.status_code == 303
    assert '/login' in response.headers['location']
    assert db_session.get(Comment, comment_id) is not None
