import re
import pytest
from sqlalchemy import create_engine, text
from app.db.models import Comment, Event, File, Group, GroupMember
from app.services.collaboration import create_group, join_group

def csrf(client, path='/groups'):
    response = client.get(path)
    assert response.status_code == 200
    return re.search(r'name="csrf_token" value="([^"]+)"', response.text)[1]

def login(client, name):
    response = client.post('/login', data={'username': name, 'password': 'test-password'}, follow_redirects=False)
    assert response.status_code == 303

def shared_event(db, users):
    group = create_group(db, users[0].id, 'Обучение команды')
    join_group(db, users[1].id, group.invite_code)
    event = Event(title='Командное обучение', event_date='2026-11-30T14:30', category='training', user_id=users[0].id, group_id=group.id)
    db.add(event)
    db.commit()
    return event

def test_group_creation_join_and_members(authenticated_client, db_session, users):
    client = authenticated_client
    token = csrf(client)
    assert client.post('/groups/create', data={'name': 'Команда', 'csrf_token': token}).status_code == 200
    group = db_session.query(Group).one()
    assert group.owner_id == users[0].id
    login(client, 'bob')
    token = csrf(client)
    for _ in range(2):
        assert client.post('/groups/join', data={'invite_code': group.invite_code, 'csrf_token': token}).status_code == 200
    assert db_session.query(GroupMember).count() == 2
    page = client.get('/groups').text
    assert 'alice' in page and 'bob' in page
    assert client.post('/groups/join', data={'invite_code': 'invalid', 'csrf_token': token}).status_code == 404

def test_member_can_see_and_comment_but_cannot_edit(authenticated_client, db_session, users):
    event = shared_event(db_session, users)
    client = authenticated_client
    login(client, 'bob')
    token = csrf(client)
    for path in ['/events', '/calendar/2026/11', '/day/2026-11-30', '/?from_year=2026&from_month=11&to_year=2026&to_month=11']:
        response = client.get(path)
        assert response.status_code == 200, response.text
        assert event.title in response.text
    detail = client.get(f'/event/{event.id}')
    assert detail.status_code == 200
    assert 'alice' in detail.text and 'Обучение' in detail.text and 'UTC' not in detail.text
    assert 'Редактировать' not in detail.text
    response = client.get(f'/api/v1/events/{event.id}')
    assert response.json()['author_name'] == 'alice'
    assert response.json()['category'] == 'training'
    assert response.json()['created_at']
    assert client.post(f'/event/{event.id}/comments', data={'body': '  Участвую!  ', 'csrf_token': token}).status_code == 200
    assert db_session.query(Comment).one().body == 'Участвую!'
    assert 'bob' in client.get(f'/event/{event.id}/comments').text
    assert client.get(f'/event/{event.id}/edit').status_code == 403
    assert client.post(f'/delete_event/{event.id}', data={'csrf_token': token}).status_code == 403
    assert client.put(f'/api/v1/events/{event.id}', data={'title': 'No'}).status_code == 404
    assert client.delete(f'/api/v1/events/{event.id}').status_code == 404

def test_outsider_cannot_access_event_comments_or_files(authenticated_client, db_session, users, tmp_path):
    event = shared_event(db_session, users)
    db_session.add(File(event_id=event.id, original_name='secret.txt', stored_name='secret.txt', file_type='text/plain'))
    db_session.commit()
    (tmp_path / 'secret.txt').write_text('secret')
    client = authenticated_client
    login(client, 'outsider')
    token = csrf(client)
    for path in [f'/event/{event.id}', f'/event/{event.id}/comments', f'/api/v1/events/{event.id}', f'/api/v1/events/{event.id}/comments', '/uploads/secret.txt']:
        assert client.get(path).status_code == 404
    for path in ['/events', '/calendar/2026/11', '/day/2026-11-30', '/?from_year=2026&from_month=11&to_year=2026&to_month=11']:
        assert event.title not in client.get(path).text
    assert client.get('/api/v1/events/').json() == []
    assert client.post(f'/event/{event.id}/comments', data={'body': 'No', 'csrf_token': token}).status_code == 404
    assert client.post(f'/api/v1/events/{event.id}/comments', data={'body': 'No'}).status_code == 404
    assert client.post('/api/v1/events/', data={'title': 'No', 'event_date': '2026-11-30T15:00', 'group_id': event.group_id}).status_code == 403

def test_categories_personal_events_and_owner_edit(authenticated_client, db_session, users):
    client = authenticated_client
    token = csrf(client, '/events/create')
    for category in ['mailing', 'notification', 'training', 'work', 'meeting', 'other']:
        response = client.post('/add_event', data={'title': category, 'event_date': '2026-11-30T15:00', 'category': category, 'group_id': '', 'csrf_token': token}, follow_redirects=False)
        assert response.status_code == 303, response.text
    event = db_session.query(Event).first()
    assert event.group_id is None
    response = client.post(f'/event/{event.id}/edit', data={'title': 'Обновлено', 'description': '', 'event_date': '2026-11-30T15:00', 'category': 'work', 'csrf_token': token})
    assert response.status_code == 200
    assert db_session.get(Event, event.id).category == 'work'
    assert client.post('/add_event', data={'title': 'Bad', 'event_date': '2026-11-30', 'category': 'invalid', 'csrf_token': token}).status_code == 422
    assert client.post('/api/v1/events/', data={'title': 'Bad', 'event_date': '2026-11-30', 'category': 'invalid'}).status_code == 422
    login(client, 'bob')
    assert client.get('/api/v1/events/').json() == []

