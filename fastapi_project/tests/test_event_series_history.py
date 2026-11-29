import json
import re
from pathlib import Path
import pytest
from app.db.models import Comment, Event, EventRevision, EventSeries, File, EventReminderPreference
from app.services.collaboration import create_group, join_group
from app.services.event_workflow import occurrence_dates


def token(client):
    return re.search(r'name="csrf_token" value="([^"]+)"', client.get('/events/create').text)[1]


def create_series(client, **changes):
    data = dict(title='Серия', description='План', category='work', event_date='2027-01-31T15:00', repeat='monthly', repeat_count='3', csrf_token=token(client))
    data.update(changes)
    return client.post('/add_event', data=data, follow_redirects=False)


def test_monthly_anchor_and_leap_year():
    assert occurrence_dates('2027-01-31T15:00', 'monthly', 3) == ['2027-01-31T15:00','2027-02-28T15:00','2027-03-31T15:00']
    assert occurrence_dates('2028-01-31T15:00', 'monthly', 2)[1] == '2028-02-29T15:00'
    assert occurrence_dates('2026-12-28T15:00', 'weekly', 2)[1] == '2027-01-04T15:00'


def test_create_update_one_or_series_and_record_changes(authenticated_client, db_session):
    client = authenticated_client
    assert create_series(client).status_code == 303
    rows = db_session.query(Event).order_by(Event.event_date).all()
    assert len(rows) == 3 and len({row.series_id for row in rows}) == 1
    assert db_session.query(EventSeries).count() == 1
    assert db_session.query(EventRevision).count() == 3
    first = rows[0]
    data = dict(title='Только одно', description='Новый план', category='training', event_date=first.event_date, csrf_token=token(client), scope='single')
    assert client.post(f'/event/{first.id}/edit', data=data).status_code == 200
    db_session.refresh(rows[1])
    assert rows[1].title == 'Серия'
    data.update(title='Вся серия', event_date='2027-02-01T16:00', scope='series')
    assert client.post(f'/event/{first.id}/edit', data=data).status_code == 200
    for row in rows:
        db_session.refresh(row)
    assert [row.event_date for row in rows] == ['2027-02-01T16:00','2027-03-01T16:00','2027-04-01T16:00']
    assert {row.title for row in rows} == {'Вся серия'}
    assert db_session.query(EventRevision).count() == 7
    newest = db_session.query(EventRevision).filter_by(event_id=first.id).order_by(EventRevision.id.desc()).first()
    changes = json.loads(newest.changes)
    assert changes['title'] == {'before':'Только одно','after':'Вся серия'}
    assert newest.actor_name == 'alice'
    page = client.get(f'/event/{first.id}').text
    assert 'event-history-tab' in page and 'Только одно' in page and 'Вся серия' in page
    assert client.post(f'/event/{first.id}/edit', data=data).status_code == 200
    assert db_session.query(EventRevision).count() == 7  # No-op edits do not clutter history.


@pytest.mark.parametrize('repeat,count,when', [('bad','3','2027-01-01T12:00'),('daily','101','2027-01-01T12:00'),('weekly','1','2027-01-01T12:00'),('monthly','3','9999-12-31T12:00')])
def test_bad_series_never_create_partial_events(authenticated_client, db_session, repeat, count, when):
    assert create_series(authenticated_client, repeat=repeat, repeat_count=count, event_date=when).status_code == 422
    assert db_session.query(Event).count() == db_session.query(EventSeries).count() == db_session.query(EventRevision).count() == 0


def test_copy_visible_event_owns_independent_files_and_does_not_copy_comments(authenticated_client, db_session, users, tmp_path):
    group = create_group(db_session, users[0].id, 'Команда')
    join_group(db_session, users[1].id, group.invite_code)
    source = Event(title='Оригинал', description='Текст', event_date='2026-12-01T12:00', category='training', user_id=users[1].id, group_id=group.id)
    db_session.add(source)
    db_session.flush()
    db_session.add(File(event_id=source.id, original_name='notes.txt', stored_name='notes.txt', file_type='text/plain'))
    db_session.add(Comment(event_id=source.id, user_id=users[1].id, body='Не копировать'))
    db_session.commit()
    (tmp_path/'notes.txt').write_text('Original file')
    client = authenticated_client
    response = client.post(f'/event/{source.id}/duplicate', data={'event_date':'2027-01-01T12:00','include_files':'true','csrf_token':token(client)}, follow_redirects=False)
    assert response.status_code == 303
    copied = db_session.query(Event).filter(Event.id != source.id).one()
    assert copied.user_id == users[0].id and copied.group_id is None and copied.series_id is None
    assert copied.title == 'Оригинал (копия)' and copied.description == source.description
    assert copied.comments == [] and len(copied.files) == 1
    name = copied.files[0].stored_name
    assert name != 'notes.txt' and (tmp_path/name).read_text() == 'Original file'
    assert db_session.query(EventRevision).filter_by(event_id=copied.id).one().action == 'duplicated'
    client.post(f'/delete_event/{copied.id}', data={'csrf_token':token(client)})
    assert (tmp_path/'notes.txt').exists() and not (tmp_path/name).exists()
    assert db_session.get(Event, source.id) is not None


