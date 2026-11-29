import re
from datetime import date

import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

import notifications
from app.core.config import settings
from app.db.models import Base, Event, TelegramContact, User
from app.services.collaboration import create_group, join_group
from app.services.telegram_service import update_telegram_destination
from app.services.telegram_service import sync_telegram_updates

TOKEN_A = '123456789:' + 'A' * 35
TOKEN_B = '987654321:' + 'B' * 35


@pytest.fixture(autouse=True)
def mock_command_replies(monkeypatch):
    # Unit tests must never send Telegram messages, including /start replies.
    monkeypatch.setattr(notifications, 'send_telegram_message', lambda *args: None)


def csrf(client):
    response = client.get('/profile')
    assert response.status_code == 200
    return re.search(r'name="csrf_token" value="([^"]+)"', response.text)[1]


def login(client, username):
    assert client.post('/login', data={'username': username, 'password': 'test-password'}, follow_redirects=False).status_code == 303


def test_users_manage_only_own_destination_and_cannot_change_bot(authenticated_client, users):
    client = authenticated_client
    data = {'csrf_token': csrf(client), 'telegram_bot_token': TOKEN_B, 'TELEGRAM_BOT_TOKEN': TOKEN_B, 'telegram_chat_id': '111111'}
    assert client.post('/profile', data=data).status_code == 200
    assert settings.TELEGRAM_BOT_TOKEN.get_secret_value() == TOKEN_A
    assert users[0].telegram_chat_id == '111111' and users[0].telegram_token_encrypted == ''
    page = client.get('/profile')
    assert 'Подключено для Chat ID 111111' in page.text
    assert 'telegram_bot_token' not in page.text
    assert TOKEN_A not in page.text and TOKEN_B not in page.text
    assert TOKEN_A not in str(client.cookies)
    assert 'https://web.telegram.org/k/#@notepad_test_bot' in page.text
    login(client, 'bob')
    assert '111111' not in client.get('/profile').text
    assert client.post('/profile', data={'csrf_token': csrf(client), 'telegram_chat_id': '222222', 'user_id': users[0].id}).status_code == 200
    assert users[0].telegram_chat_id == '111111' and users[1].telegram_chat_id == '222222'
    assert client.post('/profile', data={'csrf_token': csrf(client), 'disconnect_telegram': 'true'}).status_code == 200
    assert users[1].telegram_chat_id == '' and users[0].telegram_chat_id == '111111'


def test_invalid_destination_and_csrf_do_not_change_settings(authenticated_client, users):
    client = authenticated_client
    assert client.post('/profile', data={'csrf_token': csrf(client), 'telegram_chat_id': '333333'}).status_code == 200
    for destination in ('-10012345', 'bad', '0', '<script>', '1' * 21):
        assert client.post('/profile', data={'csrf_token': csrf(client), 'telegram_chat_id': destination}).status_code == 400
        assert users[0].telegram_chat_id == '333333'
    assert client.post('/profile', data={'csrf_token': 'invalid', 'disconnect_telegram': 'true'}).status_code == 403
    assert users[0].telegram_chat_id == '333333'


def test_unconfigured_shared_bot_does_not_block_profile(authenticated_client, users, monkeypatch):
    monkeypatch.setattr(settings, 'TELEGRAM_BOT_TOKEN', SecretStr(''))
    client = authenticated_client
    assert 'ещё не настроил' in client.get('/profile').text
    assert client.post('/profile', data={'csrf_token': csrf(client)}).status_code == 200
    assert client.post('/profile', data={'csrf_token': csrf(client), 'telegram_chat_id': '111111'}).status_code == 400
    assert users[0].telegram_chat_id == ''
    users[0].telegram_chat_id = '111111'
    assert client.post('/profile', data={'csrf_token': csrf(client), 'disconnect_telegram': 'true'}).status_code == 200


def update(number, username='AliceTelegram', chat_id=111111, chat_type='private'):
    return {'update_id': number, 'message': {
        'chat': {'id': chat_id, 'type': chat_type},
        'from': {'id': chat_id, 'username': username, 'is_bot': False}, 'text': '/start'}}


def test_username_resolution_caches_other_users_and_uses_numeric_id(authenticated_client, db_session, users, monkeypatch):
    requests = []
    batches = [[update(10), update(11, 'BobTelegram', 222222)], []]
    def post(url, payload):
        requests.append((url.rsplit('/', 1)[1], payload))
        if url.endswith('/getUpdates'):
            return {'ok': True, 'result': batches.pop(0)}
        chat_id = int(payload['chat_id'])
        return {'ok': True, 'result': {'id': chat_id, 'type': 'private', 'username': 'AliceTelegram' if chat_id == 111111 else 'BobTelegram'}}
    monkeypatch.setattr(notifications, '_post_json', post)
    client = authenticated_client
    assert client.post('/profile', data={'csrf_token': csrf(client), 'telegram_chat_id': '@alicetelegram'}).status_code == 200
    assert users[0].telegram_chat_id == '111111'
    assert db_session.query(TelegramContact).count() == 2
    login(client, 'bob')
    assert client.post('/profile', data={'csrf_token': csrf(client), 'telegram_chat_id': 'BobTelegram'}).status_code == 200
    assert users[1].telegram_chat_id == '222222'
    assert requests[2][1]['offset'] == 12


