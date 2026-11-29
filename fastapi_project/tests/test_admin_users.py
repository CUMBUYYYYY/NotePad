import re

import pytest
from werkzeug.security import check_password_hash, generate_password_hash

from app.db.models import GroupMember, User


@pytest.fixture
def admin_client(client, db_session):
    db_session.add(User(username='admin', password_hash=generate_password_hash('admin-password')))
    db_session.commit()
    response = client.post('/login', data={'username': 'admin', 'password': 'admin-password'}, follow_redirects=False)
    assert response.status_code == 303
    return client


def form_data(client, **changes):
    page = client.get('/admin/users')
    assert page.status_code == 200
    token = re.search(r'name="csrf_token" value="([^"]+)"', page.text)[1]
    data = {'username': 'new-user', 'password': 'new-password', 'confirm_password': 'new-password', 'csrf_token': token}
    data.update(changes)
    return data


def test_admin_can_create_user_and_new_user_can_log_in(admin_client, db_session):
    client = admin_client
    assert client.get('/admin', follow_redirects=False).headers['location'] == '/admin/users'
    data = form_data(client, username='  colleague  ')
    response = client.post('/admin/users', data=data)
    assert response.status_code == 200
    assert 'Пользователь «colleague» создан' in response.text
    assert 'new-password' not in response.text.replace('autocomplete="new-password"', '')
    user = db_session.query(User).filter_by(username='colleague').one()
    assert user.password_hash != data['password']
    assert check_password_hash(user.password_hash, data['password'])
    assert db_session.query(GroupMember).filter_by(user_id=user.id).count() == 0
    assert user.password_hash not in response.text
    response = client.post('/login', data={'username': 'colleague', 'password': data['password']}, follow_redirects=False)
    assert response.status_code == 303
    assert client.get('/events').status_code == 200
    assert client.get('/admin/users').status_code == 403
    assert client.get('/api/v1/events/').json() == []


@pytest.mark.parametrize('path', ['/admin', '/admin/users'])
def test_anonymous_cannot_open_console(client, path):
    response = client.get(path, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers['location'] == '/login'


def test_anonymous_cannot_create_user(client, db_session):
    response = client.post('/admin/users', data={'username': 'intruder', 'password': 'secret', 'confirm_password': 'secret', 'csrf_token': 'invalid'}, follow_redirects=False)
    assert response.status_code == 303
    assert db_session.query(User).count() == 0


def test_ordinary_user_cannot_open_or_submit_console(authenticated_client, db_session):
    client = authenticated_client
    count = db_session.query(User).count()
    assert client.get('/admin').status_code == 403
    assert client.get('/admin/users').status_code == 403
    response = client.post('/admin/users', data={'username': 'intruder', 'password': 'secret', 'confirm_password': 'secret', 'csrf_token': 'invalid'})
    assert response.status_code == 403
    assert db_session.query(User).count() == count
    assert 'Администрирование' not in client.get('/calendar/2026/11').text


def test_admin_creation_requires_csrf(admin_client, db_session):
    data = form_data(admin_client, csrf_token='invalid')
    assert admin_client.post('/admin/users', data=data).status_code == 403
    assert db_session.query(User).count() == 1


@pytest.mark.parametrize(('changes', 'message'), [
    ({'username': 'admin'}, 'уже существует'),
    ({'username': '   '}, 'Логин:'),
    ({'username': 'a' * 65}, 'Логин:'),
    ({'username': '<script>alert(1)</script>'}, 'Логин:'),
    ({'password': 'short', 'confirm_password': 'short'}, 'от 6 до 128'),
    ({'password': 'x' * 129, 'confirm_password': 'x' * 129}, 'от 6 до 128'),
    ({'confirm_password': 'different'}, 'не совпадают'),
])
def test_invalid_creation_returns_form_without_creating_user(admin_client, db_session, changes, message):
    data = form_data(admin_client, **changes)
    response = admin_client.post('/admin/users', data=data)
    assert response.status_code == 400
    assert message in response.text
    assert db_session.query(User).count() == 1
    assert '<script>alert(1)</script>' not in response.text
    assert 'value="new-password"' not in response.text


def test_admin_permission_uses_current_database_identity(admin_client, db_session):
    data = form_data(admin_client)
    admin = db_session.query(User).filter_by(username='admin').one()
    admin.username = 'former-admin'
    db_session.commit()
    assert admin_client.get('/admin/users').status_code == 403
    assert admin_client.post('/admin/users', data=data).status_code == 403
    assert db_session.query(User).count() == 1


def test_admin_navigation(admin_client):
    for path in ['/calendar/2026/11', '/?from_year=2026&from_month=11&to_year=2026&to_month=11', '/profile']:
        response = admin_client.get(path)
        assert response.status_code == 200
        assert 'href="/admin/users"' in response.text