def test_series_uploads_are_independent_and_delete_scope_is_explicit(authenticated_client, db_session, tmp_path):
    client = authenticated_client
    data = dict(title='Серия', category='work', event_date='2026-12-01T12:00', repeat='daily', repeat_count='3', csrf_token=token(client))
    assert client.post('/add_event', data=data, files={'files':('notes.txt',b'notes','text/plain')}, follow_redirects=False).status_code == 303
    rows = db_session.query(Event).order_by(Event.id).all()
    names = [row.files[0].stored_name for row in rows]
    assert len(set(names)) == 3 and all((tmp_path/name).read_bytes()==b'notes' for name in names)
    client.post(f'/delete_event/{rows[0].id}', data={'csrf_token':token(client)})
    assert db_session.query(Event).count() == 2 and not (tmp_path/names[0]).exists()
    assert (tmp_path/names[1]).exists()
    client.post(f'/delete_event/{rows[1].id}', data={'csrf_token':token(client),'scope':'series'})
    assert db_session.query(Event).count() == db_session.query(EventSeries).count() == db_session.query(EventRevision).count() == 0
    assert not any((tmp_path/name).exists() for name in names)


def test_api_updates_are_audited_and_viewers_cannot_read_history(authenticated_client, db_session, users):
    client = authenticated_client
    group = create_group(db_session, users[0].id, 'Команда')
    join_group(db_session, users[1].id, group.invite_code)
    response = client.post('/api/v1/events/', data={'title':'До','description':'Старый текст','event_date':'2026-12-01T12:00','group_id':group.id})
    assert response.status_code == 201
    event_id = response.json()['id']
    assert client.put(f'/api/v1/events/{event_id}',data={'title':'После','description':'<script>alert(1)</script>'}).status_code == 200
    assert db_session.query(EventRevision).filter_by(event_id=event_id).count() == 2
    page = client.get(f'/event/{event_id}').text
    assert '&lt;script&gt;' in page and '<script>alert(1)</script>' not in page
    client.post('/login',data={'username':'bob','password':'test-password'})
    page = client.get(f'/event/{event_id}').text
    assert 'event-history-tab' not in page and 'Старый текст' not in page
    assert client.put(f'/api/v1/events/{event_id}',data={'title':'Чужое'}).status_code == 404
    assert client.post(f'/event/{event_id}/edit',data={'title':'Чужое','event_date':'2026-12-01T12:00','category':'work','scope':'series','csrf_token':token(client)}).status_code == 403
    client.post('/login',data={'username':'outsider','password':'test-password'})
    assert client.post(f'/event/{event_id}/duplicate',data={'event_date':'2027-01-01T12:00','csrf_token':token(client)}).status_code == 404


def test_failed_series_upload_rolls_back_rows_and_disk(authenticated_client, db_session, tmp_path):
    response = authenticated_client.post('/add_event', data={'title':'Ошибка','event_date':'2026-12-01T12:00','category':'work','repeat':'weekly','repeat_count':'2','csrf_token':token(authenticated_client)}, files=[('files',('good.txt',b'good','text/plain')),('files',('bad.bin',b'bad','application/octet-stream'))])
    assert response.status_code == 415
    assert db_session.query(Event).count() == db_session.query(EventRevision).count() == db_session.query(EventSeries).count() == 0
    assert list(tmp_path.iterdir()) == []


def test_api_series_preserves_seconds_and_personal_preferences(authenticated_client, db_session, users):
    client = authenticated_client
    response = client.post('/api/v1/events/', data={'title':'API series','event_date':'2027-01-01T12:00:25','repeat':'weekly','repeat_count':2})
    assert response.status_code == 201 and response.json()['series_id']
    rows = db_session.query(Event).order_by(Event.id).all()
    assert len(rows) == 2
    db_session.add(EventReminderPreference(user_id=users[0].id, event_id=rows[0].id, mode='off'))
    db_session.add(Comment(user_id=users[0].id, event_id=rows[0].id, body='Only first'))
    db_session.commit()
    assert rows[1].comments == []
    assert db_session.query(EventReminderPreference).filter_by(event_id=rows[1].id).count() == 0
    response = client.put(f'/api/v1/events/{rows[0].id}', data={'event_date':'2027-01-02T13:00:40','scope':'series'})
    assert response.status_code == 200
    for row in rows:
        db_session.refresh(row)
    assert [row.event_date for row in rows] == ['2027-01-02T13:00:40','2027-01-09T13:00:40']
    assert db_session.query(EventReminderPreference).one().mode == 'off'
    assert client.delete(f'/api/v1/events/{rows[0].id}?scope=series').status_code == 204
    assert db_session.query(Event).count() == db_session.query(EventReminderPreference).count() == 0


def test_duplicate_requires_csrf_and_membership_of_destination(authenticated_client, db_session, users):
    source = Event(title='Private', event_date='2027-01-01T12:00', user_id=users[0].id)
    db_session.add(source)
    db_session.commit()
    group = create_group(db_session, users[1].id, 'Restricted')
    url = f'/event/{source.id}/duplicate'
    data = {'event_date':'2027-02-01T12:00'}
    assert authenticated_client.post(url, data={**data,'csrf_token':'invalid'}).status_code == 403
    assert authenticated_client.post(url, data={**data,'csrf_token':token(authenticated_client),'group_id':group.id}).status_code == 403
    assert db_session.query(Event).count() == 1
