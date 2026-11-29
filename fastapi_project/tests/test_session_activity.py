import base64
import json
import re
import time

import pytest
from itsdangerous import TimestampSigner

from app.core.config import settings
from app.db.models import Event


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        now = time.time()
        def advance(self, minutes):
            self.now += minutes * 60
    clock = Clock()
    monkeypatch.setattr(time, 'time', lambda: clock.now)
    return clock


def login(client):
    response = client.post('/login', data={'username': 'alice', 'password': 'test-password'}, follow_redirects=False)
    assert response.status_code == 303


def session_data(client):
    signed = client.cookies.get('session')
    data = TimestampSigner(settings.APP_SECRET_KEY).unsign(signed, max_age=1800)
    return json.loads(base64.b64decode(data))


@pytest.fixture
def event(db_session, users):
    event = Event(title='Session test', event_date='2026-11-28T15:00', user_id=users[0].id)
    db_session.add(event)
    db_session.commit()
    return event


def test_navigation_renews_session_beyond_original_expiry(client, event, clock):
    login(client)
    assert session_data(client)['_last_activity'] == clock.now
    clock.advance(29)
    response = client.get(f'/event/{event.id}')
    assert response.status_code == 200
    assert 'Max-Age=1800' in response.headers['set-cookie']
    assert session_data(client)['_last_activity'] == clock.now
    clock.advance(29)
    assert client.get('/calendar/2026/11').status_code == 200
    assert session_data(client)['_last_activity'] == clock.now
    clock.advance(31)
    response = client.get(f'/event/{event.id}', follow_redirects=False)
    assert response.status_code == 303 and response.headers['location'] == '/login'


def test_successful_comment_renews_but_failure_does_not(client, event, clock):
    login(client)
    page = client.get(f'/event/{event.id}')
    token = re.search(r'name="csrf_token" value="([^"]+)"', page.text)[1]
    clock.advance(20)
    response = client.post(f'/event/{event.id}/comments',
                           data={'csrf_token': token, 'body': 'Active'}, follow_redirects=False)
    assert response.status_code == 303
    activity = clock.now
    assert session_data(client)['_last_activity'] == activity
    clock.advance(5)
    assert client.post(f'/event/{event.id}/comments',
                       data={'csrf_token': 'bad', 'body': 'No'}).status_code == 403
    assert session_data(client)['_last_activity'] == activity


@pytest.mark.parametrize('path,headers', [
    ('/health', {}),
    ('/static/theme.css', {}),
    ('/favicon.ico', {}),
    ('/api/v1/events/', {}),
    ('/events', {'sec-fetch-mode': 'cors', 'sec-fetch-dest': 'empty'}),
    ('/events', {'x-requested-with': 'XMLHttpRequest'}),
])
def test_background_and_resource_requests_do_not_extend_idle_timeout(client, event, clock, path, headers):
    login(client)
    client.get('/events')  # Initialize CSRF without counting it as background activity.
    initial = session_data(client)['_last_activity']
    clock.advance(29)
    assert client.get(path, headers=headers).status_code == 200
    assert session_data(client)['_last_activity'] == initial
    clock.advance(2)
    response = client.get('/events', follow_redirects=False)
    assert response.status_code == 303 and response.headers['location'] == '/login'


def test_error_page_does_not_renew_and_logout_stays_logged_out(client, event, clock):
    login(client)
    initial = session_data(client)['_last_activity']
    clock.advance(10)
    assert client.get('/event/999999').status_code == 404
    assert session_data(client)['_last_activity'] == initial
    assert client.get('/logout', follow_redirects=False).status_code == 303
    assert client.get('/events', follow_redirects=False).headers['location'] == '/login'


def test_background_session_changes_cannot_bypass_idle_timeout(client, event, clock):
    login(client)
    initial = session_data(client)['_last_activity']
    clock.advance(29)
    # Profile rendering mutates session messages/CSRF but must not count as user navigation.
    client.get('/profile', headers={'sec-fetch-mode': 'cors'})
    assert session_data(client)['_last_activity'] == initial
    clock.advance(2)
    assert client.get('/api/v1/events/').status_code == 401
