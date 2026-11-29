import re

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

import notifications
from app.db.models import Base, Event, EventReminderPreference, ReminderDelivery, User
from app.services.reminders import save_reminder
from test_event_reminders import reminder_db, at
from test_collaboration import shared_event, login


def csrf(client, event_id):
    page = client.get(f'/event/{event_id}')
    assert page.status_code == 200
    return re.search(r'name="csrf_token" value="([^"]+)"', page.text)[1]


def test_group_members_save_only_their_own_preferences(authenticated_client, db_session, users):
    event = shared_event(db_session, users)
    client = authenticated_client
    data = {'csrf_token': csrf(client, event.id), 'primary': '15', 'secondary': '1440', 'user_id': users[1].id}
    page = client.post(f'/event/{event.id}/reminders', data=data)
    assert page.status_code == 200 and 'Моё напоминание сохранено.' in page.text
    preference = db_session.get(EventReminderPreference, (users[0].id, event.id))
    assert (preference.mode, preference.primary_minutes, preference.secondary_minutes) == ('custom', 15, 1440)
    assert db_session.get(EventReminderPreference, (users[1].id, event.id)) is None
    login(client, 'bob')
    assert 'Как в профиле — за час' in client.get(f'/event/{event.id}').text
    assert client.post(f'/event/{event.id}/reminders', data={
        'csrf_token': csrf(client, event.id), 'primary': 'off', 'secondary': '1440'}).status_code == 200
    assert db_session.get(EventReminderPreference, (users[1].id, event.id)).mode == 'off'
    assert preference.primary_minutes == 15
    assert db_session.get(Event, event.id).title == 'Командное обучение'
    login(client, 'outsider')
    assert client.post(f'/event/{event.id}/reminders', data={
        'csrf_token': re.search(r'name="csrf_token" value="([^"]+)"', client.get('/profile').text)[1],
        'primary': 'off'}).status_code == 404


@pytest.mark.parametrize('primary,secondary', [('17', ''), ('hello', ''), ('15', '15'), ('profile', '60'), ('15', '43201'), ('15', '-1')])
def test_invalid_choices_do_not_change_saved_settings(authenticated_client, db_session, users, primary, secondary):
    event = shared_event(db_session, users)
    save_reminder(db_session, users[0].id, event.id, '120', None)
    response = authenticated_client.post(f'/event/{event.id}/reminders', data={
        'csrf_token': csrf(authenticated_client, event.id), 'primary': primary, 'secondary': secondary})
    assert response.status_code in (400, 422)
    preference = db_session.get(EventReminderPreference, (users[0].id, event.id))
    assert preference.primary_minutes == 120 and preference.secondary_minutes is None


def test_reset_csrf_and_cascade(authenticated_client, db_session, users):
    event = shared_event(db_session, users)
    client = authenticated_client
    token = csrf(client, event.id)
    assert client.post(f'/event/{event.id}/reminders', data={'csrf_token': 'bad', 'primary': 'off'}).status_code == 403
    assert db_session.query(EventReminderPreference).count() == 0
    for primary, secondary in [('15', '1440'), ('profile', '')]:
        assert client.post(f'/event/{event.id}/reminders', data={
            'csrf_token': token, 'primary': primary, 'secondary': secondary}).status_code == 200
    assert db_session.query(EventReminderPreference).count() == 0
    save_reminder(db_session, users[0].id, event.id, 'off', None)
    db_session.delete(event)
    db_session.commit()
    assert db_session.query(EventReminderPreference).count() == 0


def test_two_reminders_at_separate_times_with_personal_overrides(reminder_db, monkeypatch):
    path, engine = reminder_db
    sent = []
    monkeypatch.setattr(notifications, 'send_telegram_message', lambda token, chat, message: sent.append((chat, message)))
    with Session(engine) as db:
        save_reminder(db, 1, 1, '15', 120)
        save_reminder(db, 1, 2, 'off', None)
    assert notifications.send_event_reminders(at(12, 59), path) == 0
    assert notifications.send_event_reminders(at(13), path) == 1
    assert sent[-1][0] == '111' and 'Shared' in sent[-1][1]
    assert notifications.send_event_reminders(at(13, 1), path) == 0
    assert notifications.send_event_reminders(at(14), path) == 0  # Profile default overridden.
    assert notifications.send_event_reminders(at(14, 45), path) == 2  # Alice + Bob, own choices.
    assert notifications.send_event_reminders(at(14, 46), path) == 0
    with Session(engine) as db:
        assert db.query(ReminderDelivery).count() == 3
        assert {row.reminder_slot for row in db.query(ReminderDelivery)} == {'primary', 'secondary'}


