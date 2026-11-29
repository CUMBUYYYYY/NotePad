import re
from datetime import datetime

from app.db.models import Comment, Event, File
from app.services.collaboration import create_group, join_group, leave_group


def edit_data(client, event_id, **changes):
    page = client.get(f'/event/{event_id}/edit')
    assert page.status_code == 200
    token = re.search(r'name="csrf_token" value="([^"]+)"', page.text)[1]
    data = {'title': 'Обновлённое событие', 'description': 'Новые подробности', 'event_date': '2026-11-28T16:45', 'category': 'training', 'csrf_token': token}
    data.update(changes)
    return data


def test_management_links_in_month_list_and_day(authenticated_client, db_session, users):
    group = create_group(db_session, users[0].id, 'Команда')
    join_group(db_session, users[1].id, group.invite_code)
    events = [Event(title='План', event_date='2026-11-28T14:30', user_id=user.id, group_id=group.id) for user in users[:2]]
    db_session.add_all(events)
    db_session.commit()
    for path in ['/calendar/2026/11', '/events', '/day/2026-11-28']:
        response = authenticated_client.get(path)
        assert response.status_code == 200
        assert f'/event/{events[0].id}?return_to=' in response.text
        assert f'/event/{events[1].id}?return_to=' in response.text
        assert '/edit?return_to=' not in response.text
        assert 'Управление' in response.text and 'Открыть событие' in response.text