@pytest.mark.parametrize('body', ['   ', 'x' * 5001])
def test_invalid_comments(authenticated_client, db_session, users, body):
    event = shared_event(db_session, users)
    assert authenticated_client.post(f'/api/v1/events/{event.id}/comments', data={'body': body}).status_code == 422
    assert db_session.query(Comment).count() == 0

def test_comment_escaping_csrf_and_cascade(authenticated_client, db_session, users):
    event = shared_event(db_session, users)
    client = authenticated_client
    assert client.post(f'/event/{event.id}/comments', data={'body': 'No', 'csrf_token': 'invalid'}).status_code == 403
    response = client.post(f'/api/v1/events/{event.id}/comments', data={'body': '<script>alert(1)</script>'})
    assert response.status_code == 201
    assert response.json()['author_name'] == 'alice'
    assert '&lt;script&gt;' in client.get(f'/event/{event.id}/comments').text
    token = csrf(client)
    assert client.post(f'/delete_event/{event.id}', data={'csrf_token': token}, follow_redirects=False).status_code == 303
    assert db_session.query(Comment).count() == 0

def test_member_files_and_write_permissions(authenticated_client, db_session, users, tmp_path):
    event = shared_event(db_session, users)
    file = File(event_id=event.id, original_name='notes.txt', stored_name='notes.txt', file_type='text/plain')
    db_session.add(file)
    db_session.commit()
    (tmp_path / 'notes.txt').write_text('Meeting notes')
    client = authenticated_client
    login(client, 'bob')
    token = csrf(client)
    assert client.get('/uploads/notes.txt').text == 'Meeting notes'
    assert client.post(f'/event/{event.id}/files/{file.id}/delete', data={'csrf_token': token}).status_code == 403
    assert client.post(f'/event/{event.id}/edit', data={'title': 'Changed', 'event_date': '2026-11-30', 'category': 'work', 'csrf_token': token}).status_code == 403
    assert db_session.get(Event, event.id).title == 'Командное обучение'
    login(client, 'alice')
    assert client.put(f'/api/v1/events/{event.id}', data={'category': 'meeting'}).json()['category'] == 'meeting'
    token = csrf(client)
    assert client.post(f'/event/{event.id}/files/{file.id}/delete', data={'csrf_token': token}).status_code == 200
    assert not (tmp_path / 'notes.txt').exists()

def test_new_group_event_visible_to_joining_member(authenticated_client, db_session, users):
    client = authenticated_client
    group = create_group(db_session, users[0].id, 'Рабочая группа')
    response = client.post('/api/v1/events/', data={'title': 'Рабочая встреча', 'event_date': '2026-11-30T15:00', 'category': 'work', 'group_id': group.id})
    assert response.status_code == 201
    event_id = response.json()['id']
    assert response.json()['group_name'] == 'Рабочая группа'
    login(client, 'bob')
    assert client.get(f'/api/v1/events/{event_id}').status_code == 404
    token = csrf(client)
    assert client.post('/groups/join', data={'invite_code': group.invite_code, 'csrf_token': token}).status_code == 200
    assert client.get(f'/api/v1/events/{event_id}').status_code == 200

def test_comments_require_authentication(client):
    assert client.get('/api/v1/events/1/comments').status_code == 401
    assert client.post('/api/v1/events/1/comments', data={'body': 'No'}).status_code == 401

def test_legacy_migration_preserves_shared_calendar(tmp_path, monkeypatch):
    from app.db import session as module
    engine = create_engine(f'sqlite:///{tmp_path / "legacy.db"}')
    with engine.begin() as connection:
        connection.execute(text('CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT, password_hash TEXT)'))
        connection.execute(text("INSERT INTO users VALUES (1, 'old-user', 'hash')"))
        connection.execute(text("INSERT INTO users VALUES (2, 'second-user', 'hash')"))
        connection.execute(text('CREATE TABLE events (id INTEGER PRIMARY KEY, title TEXT, description TEXT, event_date TEXT, created_at DATETIME)'))
        connection.execute(text("INSERT INTO events VALUES (1, 'Old event', '', '2026-11-30', CURRENT_TIMESTAMP)"))
    monkeypatch.setattr(module, 'engine', engine)
    monkeypatch.setattr(module.settings, 'APP_DATABASE_PATH', str(tmp_path / 'legacy.db'))
    monkeypatch.setattr(module.settings, 'APP_UPLOAD_FOLDER', str(tmp_path / 'uploads'))
    module.init_db()
    module.init_db()
    with engine.connect() as connection:
        row = connection.execute(text('SELECT category, group_id, user_id FROM events')).one()
        assert row.category == 'other' and row.group_id is not None and row.user_id == 1
        assert connection.execute(text('SELECT count(*) FROM groups')).scalar() == 1
        assert connection.execute(text('SELECT count(*) FROM group_members')).scalar() == 2
        assert connection.execute(text('SELECT count(*) FROM users WHERE reminder_minutes=60')).scalar() == 2
        assert connection.execute(text('SELECT count(*) FROM reminder_deliveries')).scalar() == 0
        assert connection.execute(text('SELECT series_id FROM events')).scalar() is None
        assert connection.execute(text('SELECT count(*) FROM event_series')).scalar() == 0
        assert connection.execute(text('SELECT count(*) FROM event_revisions')).scalar() == 0
        indexes = {row[1] for row in connection.execute(text("PRAGMA index_list('events')"))}
        assert {'ix_events_date', 'ix_events_user_date', 'ix_events_group_date', 'ix_events_series_id'} <= indexes
        assert connection.execute(text("SELECT count(*) FROM users WHERE telegram_token_encrypted='' AND telegram_chat_id='' ")).scalar() == 2
    engine.dispose()
