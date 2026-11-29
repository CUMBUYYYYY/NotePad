from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import notifications
from app.core.event_time import EVENT_TIMEZONE
from app.db.models import Base, Event, ReminderDelivery, User
from app.services.collaboration import create_group, join_group


@pytest.fixture
def reminder_db(tmp_path, db_session):
    engine = create_engine(f"sqlite:///{tmp_path / 'reminders.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        alice = User(username='alice', password_hash='unused', telegram_chat_id='111', reminder_minutes=60)
        bob = User(username='bob', password_hash='unused', telegram_chat_id='222', reminder_minutes=15)
        outsider = User(username='outsider', password_hash='unused', telegram_chat_id='333', reminder_minutes=60)
        db.add_all([alice, bob, outsider])
        db.commit()
        group = create_group(db, alice.id, 'Team')
        join_group(db, bob.id, group.invite_code)
        db.add_all([
            Event(title='Shared', event_date='2026-11-28T15:00', user_id=alice.id, group_id=group.id),
            Event(title='Private', event_date='2026-11-28T15:00', user_id=alice.id),
            Event(title='Tomorrow', event_date='2026-11-29T15:00', user_id=alice.id),
            Event(title='All day', event_date='2026-11-28', user_id=alice.id),
        ])
        db.commit()
    yield str(tmp_path / 'reminders.db'), engine
    engine.dispose()


def at(hour, minute=0):
    return datetime(2026, 11, 28, hour, minute, tzinfo=EVENT_TIMEZONE)


def test_individual_lead_times_privacy_and_persistent_dedup(reminder_db, monkeypatch):
    path, engine = reminder_db
    sent = []
    monkeypatch.setattr(notifications, 'send_telegram_message', lambda token, chat, message: sent.append((chat, message)))
    assert notifications.send_event_reminders(at(13, 59), path) == 0
    assert notifications.send_event_reminders(at(14), path) == 2
    assert {chat for chat, _ in sent} == {'111'}
    assert all('28.11.2026, 15:00' in message for _, message in sent)
    shared_message = next(message for _, message in sent if '\nShared\n' in message)
    private_message = next(message for _, message in sent if '\nPrivate\n' in message)
    assert 'Создатель события: alice' in shared_message
    assert 'Создатель события:' not in private_message
    assert notifications.send_event_reminders(at(14, 1), path) == 0
    assert notifications.send_event_reminders(at(14, 45), path) == 1
    assert sent[-1][0] == '222' and 'Shared' in sent[-1][1]
    assert 'Создатель события: alice' in sent[-1][1]
    assert 'Создатель события: bob' not in sent[-1][1]
    assert 'Private' not in sent[-1][1]
    # Uses fresh connections each time: delivery state survives process restarts.
    assert notifications.send_event_reminders(at(14, 46), path) == 0
    with Session(engine) as db:
        assert db.query(ReminderDelivery).count() == 3


def test_recurring_occurrences_send_independently_once(reminder_db, monkeypatch):
    from app.services.event_workflow import create_events
    path, engine = reminder_db
    sent = []
    monkeypatch.setattr(notifications, 'send_telegram_message', lambda token, chat, message: sent.append((chat, message)))
    with Session(engine) as db:
        alice = db.query(User).filter_by(username='alice').one()
        rows = create_events(db, {'title':'Daily standup','event_date':'2026-11-30T15:00'}, alice.id, frequency='daily', count=2)
        ids = {row.id for row in rows}
    first = datetime(2026, 11, 30, 14, tzinfo=EVENT_TIMEZONE)
    second = datetime(2026, 12, 1, 14, tzinfo=EVENT_TIMEZONE)
    assert notifications.send_event_reminders(first, path) == 1
    assert notifications.send_event_reminders(first, path) == 0
    assert notifications.send_event_reminders(second, path) == 1
    assert notifications.send_event_reminders(second, path) == 0
    assert len(sent) == 2 and all('Daily standup' in message for _, message in sent)
    with Session(engine) as db:
        assert {row.event_id for row in db.query(ReminderDelivery).all()} == ids


def test_preference_change_does_not_repeat_and_rescheduling_allows_new_reminder(reminder_db, monkeypatch):
    path, engine = reminder_db
    monkeypatch.setattr(notifications, 'send_telegram_message', lambda *args: None)
    assert notifications.send_event_reminders(at(14), path) == 2
    with Session(engine) as db:
        db.query(User).filter_by(username='alice').one().reminder_minutes = 15
        db.commit()
    assert notifications.send_event_reminders(at(14, 45), path) == 1  # Only Bob.
    with Session(engine) as db:
        db.query(Event).filter_by(title='Private').one().event_date = '2026-11-28T16:00'
        db.commit()
    assert notifications.send_event_reminders(at(15, 45), path) == 1


def test_failed_delivery_retries_without_resending_successes(reminder_db, monkeypatch, caplog):
    path, _ = reminder_db
    def fail(*args):
        raise RuntimeError('sensitive-token-must-not-be-logged')
    monkeypatch.setattr(notifications, 'send_telegram_message', fail)
    assert notifications.send_event_reminders(at(14), path) == 0
    assert 'sensitive-token' not in caplog.text
    monkeypatch.setattr(notifications, 'send_telegram_message', lambda *args: None)
    assert notifications.send_event_reminders(at(14, 1), path) == 2
    assert notifications.send_event_reminders(at(14, 2), path) == 0


def test_left_group_disabled_user_and_past_events_are_skipped(reminder_db, monkeypatch):
    path, engine = reminder_db
    sent = []
    monkeypatch.setattr(notifications, 'send_telegram_message', lambda *args: sent.append(args))
    with engine.begin() as conn:
        conn.exec_driver_sql('DELETE FROM group_members WHERE user_id=2')
        conn.exec_driver_sql("UPDATE users SET telegram_chat_id='' WHERE id=1")
    assert notifications.send_event_reminders(at(14, 45), path) == 0
    assert notifications.send_event_reminders(at(16), path) == 0
    assert not sent


def test_zero_minutes_day_before_and_timezone_offset(reminder_db, monkeypatch):
    path, engine = reminder_db
    sent = []
    monkeypatch.setattr(notifications, 'send_telegram_message', lambda *args: sent.append(args))
    with Session(engine) as db:
        alice = db.query(User).filter_by(username='alice').one()
        alice.reminder_minutes = 0
        db.query(User).filter_by(username='bob').one().telegram_chat_id = ''
        # 11:00 UTC is 15:00 in the calendar.
        db.query(Event).filter_by(title='Private').one().event_date = '2026-11-28T11:00:00+00:00'
        db.commit()
    assert notifications.send_event_reminders(at(14, 59), path) == 0
    assert notifications.send_event_reminders(at(15), path) == 2
    with Session(engine) as db:
        db.query(User).filter_by(username='alice').one().reminder_minutes = 1440
        db.commit()
    assert notifications.send_event_reminders(at(15), path) == 1  # Tomorrow's event.


def test_deleting_event_cleans_delivery_ledger(reminder_db, monkeypatch):
    path, engine = reminder_db
    monkeypatch.setattr(notifications, 'send_telegram_message', lambda *args: None)
    assert notifications.send_event_reminders(at(14), path) == 2
    with Session(engine) as db:
        db.delete(db.query(Event).filter_by(title='Private').one())
        db.commit()
        assert db.query(ReminderDelivery).count() == 1


def test_profile_saves_only_current_users_lead_time(authenticated_client, users, db_session):
    import re
    client = authenticated_client
    def csrf():
        return re.search(r'name="csrf_token" value="([^"]+)"', client.get('/profile').text)[1]
    page = client.get('/profile').text
    assert 'type="number"' not in page
    for label in ('За 15 минут', 'За час', 'За 2 часа', 'За 4 часа', 'За сутки'):
        assert label in page
    for minutes in (15, 60, 120, 240, 1440):
        assert client.post('/profile', data={'csrf_token': csrf(), 'reminder_minutes': str(minutes)}).status_code == 200
        assert users[0].reminder_minutes == minutes
    assert client.post('/profile', data={'csrf_token': csrf(), 'reminder_minutes': '1440', 'user_id': users[1].id}).status_code == 200
    assert users[0].reminder_minutes == 1440 and users[1].reminder_minutes == 60
    for value in ('-1', '43201', 'hello', '1.5'):
        assert client.post('/profile', data={'csrf_token': csrf(), 'reminder_minutes': value}).status_code in (400, 422)
        assert users[0].reminder_minutes == 1440
    assert client.post('/profile', data={'csrf_token': 'invalid', 'reminder_minutes': '0'}).status_code == 403
    assert client.post('/profile', data={'csrf_token': csrf()}).status_code == 200
    assert users[0].reminder_minutes == 1440
