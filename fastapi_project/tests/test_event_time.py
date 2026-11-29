from datetime import datetime, timedelta, timezone

import pytest

from app.core.event_time import format_event_date, to_event_timezone
from app.db.models import Comment, Event


@pytest.mark.parametrize(('value', 'expected'), [
    (datetime(2026, 11, 27, 22, 30), '2026-11-28T02:30:00+04:00'),
    (datetime(2026, 11, 27, 22, 30, tzinfo=timezone.utc), '2026-11-28T02:30:00+04:00'),
    (datetime(2026, 11, 27, 23, 30, tzinfo=timezone(timedelta(hours=3))), '2026-11-28T00:30:00+04:00'),
])
def test_creation_time_converts_to_utc_plus_four(value, expected):
    assert to_event_timezone(value).isoformat() == expected


@pytest.mark.parametrize(('value', 'expected'), [
    ('2026-11-27T14:30', '27.11.2026, 14:30'),
    ('2026-11-27', '27.11.2026'),
    ('2026-11-27T22:30:00+00:00', '28.11.2026, 02:30'),
])
def test_form_event_time_is_already_local(value, expected):
    assert format_event_date(value) == expected


def test_event_and_comments_show_local_time_and_creator(authenticated_client, db_session, users):
    event = Event(title='Рабочая встреча', event_date='2026-11-28T14:30', user_id=users[0].id, created_at=datetime(2026, 11, 27, 22, 30))
    db_session.add(event)
    db_session.flush()
    db_session.add(Comment(event_id=event.id, user_id=users[0].id, body='Участвую', created_at=datetime(2026, 11, 27, 23, 15)))
    db_session.commit()
    client = authenticated_client
    page = client.get(f'/event/{event.id}')
    assert page.status_code == 200
    assert 'Создатель события' in page.text and 'event-author-name">alice' in page.text
    assert 'event-created' not in page.text and 'Создано:' not in page.text
    assert '28.11.2026, 03:15' in client.get(f'/event/{event.id}/comments').text
    assert '28.11.2026, 14:30' in page.text
    assert 'UTC+4' not in page.text and 'МСК' not in page.text
    assert '2026-11-28T02:30:00+04:00' not in page.text
    assert client.get(f'/api/v1/events/{event.id}').json()['created_at'] == '2026-11-28T02:30:00+04:00'
    assert client.get(f'/api/v1/events/{event.id}/comments').json()[0]['created_at'] == '2026-11-28T03:15:00+04:00'
    assert db_session.get(Event, event.id).created_at == datetime(2026, 11, 27, 22, 30)
    summary = client.get('/?from_year=2026&from_month=11&to_year=2026&to_month=11')
    assert 'Создатель: alice' in summary.text
    assert '28.11.2026, 14:30' in summary.text
    for path in ['/events', '/day/2026-11-28']:
        listing = client.get(path)
        assert listing.status_code == 200
        assert '28.11.2026, 14:30' in listing.text
        assert '2026-11-28T14:30' not in listing.text
        assert 'Создано:' not in listing.text and 'UTC+4' not in listing.text