def test_author_edits_all_fields_and_group_without_losing_comments_or_files(authenticated_client, db_session, users):
    group = create_group(db_session, users[0].id, 'Команда')
    join_group(db_session, users[1].id, group.invite_code)
    new_group = create_group(db_session, users[0].id, 'Новая команда')
    event = Event(title='До изменений', event_date='2026-11-28T14:30', user_id=users[0].id, group_id=group.id, created_at=datetime(2026, 11, 27, 10))
    db_session.add(event)
    db_session.flush()
    db_session.add(Comment(event_id=event.id, user_id=users[1].id, body='Комментарий'))
    db_session.add(File(event_id=event.id, original_name='old.txt', stored_name='old.txt', file_type='text/plain'))
    db_session.commit()
    client = authenticated_client
    page = client.get(f'/event/{event.id}/edit?return_to=/calendar/2026/11')
    assert 'Новая команда' in page.text and 'Сбросить изменения' in page.text
    assert f'value="{group.id}" selected' in page.text
    response = client.post(f'/event/{event.id}/edit', data=edit_data(client, event.id, group_id=str(new_group.id), return_to='/calendar/2026/11'), files={'files': ('new.txt', b'notes', 'text/plain')}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers['location'].startswith(f'/event/{event.id}?return_to=')
    db_session.refresh(event)
    assert (event.title, event.description, event.event_date, event.category, event.group_id) == ('Обновлённое событие', 'Новые подробности', '2026-11-28T16:45', 'training', new_group.id)
    assert event.user_id == users[0].id and event.created_at == datetime(2026, 11, 27, 10)
    assert len(event.files) == 2 and len(event.comments) == 1
    client.post('/login', data={'username': 'bob', 'password': 'test-password'})
    assert client.get(f'/event/{event.id}').status_code == 404


def test_group_change_to_personal_and_foreign_group_rejected(authenticated_client, db_session, users):
    group = create_group(db_session, users[0].id, 'Команда')
    secret = create_group(db_session, users[1].id, 'Чужая группа')
    event = Event(title='Исходное событие', event_date='2026-11-28', user_id=users[0].id, group_id=group.id)
    db_session.add(event)
    db_session.commit()
    client = authenticated_client
    assert client.post(f'/event/{event.id}/edit', data=edit_data(client, event.id, group_id=str(secret.id))).status_code == 403
    db_session.refresh(event)
    assert event.title == 'Исходное событие' and event.group_id == group.id
    assert client.post(f'/event/{event.id}/edit', data=edit_data(client, event.id, group_id='personal')).status_code == 200
    db_session.refresh(event)
    assert event.group_id is None


def test_form_preserves_former_group_until_author_changes_it(authenticated_client, db_session, users):
    group = create_group(db_session, users[0].id, 'Бывшая группа')
    join_group(db_session, users[1].id, group.invite_code)
    event = Event(title='Событие', event_date='2026-11-28', user_id=users[0].id, group_id=group.id)
    db_session.add(event)
    db_session.commit()
    leave_group(db_session, users[0].id, group.id)
    client = authenticated_client
    assert 'value="unchanged" selected' in client.get(f'/event/{event.id}/edit').text
    assert client.post(f'/event/{event.id}/edit', data=edit_data(client, event.id)).status_code == 200
    db_session.refresh(event)
    assert event.group_id == group.id


def test_edit_return_url_is_local_and_csrf_is_required(authenticated_client, db_session, users):
    event = Event(title='Событие', event_date='2026-11-28', user_id=users[0].id)
    db_session.add(event)
    db_session.commit()
    client = authenticated_client
    page = client.get(f'/event/{event.id}/edit?return_to=https://example.com')
    assert 'https://example.com' not in page.text
    assert client.post(f'/event/{event.id}/edit', data=edit_data(client, event.id, csrf_token='invalid')).status_code == 403


def test_unified_management_and_separate_comments(authenticated_client, db_session, users):
    event = Event(title='Общий экран', event_date='2026-11-28T14:30', user_id=users[0].id)
    db_session.add(event)
    db_session.flush()
    db_session.add(Comment(event_id=event.id, user_id=users[0].id, body='Текст обсуждения'))
    db_session.commit()
    client = authenticated_client
    response = client.get(f'/event/{event.id}/edit?return_to=/events', follow_redirects=False)
    assert response.status_code == 303
    assert response.headers['location'] == f'/event/{event.id}?return_to=%2Fevents#event-settings'
    page = client.get(response.headers['location']).text
    for action in (f'/event/{event.id}/edit', f'/event/{event.id}/reminders', f'/delete_event/{event.id}'):
        assert f'action="{action}"' in page
    assert 'name="files"' in page and 'name="event_date"' in page
    assert 'Комментарии (1)' in page
    assert 'name="body"' not in page and 'Текст обсуждения' not in page
    comments = client.get(f'/event/{event.id}/comments?return_to=/events').text
    assert 'Текст обсуждения' in comments and 'name="body"' in comments
    assert f'action="/event/{event.id}/edit"' not in comments
    assert f'/event/{event.id}?return_to=/events' in comments


def test_member_management_only_has_personal_reminders(authenticated_client, db_session, users):
    group = create_group(db_session, users[0].id, 'Команда')
    join_group(db_session, users[1].id, group.invite_code)
    event = Event(title='Общее событие', event_date='2026-11-28T14:30', user_id=users[0].id, group_id=group.id)
    db_session.add(event)
    db_session.commit()
    client = authenticated_client
    client.post('/login', data={'username': 'bob', 'password': 'test-password'})
    page = client.get(f'/event/{event.id}').text
    assert f'action="/event/{event.id}/reminders"' in page
    assert f'action="/event/{event.id}/edit"' not in page
    assert f'action="/delete_event/{event.id}"' not in page
    assert 'name="files"' not in page
    assert client.get(f'/event/{event.id}/comments').status_code == 200


def test_management_actions_keep_return_destination(authenticated_client, db_session, users):
    from urllib.parse import parse_qs, urlsplit
    event = Event(title='Навигация', event_date='2026-11-28T14:30', user_id=users[0].id)
    db_session.add(event)
    db_session.commit()
    client = authenticated_client
    token = re.search(r'name="csrf_token" value="([^"]+)"', client.get(f'/event/{event.id}').text)[1]
    source = '/calendar/2026/11?category=work&group=personal'
    response = client.post(f'/event/{event.id}/reminders', data={'csrf_token': token, 'primary': '15', 'return_to': source}, follow_redirects=False)
    assert parse_qs(urlsplit(response.headers['location']).query)['return_to'] == [source]
    assert urlsplit(response.headers['location']).fragment == 'my-reminder'
    response = client.post(f'/event/{event.id}/comments', data={'csrf_token': token, 'body': 'Комментарий', 'return_to': source}, follow_redirects=False)
    assert response.status_code == 303
    assert urlsplit(response.headers['location']).path == f'/event/{event.id}/comments'
    assert parse_qs(urlsplit(response.headers['location']).query)['return_to'] == [source]
    response = client.post(f'/delete_event/{event.id}', data={'csrf_token': token, 'return_to': source}, follow_redirects=False)
    assert response.headers['location'] == source
    assert db_session.get(Event, event.id) is None


def test_day_comment_buttons_show_current_counts_for_visible_events(authenticated_client, db_session, users):
    group = create_group(db_session, users[0].id, 'Команда')
    join_group(db_session, users[1].id, group.invite_code)
    events = [Event(title='С обсуждением', event_date='2026-11-28T14:30', user_id=users[1].id, group_id=group.id),
              Event(title='Без обсуждения', event_date='2026-11-28T16:00', user_id=users[0].id),
              Event(title='Чужое личное', event_date='2026-11-28T16:00', user_id=users[2].id)]
    db_session.add_all(events)
    db_session.flush()
    comments = [Comment(event_id=events[0].id, user_id=user.id, body='Сообщение') for user in users[:2]]
    db_session.add_all(comments)
    db_session.commit()
    client = authenticated_client
    def count(event):
        page = client.get('/day/2026-11-28').text
        link = re.search(rf'<a[^>]+href="/event/{event.id}/comments\?return_to=/day/2026-11-28"[^>]*>(.*?)</a>', page, re.S)
        return re.search(r'class="event-comment-count">(\d+)</span>', link[1])[1] if link else None
    assert count(events[0]) == '2'
    assert count(events[1]) == '0'
    assert count(events[2]) is None
    token = re.search(r'name="csrf_token" value="([^"]+)"', client.get('/day/2026-11-28').text)[1]
    assert client.post(f'/event/{events[0].id}/comments', data={'body': 'Ещё сообщение', 'csrf_token': token}).status_code == 200
    assert count(events[0]) == '3'
    db_session.delete(comments[0])
    db_session.commit()
    assert count(events[0]) == '2'


def test_comment_counts_on_all_event_lists_including_collapsed_summary(authenticated_client, db_session, users):
    group = create_group(db_session, users[0].id, 'Команда')
    join_group(db_session, users[1].id, group.invite_code)
    events = [Event(title=f'Событие {index}', event_date=f'2026-11-28T{14 + index}:00',
                    user_id=users[0].id, group_id=group.id) for index in range(3)]
    secret = Event(title='Недоступно', event_date='2026-11-28T18:00', user_id=users[2].id)
    db_session.add_all([*events, secret])
    db_session.flush()
    comments = [Comment(event_id=events[0].id, user_id=user.id, body='Обсуждение') for user in users[:2]]
    db_session.add_all([*comments, Comment(event_id=events[2].id, user_id=users[0].id, body='Третий'),
                       Comment(event_id=secret.id, user_id=users[2].id, body='Секрет')])
    db_session.commit()
    client = authenticated_client
    paths = ['/events', '/calendar/2026/11', '/day/2026-11-28', '/?from_year=2026&from_month=11&to_year=2026&to_month=11']
    def check_counts(expected):
        for path in paths:
            response = client.get(path)
            assert response.status_code == 200
            for event, count in zip(events, expected):
                link = re.search(rf'<a[^>]+href="/event/{event.id}/comments\?[^>]*>(.*?)</a>', response.text, re.S)
                assert link is not None, (path, event.id)
                assert re.search(r'class="event-comment-count">(\d+)</span>', link[1])[1] == str(count)
            assert f'/event/{secret.id}/comments?' not in response.text
    check_counts([2, 0, 1])
    db_session.delete(comments[0])
    db_session.commit()
    check_counts([1, 0, 1])