def test_late_start_coalesces_two_elapsed_reminders_and_retries(reminder_db, monkeypatch):
    path, engine = reminder_db
    with Session(engine) as db:
        save_reminder(db, 1, 1, '15', 1440)
        save_reminder(db, 1, 2, 'off', None)
        db.get(User, 2).telegram_chat_id = ''
        db.commit()
    def fail(*args):
        raise RuntimeError('failed')
    monkeypatch.setattr(notifications, 'send_telegram_message', fail)
    assert notifications.send_event_reminders(at(14, 45), path) == 0
    sent = []
    monkeypatch.setattr(notifications, 'send_telegram_message', lambda *args: sent.append(args))
    assert notifications.send_event_reminders(at(14, 46), path) == 1
    assert len(sent) == 1
    assert notifications.send_event_reminders(at(14, 47), path) == 0
    with Session(engine) as db:
        assert [row.status for row in db.query(ReminderDelivery)] == ['sent', 'sent']


def test_inherited_default_changes_and_equal_intervals_send_once(reminder_db, monkeypatch):
    path, engine = reminder_db
    monkeypatch.setattr(notifications, 'send_telegram_message', lambda *args: None)
    with Session(engine) as db:
        save_reminder(db, 1, 1, 'profile', 15)
        save_reminder(db, 1, 2, 'off', None)
        db.get(User, 1).reminder_minutes = 15
        db.get(User, 2).telegram_chat_id = ''
        db.commit()
    assert notifications.send_event_reminders(at(14), path) == 0
    assert notifications.send_event_reminders(at(14, 45), path) == 1
    with Session(engine) as db:
        assert db.query(ReminderDelivery).count() == 2
        db.get(User, 1).reminder_minutes = 0
        db.commit()
    # The now-different secondary interval must not duplicate the already delivered moment.
    assert notifications.send_event_reminders(at(15), path) == 0


@pytest.mark.parametrize('interrupted', [False, True])
def test_ledger_upgrade_preserves_sent_primary_and_allows_secondary(tmp_path, monkeypatch, db_session, interrupted):
    from app.db import session as module
    path = str(tmp_path / 'legacy-ledger.db')
    engine = create_engine(f'sqlite:///{path}')
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql('DROP TABLE reminder_deliveries')
        connection.exec_driver_sql('''CREATE TABLE reminder_deliveries (
            user_id INTEGER, event_id INTEGER, event_time TEXT, chat_id TEXT, status TEXT, claimed_at INTEGER,
            PRIMARY KEY (user_id, event_id, event_time, chat_id))''')
        connection.exec_driver_sql("INSERT INTO reminder_deliveries VALUES (1,1,'2026-11-28T15:00:00+04:00','111','sent',1)")
        if interrupted:
            connection.exec_driver_sql('ALTER TABLE reminder_deliveries RENAME TO reminder_deliveries_legacy')
            ReminderDelivery.__table__.create(connection)
    monkeypatch.setattr(module, 'engine', engine)
    monkeypatch.setattr(module.settings, 'APP_DATABASE_PATH', path)
    monkeypatch.setattr(module.settings, 'APP_UPLOAD_FOLDER', str(tmp_path / 'uploads'))
    module.init_db()
    module.init_db()
    assert 'reminder_slot' in inspect(engine).get_pk_constraint('reminder_deliveries')['constrained_columns']
    with Session(engine) as db:
        row = db.query(ReminderDelivery).one()
        assert row.status == 'sent' and row.reminder_slot == 'primary'
        db.add(User(id=1, username='alice', password_hash='unused', telegram_chat_id='111', reminder_minutes=60))
        db.add(Event(id=1, title='Saved', user_id=1, event_date='2026-11-28T15:00'))
        db.commit()
        save_reminder(db, 1, 1, 'profile', 15)
    monkeypatch.setattr(notifications, 'send_telegram_message', lambda *args: None)
    assert notifications.send_event_reminders(at(14), path) == 0
    assert notifications.send_event_reminders(at(14, 45), path) == 1
    engine.dispose()
