import re
from datetime import datetime
import pytest
from app.core.event_time import EVENT_TIMEZONE
from app.db.models import Comment, Event
from app.services.collaboration import create_group, join_group
import app.services.event_search as search


@pytest.fixture
def searchable_events(db_session, users):
    group = create_group(db_session, users[0].id, 'Работа')
    join_group(db_session, users[1].id, group.invite_code)
    rows = [
        Event(title='Обучение КОМАНДЫ', description='План обучения', event_date='2026-12-02T12:00', user_id=users[1].id, group_id=group.id, category='training'),
        Event(title='Личное 100%', description='Описание_точно', event_date='2026-11-20T14:00', user_id=users[0].id, category='work'),
        Event(title='Секретное обучение', description='Команды', event_date='2026-12-02T12:00', user_id=users[2].id),
    ]
    db_session.add_all(rows)
    db_session.flush()
    db_session.add(Comment(event_id=rows[0].id, user_id=users[1].id, body='Новый ответ'))
    db_session.commit()
    return rows, group


def titles(response):
    assert response.status_code == 200, response.text
    return re.findall(r'<h5 class="card-title">(.*?)</h5>', response.text)


def test_unicode_search_literal_wildcards_and_private_results(authenticated_client, searchable_events):
    client = authenticated_client
    for value in ('обучение', 'КОМАНДЫ', 'пЛаН', 'BOB'):
        result = titles(client.get('/events', params={'q': value}))
        assert len(result) == 1 and 'Обучение КОМАНДЫ' in result[0]
    assert len(titles(client.get('/events', params={'q': '%'}))) == 1
    assert 'Личное 100%' in titles(client.get('/events', params={'q': '_'}))[0]
    assert titles(client.get('/events', params={'q': 'Секретное'})) == []


def test_combined_filters_and_native_empty_fields(authenticated_client, users, searchable_events):
    rows, group = searchable_events
    client = authenticated_client
    params = dict(group=str(group.id), category='training', author_id=str(users[1].id),
                  date_from='2026-12-02', date_to='2026-12-02', sort='date_asc')
    assert len(titles(client.get('/events', params=params))) == 1
    assert client.get('/events', params={**params, 'date_to': '2026-12-01'}).status_code == 422
    assert titles(client.get('/events', params={**params, 'category': 'work'})) == []
    assert len(titles(client.get('/events', params={'group': 'personal'}))) == 1
    assert len(titles(client.get('/events', params={'q':'', 'author_id':'', 'group':'', 'category':'', 'date_from':'', 'date_to':'', 'period':'', 'sort':'date_asc'}))) == 2
    response = client.get('/events', params=params)
    assert 'return_to=/events%3F' in response.text


def test_unread_filter_changes_only_after_discussion_is_opened(authenticated_client, searchable_events):
    rows, _ = searchable_events
    client = authenticated_client
    assert len(titles(client.get('/events?unread=true'))) == 1
    client.get(f'/event/{rows[0].id}')
    assert len(titles(client.get('/events?unread=true'))) == 1
    client.get(f'/event/{rows[0].id}/comments')
    assert titles(client.get('/events?unread=true')) == []


def test_upcoming_and_past_filters(authenticated_client, searchable_events, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 28, 12, tzinfo=EVENT_TIMEZONE)
    monkeypatch.setattr(search, 'datetime', Clock)
    assert 'Обучение' in titles(authenticated_client.get('/events?period=upcoming'))[0]
    assert 'Личное' in titles(authenticated_client.get('/events?period=past'))[0]


@pytest.mark.parametrize('params', [
    {'category':'bad'}, {'author_id':'bad'}, {'group':'wrong'}, {'sort':'bad'}, {'period':'bad'},
    {'date_from':'2026-02-30'}, {'date_from':'2026-12-03','date_to':'2026-12-02'}, {'q':'a'*201},
])
def test_invalid_filters_return_422(authenticated_client, params):
    assert authenticated_client.get('/events', params=params).status_code == 422
