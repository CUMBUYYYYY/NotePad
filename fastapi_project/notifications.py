import json
import logging
import os
import sqlite3
from datetime import date
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


LOGGER = logging.getLogger(__name__)
MESSAGE_LIMIT = 3900


class NotificationError(Exception):
    pass


def get_daily_events(event_date: date, db_path: str = 'calendar.db'):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            'SELECT title, description FROM events WHERE event_date = ? ORDER BY id ASC',
            (event_date.isoformat(),)
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def format_daily_events(events, event_date: date) -> str:
    if not events:
        return f'На сегодня, {event_date:%d.%m.%Y}, событий нет.'

    lines = [f'События на сегодня, {event_date:%d.%m.%Y}:']
    for event in events:
        lines.append('')
        lines.append(f'• {event["title"]}')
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
        raise NotificationError(f'Не удалось подключиться к API: {error.reason}.') from None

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


def send_daily_notifications(event_date: date | None = None, db_path: str = 'calendar.db', token: str | None = None, chat_id: str | None = None):
    event_date = event_date or date.today()
    message = format_daily_events(get_daily_events(event_date, db_path), event_date)
    messages = split_message(message)
    token = (token if token is not None else os.environ.get('TELEGRAM_BOT_TOKEN', '')).strip()
    chat_id = (chat_id if chat_id is not None else os.environ.get('TELEGRAM_CHAT_ID', '')).strip()
    if not token or not chat_id:
        raise NotificationError('Для Telegram нужно задать TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID.')

    for text in messages:
        send_telegram_message(token, chat_id, text)
    LOGGER.info('Telegram: отправлено сообщений: %d', len(messages))
    return 1
