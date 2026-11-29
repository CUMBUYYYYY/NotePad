import json
import logging
import sqlite3
from datetime import date, datetime, timedelta
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from app.core.event_time import event_today, EVENT_TIMEZONE
from app.services.telegram_service import shared_bot_token
from app.services.reminders import reminder_slots


LOGGER = logging.getLogger(__name__)
MESSAGE_LIMIT = 3900


def reminder_start(value: str) -> datetime | None:
    if 'T' not in value and ' ' not in value:
        return None
    try:
        start = datetime.fromisoformat(value)
    except ValueError:
        return None
    return start.replace(tzinfo=EVENT_TIMEZONE) if start.tzinfo is None else start.astimezone(EVENT_TIMEZONE)


def reminder_is_due(value: str, minutes: int, now: datetime) -> bool:
    start = reminder_start(value)
    return (start is not None and 0 <= minutes <= 43200
            and start - timedelta(minutes=minutes) <= now <= start + timedelta(minutes=1))


def send_event_reminders(now: datetime | None = None, db_path: str = 'calendar.db') -> int:
    token = shared_bot_token()
    if not token:
        return 0
    now = now or datetime.now(EVENT_TIMEZONE)
    now = now.replace(tzinfo=EVENT_TIMEZONE) if now.tzinfo is None else now.astimezone(EVENT_TIMEZONE)
    delivered = 0
    with sqlite3.connect(db_path) as connection:
        connection.row_factory = sqlite3.Row
        candidates = connection.execute(
            '''SELECT u.id AS user_id, e.id AS event_id, e.event_date, u.reminder_minutes,
                      p.mode, p.primary_minutes, p.secondary_minutes
               FROM users u JOIN events e ON (e.user_id = u.id OR EXISTS (
                   SELECT 1 FROM group_members m WHERE m.user_id = u.id AND m.group_id = e.group_id))
               LEFT JOIN event_reminder_preferences p ON p.user_id=u.id AND p.event_id=e.id
               WHERE u.telegram_chat_id != '' AND substr(e.event_date, 1, 10) BETWEEN ? AND ?
               AND NOT EXISTS (SELECT 1 FROM group_members muted WHERE muted.user_id=u.id
                   AND muted.group_id=e.group_id AND muted.notifications_enabled=0)''',
            ((now.date() - timedelta(days=1)).isoformat(), (now.date() + timedelta(days=31)).isoformat()),
        ).fetchall()
    for candidate in candidates:
        if not due_slots(candidate, now):
            continue
        try:
            with sqlite3.connect(db_path) as connection:
                connection.row_factory = sqlite3.Row
                # Read current visibility and settings immediately before claiming delivery.
                event = connection.execute(
                    '''SELECT e.*, u.telegram_chat_id, u.reminder_minutes,
                              p.mode, p.primary_minutes, p.secondary_minutes, author.username AS author_name
                       FROM events e JOIN users u ON u.id = ?
                       LEFT JOIN users author ON author.id=e.user_id
                       LEFT JOIN event_reminder_preferences p ON p.user_id=u.id AND p.event_id=e.id
                       WHERE e.id = ? AND u.telegram_chat_id != '' AND
                       (e.user_id = u.id OR EXISTS (SELECT 1 FROM group_members m
                            WHERE m.group_id = e.group_id AND m.user_id = u.id))
                       AND NOT EXISTS (SELECT 1 FROM group_members muted WHERE muted.user_id=u.id
                           AND muted.group_id=e.group_id AND muted.notifications_enabled=0)''',
                    (candidate['user_id'], candidate['event_id']),
                ).fetchone()
                if event is None or not due_slots(event, now):
                    continue
                start = reminder_start(event['event_date'])
                key = (candidate['user_id'], event['id'], start.isoformat(), event['telegram_chat_id'])
                timestamp = int(now.timestamp())
                claimed_keys = []
                for slot in due_slots(event, now):
                    slot_key = (*key, slot)
                    claimed = connection.execute(
                        '''INSERT OR IGNORE INTO reminder_deliveries
                           (user_id, event_id, event_time, chat_id, reminder_slot, status, claimed_at)
                           VALUES (?, ?, ?, ?, ?, 'sending', ?)''', (*slot_key, timestamp),
                    ).rowcount
                    if not claimed:
                        claimed = connection.execute(
                            '''UPDATE reminder_deliveries SET status='sending', claimed_at=?
                               WHERE user_id=? AND event_id=? AND event_time=? AND chat_id=? AND reminder_slot=?
                               AND (status='failed' OR (status='sending' AND claimed_at <= ?))''',
                            (timestamp, *slot_key, timestamp - 300),
                        ).rowcount
                    if claimed:
                        claimed_keys.append(slot_key)
                connection.commit()
                if not claimed_keys:
                    continue
                title = event['title'][:300]
                description = (event['description'] or '').strip()[:2500]
                message = f'Напоминание о событии\n\n{title}\nДата: {start:%d.%m.%Y, %H:%M}'
                if event['group_id'] is not None:
                    author_name = (event['author_name'] or 'Неизвестный автор')[:300]
                    message += f'\nСоздатель события: {author_name}'
                if description:
                    message += '\n\n' + description
                try:
                    send_telegram_message(token, event['telegram_chat_id'], message)
                except Exception:
                    connection.executemany(
                        '''UPDATE reminder_deliveries SET status='failed'
                           WHERE user_id=? AND event_id=? AND event_time=? AND chat_id=? AND reminder_slot=?''', claimed_keys)
                    connection.commit()
                    raise
                # When the server catches up with two elapsed reminders, send one message.
                connection.executemany(
                    '''UPDATE reminder_deliveries SET status='sent'
                       WHERE user_id=? AND event_id=? AND event_time=? AND chat_id=? AND reminder_slot=?''', claimed_keys)
                connection.commit()
                delivered += 1
        except Exception:
            LOGGER.warning('Telegram: не удалось отправить напоминание пользователю id=%s', candidate['user_id'])
    return delivered


