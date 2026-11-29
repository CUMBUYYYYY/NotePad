"""Shared bot configuration, command handling and per-user destinations."""
import hashlib
import logging
import re
from threading import Lock

from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import TelegramContact, TelegramUpdateCursor, User

_updates_lock = Lock()
LOGGER = logging.getLogger(__name__)


def shared_bot_token() -> str:
    token = settings.TELEGRAM_BOT_TOKEN.get_secret_value().strip()
    return token if re.fullmatch(r'[0-9]{5,}:[A-Za-z0-9_-]{20,}', token) else ''


def telegram_profile_context(user: User) -> dict:
    username = settings.TELEGRAM_BOT_USERNAME.strip().lstrip('@')
    bot_url = f'https://web.telegram.org/k/#@{username}' if re.fullmatch(r'[A-Za-z0-9_]{5,32}', username) else ''
    return {
        'telegram_available': bool(shared_bot_token()),
        'telegram_connected': bool(shared_bot_token() and user.telegram_chat_id),
        'telegram_chat_id': user.telegram_chat_id or '',
        'telegram_bot_url': bot_url,
        'reminder_minutes': user.reminder_minutes if user.reminder_minutes is not None else 60,
    }


def sync_telegram_updates(db: Session) -> int:
    """Cache incoming contacts and reply to private /start commands."""
    from notifications import _post_json, NotificationError, send_telegram_message

    token = shared_bot_token()
    if not token:
        return 0
    bot_key = hashlib.sha256(token.encode('utf-8')).hexdigest()
    processed = 0
    with _updates_lock:
        cursor = db.get(TelegramUpdateCursor, bot_key)
        if cursor is None:
            cursor = TelegramUpdateCursor(bot_key=bot_key, next_offset=0)
            db.add(cursor)
        # Persist each page before acknowledging it with the next offset.
        for _ in range(10):
            result = _post_json(f'https://api.telegram.org/bot{token}/getUpdates',
                                {'offset': cursor.next_offset, 'limit': 100, 'timeout': 0,
                                 'allowed_updates': ['message']})
            if not result.get('ok') or not isinstance(result.get('result'), list):
                raise NotificationError('Invalid Telegram updates')
            updates = result['result']
            for update in updates:
                # Ignore repeated updates even if a transport or mock returns them.
                if int(update['update_id']) < cursor.next_offset:
                    continue
                message = update.get('message') or {}
                chat = message.get('chat') or {}
                sender = message.get('from') or {}
                if (chat.get('type') == 'private' and chat.get('id') == sender.get('id')
                        and not sender.get('is_bot') and isinstance(chat.get('id'), int)
                        and chat['id'] > 0):
                    chat_id = str(chat['id'])
                    contact = db.get(TelegramContact, (bot_key, chat_id))
                    if contact is None:
                        contact = TelegramContact(bot_key=bot_key, chat_id=chat_id)
                        db.add(contact)
                    contact.username = (sender.get('username') or '').lower()
                    db.flush()
                    text = message.get('text') or ''
                    command = text.split(maxsplit=1)[0] if text.strip() else ''
                    command_name, _, command_bot = command.partition('@')
                    configured_name = settings.TELEGRAM_BOT_USERNAME.lstrip('@').lower()
                    if command_name == '/start' and (not command_bot or command_bot.lower() == configured_name):
                        reply = (
                            f'Бот Notepad готов к подключению.\nВаш Chat ID: {chat_id}\n\n'
                            'Откройте профиль в календаре, введите этот Chat ID '
                            'в разделе Telegram и нажмите «Сохранить». '
                            'Также можно указать своё имя Telegram, если оно задано.\n'
                            'После подключения вы будете получать свои события и события своих групп.'
                        )
                        try:
                            send_telegram_message(token, chat_id, reply)
                            LOGGER.info('Telegram: отправлен ответ на /start.')
                        except Exception:
                            # A blocked chat must not prevent handling other commands.
                            LOGGER.warning('Telegram: не удалось ответить на команду /start.')
                cursor.next_offset = max(cursor.next_offset, int(update['update_id']) + 1)
                processed += 1
            db.commit()
            if len(updates) < 100:
                break
    return processed


def poll_telegram_updates() -> None:
    """Background job; never expose token-bearing request errors to logs."""
    if not shared_bot_token():
        return
    from app.db.session import SessionLocal

    try:
        with SessionLocal() as db:
            sync_telegram_updates(db)
    except Exception:
        LOGGER.warning('Telegram: не удалось получить сообщения бота. Проверьте подключение и отсутствие другого обработчика.')


def resolve_username(db: Session, username: str) -> str:
    from notifications import _post_json

    token = shared_bot_token()
    bot_key = hashlib.sha256(token.encode('utf-8')).hexdigest()
    try:
        sync_telegram_updates(db)
        contacts = db.query(TelegramContact).filter_by(bot_key=bot_key, username=username.lower()).all()
        for contact in contacts:
            # Usernames can change owners: verify the current username by ID.
            result = _post_json(f'https://api.telegram.org/bot{token}/getChat', {'chat_id': contact.chat_id})
            chat = result.get('result') or {}
            if (result.get('ok') and chat.get('type') == 'private'
                    and str(chat.get('id')) == contact.chat_id
                    and (chat.get('username') or '').lower() == username.lower()):
                return contact.chat_id
    except Exception:
        db.rollback()
        raise ValueError('Не удалось проверить имя в Telegram. Попробуйте позже или введите числовой Chat ID.') from None
    raise ValueError('Имя не найдено. Отправьте /start общему боту и повторите сохранение или введите Chat ID.')


def update_telegram_destination(db: Session, user: User, destination: str, disconnect: bool = False) -> None:
    if disconnect:
        user.telegram_chat_id = ''
        user.telegram_token_encrypted = ''
        return
    destination = destination.strip()
    if not destination or destination == user.telegram_chat_id:
        return
    if not shared_bot_token():
        raise ValueError('Общий Telegram-бот ещё не настроен администратором.')
    if re.fullmatch(r'[1-9][0-9]{0,19}', destination):
        chat_id = destination
    elif re.fullmatch(r'@?[A-Za-z][A-Za-z0-9_]{4,31}', destination):
        chat_id = resolve_username(db, destination.lstrip('@'))
    else:
        raise ValueError('Введите положительный числовой Chat ID или имя пользователя Telegram, например @username.')
    user.telegram_chat_id = chat_id
    user.telegram_token_encrypted = ''
