from datetime import date

import pytest

import app.main as main_module
from app.db.models import Event
from app.services.collaboration import create_group, join_group


@pytest.fixture
def month_data(db_session, users):
    group = create_group(db_session, users[1].id, 'Рабочая команда')
    join_group(db_session, users[0].id, group.invite_code)
    secret = create_group(db_session, users[2].id, 'Закрытая группа')
    rows = [
        ('Личная задача', '2026-11-05T09:30', 'work', users[0].id, None),
        ('Обучение команды', '2026-11-20T14:00', 'training', users[1].id, group.id),
        ('Рабочая встреча', '2026-11-30T23:59', 'work', users[0].id, group.id),
        ('Следующий месяц', '2026-12-01T00:00', 'work', users[0].id, None),
        ('Секретное событие', '2026-11-10', 'work', users[2].id, secret.id),
    ]
    db_session.add_all([Event(title=title, event_date=event_date, category=category, user_id=user_id, group_id=group_id) for title, event_date, category, user_id, group_id in rows])
    db_session.commit()
    return group, secret


def test_month_agenda_counter_and_access(authenticated_client, month_data):
    response = authenticated_client.get('/calendar/2026/11')
    assert response.status_code == 200
    assert 'События месяца' in response.text and 'Событий: 3' in response.text
    events = response.context['month_events']
    assert [event.title for event in events] == ['Личная задача', 'Обучение команды', 'Рабочая встреча']
    assert 'Секретное событие' not in response.text
    assert 'Следующий месяц' not in response.text
    assert 'Закрытая группа' not in response.text
    assert '09:30' in response.text and '14:00' in response.text
    assert 'alice' in response.text and 'bob' in response.text
    assert 'UTC+4' not in response.text


@pytest.mark.parametrize(('query', 'expected'), [
    ('category=work', ['Личная задача', 'Рабочая встреча']),
    ('category=training', ['Обучение команды']),
    ('group=personal', ['Личная задача']),
    ('category=mailing', []),
])
def test_filters_apply_to_agenda_grid_and_count(authenticated_client, month_data, query, expected):
    response = authenticated_client.get(f'/calendar/2026/11?{query}')
    assert response.status_code == 200
    context = response.context
    assert [event.title for event in context['month_events']] == expected
    grid_events = [event.title for week in context['weeks'] for day in week for event in day['events']]
    assert grid_events == expected
    assert context['total_count'] == 3
    assert f'Событий: {len(expected)} из 3' in response.text
    if not expected:
        assert 'Ничего не найдено' in response.text


def test_group_category_and_navigation_keep_filters(authenticated_client, month_data, monkeypatch):
    group, _ = month_data
    monkeypatch.setattr(main_module, 'event_today', lambda: date(2026, 11, 27))
    response = authenticated_client.get(f'/calendar/2026/11?group={group.id}&category=work')
    assert [event.title for event in response.context['month_events']] == ['Рабочая встреча']
    assert f'/calendar/2026/12?category=work&amp;group={group.id}' in response.text
    assert f'/calendar/2026/10?category=work&amp;group={group.id}' in response.text
    assert f'/calendar/2026/11?category=work&amp;group={group.id}#day-2026-11-27' in response.text
    assert 'id="day-2026-11-27"' in response.text
    assert 'value="work" selected' in response.text
    assert f'value="{group.id}" selected' in response.text


def test_filters_cannot_select_other_groups(authenticated_client, month_data):
    _, secret = month_data
    assert authenticated_client.get(f'/calendar/2026/11?group={secret.id}').status_code == 403
    assert authenticated_client.get('/calendar/2026/11?category=invalid').status_code == 422
    assert authenticated_client.get('/calendar/2026/11?group=invalid').status_code == 422


def test_empty_month_and_year_boundary(authenticated_client):
    response = authenticated_client.get('/calendar/2026/1')
    assert response.status_code == 200
    assert 'Месяц свободен' in response.text
    assert '/calendar/2025/12' in response.text
    assert '/calendar/2026/2' in response.text
    assert response.context['total_count'] == 0
    assert authenticated_client.get('/calendar/2026/13').status_code == 422
    assert authenticated_client.get('/calendar/2026/0').status_code == 422
