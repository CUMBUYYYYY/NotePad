import re
import pytest
from app.db.models import Event


def token(client):
    return re.search(r'name="csrf_token" value="([^"]+)"', client.get('/events/create').text)[1]


@pytest.mark.parametrize('value', ['2026-11-30', '2026-11-30T', '2026-11-30T25:00', '2026-02-30T12:00', 'wrong'])
def test_creation_rejects_missing_or_invalid_time(authenticated_client, db_session, value):
    data = {'title': 'Invalid', 'category': 'work', 'event_date': value, 'csrf_token': token(authenticated_client)}
    for route in ('/add_event', '/api/v1/events/'):
        assert authenticated_client.post(route, data=data, follow_redirects=False).status_code == 422
    assert db_session.query(Event).count() == 0


def test_day_creation_requires_time_and_preserves_selected_day(authenticated_client, db_session):
    client = authenticated_client
    page = client.get('/day/2026-11-30').text
    assert re.search(r'<input[^>]*name="event_time"[^>]*required', page)
    data = {'title': 'Day event', 'category': 'work', 'event_date': '2026-11-30', 'csrf_token': token(client)}
    assert client.post('/add_event', data=data, follow_redirects=False).status_code == 422
    assert client.post('/add_event', data={**data, 'event_time': '16:45'}, follow_redirects=False).status_code == 303
    assert db_session.query(Event).one().event_date == '2026-11-30T16:45'


@pytest.mark.parametrize('route', ['/add_event', '/api/v1/events/'])
def test_creation_accepts_explicit_midnight(route, authenticated_client, db_session):
    data = {'title': 'Midnight', 'category': 'work', 'event_date': '2026-11-30T00:00', 'csrf_token': token(authenticated_client)}
    assert authenticated_client.post(route, data=data, follow_redirects=False).status_code in (201, 303)
    assert db_session.query(Event).one().event_date == '2026-11-30T00:00'


def test_updates_require_time_but_legacy_events_still_display(authenticated_client, db_session, users):
    event = Event(title='Legacy', user_id=users[0].id, event_date='2026-11-30')
    db_session.add(event)
    db_session.commit()
    client = authenticated_client
    assert client.get(f'/event/{event.id}').status_code == 200
    assert client.get(f'/api/v1/events/{event.id}').status_code == 200
    data = {'title': 'Changed', 'category': 'work', 'event_date': '2026-11-30', 'csrf_token': token(client)}
    assert client.post(f'/event/{event.id}/edit', data=data).status_code == 422
    assert client.put(f'/api/v1/events/{event.id}', data=data).status_code == 422
    assert db_session.get(Event, event.id).event_date == '2026-11-30'
    assert client.put(f'/api/v1/events/{event.id}', data={'title': 'Renamed'}).status_code == 200
    assert client.post(f'/event/{event.id}/edit', data={**data, 'event_date': '2026-11-30T00:00'}).status_code == 200
    assert db_session.get(Event, event.id).event_date == '2026-11-30T00:00'