@pytest.mark.parametrize('result', [
    {'id': 111111, 'type': 'private', 'username': 'SomeoneElse'},
    {'id': 111111, 'type': 'supergroup', 'username': 'AliceTelegram'},
])
def test_stale_or_nonprivate_username_not_linked(db_session, users, monkeypatch, result):
    def post(url, payload):
        return {'ok': True, 'result': [update(10)] if url.endswith('/getUpdates') else result}
    monkeypatch.setattr(notifications, '_post_json', post)
    with pytest.raises(ValueError, match='Имя не найдено'):
        update_telegram_destination(db_session, users[0], '@AliceTelegram')
    assert not users[0].telegram_chat_id


def test_lookup_error_does_not_leak_token(authenticated_client, monkeypatch):
    def fail(*args):
        raise RuntimeError('secret ' + TOKEN_A)
    monkeypatch.setattr(notifications, '_post_json', fail)
    client = authenticated_client
    response = client.post('/profile', data={'csrf_token': csrf(client), 'telegram_chat_id': '@AliceTelegram'})
    assert response.status_code == 400
    assert TOKEN_A not in response.text and 'Не удалось проверить' in response.text


def test_lookup_paginates_without_losing_contacts(db_session, users, monkeypatch):
    db_session.autoflush = False
    batches = [[update(i, 'OtherUser', 222222) for i in range(100)], [update(100)]]
    offsets = []
    def post(url, payload):
        if url.endswith('/getUpdates'):
            offsets.append(payload['offset'])
            return {'ok': True, 'result': batches.pop(0)}
        return {'ok': True, 'result': {'id': 111111, 'type': 'private', 'username': 'AliceTelegram'}}
    monkeypatch.setattr(notifications, '_post_json', post)
    update_telegram_destination(db_session, users[0], '@AliceTelegram')
    assert users[0].telegram_chat_id == '111111'
    assert offsets == [0, 100]
    assert db_session.query(TelegramContact).count() == 2


@pytest.fixture
def notification_db(tmp_path, db_session):
    path = tmp_path / 'notifications.db'
    engine = create_engine(f'sqlite:///{path}')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        alice, bob, outsider = [User(username=name, password_hash='unused') for name in ('alice', 'bob', 'outsider')]
        db.add_all([alice, bob, outsider])
        db.commit()
        group = create_group(db, alice.id, 'Команда')
        join_group(db, bob.id, group.invite_code)
        alice.telegram_chat_id = '111111'
        bob.telegram_chat_id = '222222'
        # Legacy encrypted personal tokens must never select the sending bot.
        alice.telegram_token_encrypted = 'obsolete-unreadable-token'
        bob.telegram_token_encrypted = 'another-obsolete-token'
        db.add_all([
            Event(title='Личное Alice', description='Только Alice', event_date='2026-11-27T09:30', user_id=alice.id),
            Event(title='Личное Bob', event_date='2026-11-27T14:00', user_id=bob.id),
            Event(title='Общее', event_date='2026-11-27T16:00', user_id=alice.id, group_id=group.id),
            Event(title='Чужой секрет', event_date='2026-11-27', user_id=outsider.id),
            Event(title='Завтра', event_date='2026-11-28', user_id=alice.id),
        ])
        db.commit()
    yield str(path), engine
    engine.dispose()


def test_shared_bot_delivery_does_not_leak_private_events(notification_db, monkeypatch):
    path, engine = notification_db
    sent = []
    monkeypatch.setattr(notifications, 'send_telegram_message', lambda token, chat_id, message: sent.append((token, chat_id, message)))
    assert notifications.send_daily_notifications(date(2026, 11, 27), path) == 2
    alice = next(message for token, chat_id, message in sent if chat_id == '111111')
    bob = next(message for token, chat_id, message in sent if chat_id == '222222')
    assert 'Личное Alice' in alice and 'Личное Bob' not in alice
    assert 'Личное Bob' in bob and 'Личное Alice' not in bob
    assert 'Общее' in alice and 'Общее' in bob
    assert '09:30' in alice
    assert all('Чужой секрет' not in message and 'Завтра' not in message for _, _, message in sent)
    assert all(token == TOKEN_A for token, _, _ in sent)
    with engine.begin() as connection:
        connection.execute(text('DELETE FROM group_members WHERE user_id=2'))
    sent.clear()
    assert notifications.send_daily_notifications(date(2026, 11, 27), path) == 2
    assert 'Общее' not in next(message for _, chat_id, message in sent if chat_id == '222222')


