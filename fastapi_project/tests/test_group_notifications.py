import re
from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import notifications
from app.db.models import Base, Group, GroupMember, User
from app.services.collaboration import create_group, join_group
from app.services.reminders import save_reminder
from test_event_reminders import reminder_db, at


def csrf(client):
    return re.search(r'name="csrf_token" value="([^"]+)"', client.get('/groups').text)[1]


def test_group_switch_is_personal_and_requires_membership_and_csrf(authenticated_client, db_session, users):
    group = create_group(db_session, users[0].id, 'Команда')
    join_group(db_session, users[1].id, group.invite_code)
    other = create_group(db_session, users[0].id, 'Другая группа')
    client = authenticated_client
    route = f'/groups/{group.id}/notifications'
    page = client.get('/groups').text
    assert 'role="switch"' in page and 'aria-checked="true"' in page
    assert client.post(route, data={'csrf_token': 'bad', 'enabled': 'false'}).status_code == 403
    response = client.post(route, data={'csrf_token': csrf(client), 'enabled': 'false', 'user_id': users[1].id})
    assert response.status_code == 200 and 'Мои уведомления группы отключены.' in response.text
    assert db_session.get(GroupMember, (group.id, users[0].id)).notifications_enabled is False
    assert db_session.get(GroupMember, (group.id, users[1].id)).notifications_enabled is True
    assert db_session.get(GroupMember, (other.id, users[0].id)).notifications_enabled is True
    assert 'aria-checked="false"' in response.text
    assert client.post(route, data={'csrf_token': csrf(client), 'enabled': 'wrong'}).status_code == 422
    assert client.post(route, data={'csrf_token': csrf(client), 'enabled': 'true'}).status_code == 200
    assert db_session.get(GroupMember, (group.id, users[0].id)).notifications_enabled is True
    client.post('/login', data={'username': 'outsider', 'password': 'test-password'})
    assert client.post(route, data={'csrf_token': csrf(client), 'enabled': 'false'}).status_code == 403
    client.get('/logout')
    assert client.post(route, data={'enabled': 'false', 'csrf_token': 'bad'}, follow_redirects=False).status_code == 303


def test_group_mute_overrides_both_event_reminders_but_not_personal_or_other_users(reminder_db, monkeypatch):
    path, engine = reminder_db
    sent = []
    monkeypatch.setattr(notifications, 'send_telegram_message', lambda token, chat, message: sent.append((chat, message)))
    with Session(engine) as db:
        membership = db.query(GroupMember).filter_by(user_id=1).one()
        membership.notifications_enabled = False
        db.commit()
        save_reminder(db, 1, 1, '15', 120)
    assert notifications.send_event_reminders(at(13), path) == 0  # Secondary muted.
    assert notifications.send_event_reminders(at(14), path) == 1  # Own personal event.
    assert sent[-1][0] == '111' and '\nPrivate\n' in sent[-1][1]
    assert notifications.send_event_reminders(at(14, 45), path) == 1  # Bob still gets the shared event.
    assert sent[-1][0] == '222' and '\nShared\n' in sent[-1][1]
    assert notifications.send_event_reminders(at(14, 46), path) == 0
    assert [event['title'] for event in notifications.get_daily_events(date(2026, 11, 28), path, 1)] == ['All day', 'Private']
    with Session(engine) as db:
        db.query(GroupMember).filter_by(user_id=1).one().notifications_enabled = True
        db.commit()
    # Both elapsed intervals coalesce; no previous successful reminder is repeated.
    assert notifications.send_event_reminders(at(14, 47), path) == 1
    assert sent[-1][0] == '111' and '\nShared\n' in sent[-1][1]
    assert notifications.send_event_reminders(at(14, 48), path) == 0


def test_existing_memberships_migrate_to_enabled_without_resetting_later_choices(tmp_path, monkeypatch):
    from app.db import session as module
    path = str(tmp_path / 'groups-legacy.db')
    engine = create_engine(f'sqlite:///{path}')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(username='alice', password_hash='unused')
        db.add(user)
        db.flush()
        group = create_group(db, user.id, 'Команда')
        group_id, user_id = group.id, user.id
    with engine.begin() as connection:
        connection.exec_driver_sql('ALTER TABLE group_members DROP COLUMN notifications_enabled')
    monkeypatch.setattr(module, 'engine', engine)
    monkeypatch.setattr(module.settings, 'APP_DATABASE_PATH', path)
    monkeypatch.setattr(module.settings, 'APP_UPLOAD_FOLDER', str(tmp_path / 'uploads'))
    module.init_db()
    with Session(engine) as db:
        membership = db.get(GroupMember, (group_id, user_id))
        assert membership.notifications_enabled is True
        membership.notifications_enabled = False
        db.commit()
    module.init_db()
    with Session(engine) as db:
        assert db.get(GroupMember, (group_id, user_id)).notifications_enabled is False
        assert db.query(Group).count() == 1
    engine.dispose()
