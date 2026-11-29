"""Display calendar timestamps in Astrakhan time, keeping stored UTC intact."""
from datetime import date, datetime, timedelta, timezone
import re

EVENT_TIMEZONE = timezone(timedelta(hours=4))
EVENT_TIMEZONE_LABEL = 'UTC+4 (МСК+1)'


def validate_event_datetime(value: str) -> str:
    value = value.strip()
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?', value):
        raise ValueError('Укажите дату и время события.')
    try:
        datetime.fromisoformat(value)
    except ValueError:
        raise ValueError('Укажите корректные дату и время события.') from None
    return value.replace(' ', 'T')


def to_event_timezone(value: datetime) -> datetime:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(EVENT_TIMEZONE)


def event_today() -> date:
    return datetime.now(EVENT_TIMEZONE).date()


def format_event_date(value: str) -> str:
    # datetime-local form values already represent local calendar time.
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(EVENT_TIMEZONE)
    return parsed.strftime('%d.%m.%Y, %H:%M' if 'T' in value or ' ' in value else '%d.%m.%Y')
