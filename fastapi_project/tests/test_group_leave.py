import re

from app.db.models import Comment, Event, File, Group, GroupMember
from app.services.collaboration import create_group, join_group


def token(client):
    page = client.get('/groups')
    assert page.status_code == 200
    return re.search(r'name="csrf_token" value="([^"]+)"', page.text)[1]


def login(client, name):
    assert client.post('/login', data={'username': name, 'password': 'test-password'}, follow_redirects=False).status_code == 303


def test_member_leaves_and_loses_other_events_access(authenticated_client, db_session, users):
    client = authenticated_client
    group = create_group(db_session, users[0].id, 'Команда')
    join_group(db_session, users[1].id, group.invite_code)
    group_id = group.id
    events = [Event(title='План', event_date='2026-11-30', user_id=user.id, group_id=group_id) for user in users[:2]]
    db_session.add_all(events)
    db_session.flush()
    db_session.add(Comment(event_id=events[0].id, user_id=users[1].id, body='Участвую'))
    db_session.add(File(event_id=events[0].id, original_name='notes.txt', stored_name='notes.txt'))
    db_session.commit()
    login(client, 'bob')
    page = client.get('/groups')
    assert f'/groups/{group_id}/leave' in page.text and 'Покинуть группу' in page.text
    response = client.post(f'/groups/{group_id}/leave', data={'csrf_token': token(client)})
    assert response.status_code == 200 and 'Вы покинули группу «Команда»' in response.text
    assert db_session.get(GroupMember, (group_id, users[1].id)) is None
    assert db_session.get(Group, group_id).owner_id == users[0].id
    assert client.get(f'/event/{events[0].id}').status_code == 404
    assert client.get(f'/api/v1/events/{events[0].id}').status_code == 404
    assert client.get(f'/api/v1/events/{events[0].id}/comments').status_code == 404
    assert client.get('/uploads/notes.txt').status_code == 404
    assert client.get(f'/event/{events[1].id}').status_code == 200
    assert 'Команда' not in client.get('/events/create').text
    assert db_session.query(Comment).count() == 1
    assert db_session.query(File).count() == 1
    login(client, 'alice')
    assert client.get(f'/event/{events[1].id}').status_code == 200


def test_owner_leaves_transfers_ownership_and_can_rejoin(authenticated_client, db_session, users):
    client = authenticated_client
    group = create_group(db_session, users[0].id, 'Команда')
    group_id, code = group.id, group.invite_code
    for user in users[1:]:
        join_group(db_session, user.id, code)
    assert client.post(f'/groups/{group_id}/leave', data={'csrf_token': token(client)}).status_code == 200
    assert db_session.get(Group, group_id).owner_id == users[1].id
    assert db_session.get(GroupMember, (group_id, users[0].id)) is None
    assert client.post('/groups/join', data={'invite_code': code, 'csrf_token': token(client)}).status_code == 200
    assert db_session.get(GroupMember, (group_id, users[0].id)) is not None
    assert db_session.get(Group, group_id).owner_id == users[1].id


def test_last_member_leaves_preserves_events_as_personal(authenticated_client, db_session, users):
    client = authenticated_client
    group = create_group(db_session, users[0].id, 'Одиночная группа')
    group_id, code = group.id, group.invite_code
    events = [Event(title='План', event_date='2026-11-30', user_id=user.id, group_id=group_id) for user in users[:2]]
    db_session.add_all(events)
    db_session.flush()
    db_session.add(Comment(event_id=events[0].id, user_id=users[0].id, body='Сохранить'))
    db_session.add(File(event_id=events[0].id, original_name='notes.txt', stored_name='notes.txt'))
    db_session.commit()
    assert 'последний участник' in client.get('/groups').text
    assert client.post(f'/groups/{group_id}/leave', data={'csrf_token': token(client)}).status_code == 200
    assert db_session.get(Group, group_id) is None
    assert db_session.query(GroupMember).filter_by(group_id=group_id).count() == 0
    assert db_session.query(Event).count() == 2
    assert all(event.group_id is None for event in db_session.query(Event).all())
    assert db_session.query(Comment).count() == 1 and db_session.query(File).count() == 1
    assert client.get(f'/event/{events[0].id}').status_code == 200
    assert client.get(f'/event/{events[1].id}').status_code == 404
    login(client, 'bob')
    assert client.get(f'/event/{events[1].id}').status_code == 200
    assert client.post('/groups/join', data={'invite_code': code, 'csrf_token': token(client)}).status_code == 404


def test_non_member_and_invalid_group_cannot_leave(authenticated_client, db_session, users):
    client = authenticated_client
    group = create_group(db_session, users[1].id, 'Чужая группа')
    for group_id in (group.id, 999999):
        assert client.post(f'/groups/{group_id}/leave', data={'csrf_token': token(client)}).status_code == 404
    assert db_session.get(GroupMember, (group.id, users[1].id)) is not None


def test_leave_requires_csrf_and_post(authenticated_client, db_session, users):
    group = create_group(db_session, users[0].id, 'Команда')
    client = authenticated_client
    assert client.get(f'/groups/{group.id}/leave').status_code == 405
    assert client.post(f'/groups/{group.id}/leave', data={'csrf_token': 'invalid'}).status_code == 403
    assert db_session.get(GroupMember, (group.id, users[0].id)) is not None


def test_anonymous_cannot_leave(client, db_session, users):
    group = create_group(db_session, users[0].id, 'Команда')
    response = client.post(f'/groups/{group.id}/leave', data={'csrf_token': 'invalid'}, follow_redirects=False)
    assert response.status_code == 303 and response.headers['location'] == '/login'
    assert db_session.get(GroupMember, (group.id, users[0].id)) is not None