def due_slots(event, now):
    return [slot for slot, minutes in reminder_slots(
        event['mode'] or 'profile', event['primary_minutes'], event['secondary_minutes'], event['reminder_minutes'])
        if reminder_is_due(event['event_date'], minutes, now)]


class NotificationError(Exception):
    pass


def get_daily_events(event_date: date, db_path: str = 'calendar.db', user_id: int | None = None):
    if user_id is None:
        raise ValueError('Для выборки событий требуется пользователь')
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            '''SELECT e.title, e.description, e.event_date FROM events e
               WHERE substr(e.event_date, 1, 10) = ? AND (
                   e.user_id = ? OR EXISTS (
                       SELECT 1 FROM group_members m WHERE m.group_id = e.group_id AND m.user_id = ?
                   )
               ) AND NOT EXISTS (SELECT 1 FROM group_members muted WHERE muted.user_id=?
                   AND muted.group_id=e.group_id AND muted.notifications_enabled=0)
               ORDER BY e.event_date, e.id''',
            (event_date.isoformat(), user_id, user_id, user_id)
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def format_daily_events(events, event_date: date) -> str:
    if not events:
        return f'На сегодня, {event_date:%d.%m.%Y}, событий нет.'

    lines = [f'События на сегодня, {event_date:%d.%m.%Y} (UTC+4):']
    for event in events:
        lines.append('')
        time_label = (event.get('event_date') or '')[11:16]
        lines.append(f'• {time_label + " — " if time_label else ""}{event["title"]}')
        description = (event.get('description') or '').strip()
        if description:
            lines.append(description)
    return '\n'.join(lines)


def split_message(message: str, limit: int = MESSAGE_LIMIT):
    chunks = []
    while len(message) > limit:
        split_at = message.rfind('\n', 0, limit + 1)
        if split_at <= 0:
            split_at = message.rfind(' ', 0, limit + 1)
        if split_at <= 0:
            split_at = limit
        chunks.append(message[:split_at].strip())
        message = message[split_at:].strip()
    if message:
        chunks.append(message)
    return chunks


def _post_json(url: str, payload: dict, headers: dict | None = None):
    request_headers = {'Content-Type': 'application/json'}
    if headers:
        request_headers.update(headers)
    request = Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
        headers=request_headers,
        method='POST',
    )
    try:
        with urlopen(request, timeout=15) as response:
            response_body = response.read()
    except HTTPError as error:
        error.close()
        raise NotificationError(f'API вернул HTTP {error.code}.') from None
    except URLError as error:
        raise NotificationError('Не удалось подключиться к Telegram API.') from None

    try:
        result = json.loads(response_body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise NotificationError('API вернул некорректный JSON.') from None
    if not isinstance(result, dict):
        raise NotificationError('API вернул неожиданный формат ответа.')
    return result


def send_telegram_message(token: str, chat_id: str, text: str):
    url = f'https://api.telegram.org/bot{token}/sendMessage'
    result = _post_json(url, {'chat_id': chat_id, 'text': text})
    if not result.get('ok'):
        raise NotificationError('Telegram отклонил сообщение.')


def send_daily_notifications(event_date: date | None = None, db_path: str = 'calendar.db'):
    token = shared_bot_token()
    if not token:
        return 0
    event_date = event_date or event_today()
    with sqlite3.connect(db_path) as connection:
        users = connection.execute(
            "SELECT id FROM users WHERE telegram_chat_id != ''"
        ).fetchall()
    delivered = 0
    for (user_id,) in users:
        try:
            # Read current credentials and memberships for each delivery.
            with sqlite3.connect(db_path) as connection:
                credentials = connection.execute(
                    "SELECT telegram_chat_id FROM users WHERE id = ? AND telegram_chat_id != ''",
                    (user_id,),
                ).fetchone()
            if credentials is None:
                continue
            message = format_daily_events(get_daily_events(event_date, db_path, user_id), event_date)
            for chunk in split_message(message):
                send_telegram_message(token, credentials[0], chunk)
            delivered += 1
        except Exception:
            # Never log tokens, destination IDs, request URLs or event content.
            LOGGER.warning('Telegram: не удалось отправить сводку пользователю id=%s', user_id)
    LOGGER.info('Telegram: доставлено личных сводок: %d', delivered)
    return delivered