def test_failed_delivery_does_not_break_other_users(notification_db, monkeypatch, caplog):
    path, engine = notification_db
    sent = []
    def send(token, chat_id, message):
        if chat_id == '111111':
            raise notifications.NotificationError('failure ' + TOKEN_A)
        sent.append(chat_id)
    monkeypatch.setattr(notifications, 'send_telegram_message', send)
    assert notifications.send_daily_notifications(date(2026, 11, 27), path) == 1
    assert sent == ['222222'] and TOKEN_A not in caplog.text
    with engine.begin() as connection:
        connection.execute(text("UPDATE users SET telegram_chat_id='' WHERE id=1"))
    sent.clear()
    assert notifications.send_daily_notifications(date(2026, 11, 27), path) == 1
    assert sent == ['222222']


def test_missing_common_token_disables_delivery(notification_db, monkeypatch):
    path, _ = notification_db
    monkeypatch.setattr(settings, 'TELEGRAM_BOT_TOKEN', SecretStr(''))
    sent = []
    monkeypatch.setattr(notifications, 'send_telegram_message', lambda *args: sent.append(args))
    assert notifications.send_daily_notifications(date(2026, 11, 27), path) == 0
    assert sent == []
    with pytest.raises(ValueError):
        notifications.get_daily_events(date(2026, 11, 27), path)


def test_scheduler_checks_reminders_instead_of_daily_digest(db_session, monkeypatch):
    import app.main as main
    captured = {}
    jobs = []
    class FakeScheduler:
        running = False
        def add_job(self, function, trigger, **kwargs):
            job = dict(function=function, trigger=trigger, **kwargs)
            jobs.append(job)
            if kwargs['id'] == 'event_reminders':
                captured.update(job)
        def start(self):
            captured['started'] = True
    monkeypatch.setattr(main, 'scheduler', FakeScheduler())
    main.start_notification_scheduler()
    assert captured['trigger'] == 'interval' and captured['seconds'] == 30
    assert captured['next_run_time'].utcoffset().total_seconds() == 4 * 3600
    assert captured['function'] is notifications.send_event_reminders
    assert not any(job['trigger'] == 'cron' for job in jobs)
    assert captured['kwargs'] == {'db_path': settings.APP_DATABASE_PATH}
    assert captured['started'] and captured['max_instances'] == 1
    poll_job = next(job for job in jobs if job['id'] == 'telegram_bot_updates')
    assert poll_job['seconds'] == 5 and poll_job['max_instances'] == 1
    assert poll_job['next_run_time'] is not None


def test_start_reply_contains_own_chat_id_and_is_not_repeated(db_session, monkeypatch):
    sent = []
    monkeypatch.setattr(notifications, '_post_json', lambda *args: {'ok': True, 'result': [update(10)]})
    monkeypatch.setattr(notifications, 'send_telegram_message', lambda *args: sent.append(args))
    assert sync_telegram_updates(db_session) == 1
    assert sync_telegram_updates(db_session) == 0
    assert len(sent) == 1
    assert sent[0][0] == TOKEN_A and sent[0][1] == '111111'
    assert 'Chat ID: 111111' in sent[0][2] and 'Сохранить' in sent[0][2]
    assert TOKEN_A not in sent[0][2]


def test_group_and_ordinary_messages_get_no_start_reply(db_session, monkeypatch):
    ordinary = update(11)
    ordinary['message']['text'] = 'hello'
    sent = []
    monkeypatch.setattr(notifications, '_post_json', lambda *args: {'ok': True, 'result': [update(10, chat_type='supergroup'), ordinary]})
    monkeypatch.setattr(notifications, 'send_telegram_message', lambda *args: sent.append(args))
    assert sync_telegram_updates(db_session) == 2
    assert not sent


def test_start_failure_does_not_stop_other_users_or_expose_token(db_session, monkeypatch, caplog):
    sent = []
    monkeypatch.setattr(notifications, '_post_json', lambda *args: {'ok': True, 'result': [update(10), update(11, 'BobTelegram', 222222)]})
    def send(token, chat_id, message):
        if chat_id == '111111':
            raise RuntimeError(TOKEN_A)
        sent.append(chat_id)
    monkeypatch.setattr(notifications, 'send_telegram_message', send)
    assert sync_telegram_updates(db_session) == 2
    assert sent == ['222222'] and TOKEN_A not in caplog.text
