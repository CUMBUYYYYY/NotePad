"""Shared event mutations for HTML/API, finite series and revision history."""
import json
import secrets
import shutil
from calendar import monthrange
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import HTTPException
from app.core.config import settings
from app.core.event_time import EVENT_TIMEZONE, validate_event_datetime, format_event_date
from app.db.models import Event, EventSeries, EventRevision, File, User
from app.services.collaboration import check_group
from app.services.file_service import store_upload

FIELDS = {'title': 'Название', 'description': 'Описание', 'event_date': 'Дата и время',
          'category': 'Категория', 'group_id': 'Доступ', 'files': 'Файлы'}
FREQUENCIES = {'daily': 'Ежедневно', 'weekly': 'Еженедельно', 'monthly': 'Ежемесячно'}
ACTIONS = {'created': 'Создано событие', 'updated': 'Изменено событие', 'duplicated': 'Создана копия',
           'file_deleted': 'Удалён файл'}


def local_datetime(value):
    parsed = datetime.fromisoformat(value)
    return parsed.astimezone(EVENT_TIMEZONE).replace(tzinfo=None) if parsed.tzinfo else parsed


def normalized_date(value):
    try:
        parsed = local_datetime(validate_event_datetime(value))
        return parsed.isoformat(timespec='minutes' if parsed.second == 0 and parsed.microsecond == 0 else 'auto')
    except (ValueError, OverflowError):
        raise HTTPException(422, 'Укажите корректные дату и время события.') from None


def occurrence_dates(value, frequency='none', count=1):
    start = local_datetime(normalized_date(value))
    if frequency not in ('none', *FREQUENCIES):
        raise HTTPException(422, 'Неизвестный вариант повторения.')
    if frequency == 'none':
        return [normalized_date(value)]
    if not 2 <= count <= 100:
        raise HTTPException(422, 'В серии должно быть от 2 до 100 событий.')
    dates = []
    try:
        for offset in range(count):
            if frequency == 'monthly':
                year, month = divmod(start.year * 12 + start.month - 1 + offset, 12)
                month += 1
                current = start.replace(year=year, month=month, day=min(start.day, monthrange(year, month)[1]))
            else:
                current = start + timedelta(days=offset * (7 if frequency == 'weekly' else 1))
            dates.append(current.isoformat(timespec='minutes' if current.second == 0 and current.microsecond == 0 else 'auto'))
    except (ValueError, OverflowError):
        raise HTTPException(422, 'Серия выходит за допустимый диапазон дат.') from None
    return dates


def snapshot(event):
    result = {field: getattr(event, field) for field in FIELDS if field != 'files'}
    result['files'] = [file.original_name for file in event.files]
    return result


def revision(db, event, actor_id, action, before=None, after=None):
    before, after = before or {}, after or snapshot(event)
    changes = {key: {'before': before.get(key), 'after': after.get(key)}
               for key in FIELDS if before.get(key) != after.get(key)}
    if action == 'updated' and not changes:
        return
    actor = db.get(User, actor_id) if actor_id is not None else None
    db.add(EventRevision(event_id=event.id, actor_id=actor_id,
                         actor_name=actor.username if actor else 'Система', action=action,
                         changes=json.dumps(changes, ensure_ascii=False)))


def cleanup_written(names):
    root = Path(settings.APP_UPLOAD_FOLDER).resolve()
    for name in names:
        (root / Path(name).name).unlink(missing_ok=True)


def add_uploads(db, event, uploads, written):
    for upload in uploads:
        if upload.filename:
            name = store_upload(upload, event.id)
            written.append(name)
            event.files.append(File(original_name=upload.filename, stored_name=name, file_type=upload.content_type))


def clone_files(event, sources, written):
    root = Path(settings.APP_UPLOAD_FOLDER).resolve()
    for source in sources:
        source_path = (root / Path(source.stored_name).name).resolve()
        if not source_path.is_relative_to(root) or not source_path.is_file():
            raise HTTPException(404, 'Исходный файл не найден.')
        if source_path.stat().st_size > settings.MAX_CONTENT_LENGTH:
            raise HTTPException(413, 'Исходный файл слишком большой.')
        name = f'{event.id}_{secrets.token_hex(16)}{source_path.suffix}'
        written.append(name)
        shutil.copyfile(source_path, root / name)
        event.files.append(File(original_name=source.original_name, stored_name=name, file_type=source.file_type))


def create_events(db, data, actor_id, uploads=(), frequency='none', count=1, source=None, include_files=False):
    check_group(db, actor_id, data.get('group_id'))
    dates = occurrence_dates(data['event_date'], frequency, count)
    title = data['title'].strip()
    if not title:
        raise HTTPException(422, 'Укажите название события.')
    written, events = [], []
    try:
        series = None
        if frequency != 'none':
            series = EventSeries(id=secrets.token_hex(16), user_id=actor_id, frequency=frequency)
            db.add(series)
            db.flush()
        for value in dates:
            event = Event(title=title, description=(data.get('description') or '').strip(), event_date=value,
                          category=data.get('category', 'other'), group_id=data.get('group_id'),
                          user_id=actor_id, series_id=series.id if series else None)
            db.add(event)
            db.flush()
            if not events:
                add_uploads(db, event, uploads, written)
                if source is not None and include_files:
                    clone_files(event, source.files, written)
            else:
                clone_files(event, events[0].files, written)
            revision(db, event, actor_id, 'duplicated' if source is not None else 'created')
            events.append(event)
        db.commit()
        return events
    except Exception:
        db.rollback()
        cleanup_written(written)
        raise


def mutation_targets(db, event, actor_id, scope):
    if event.user_id != actor_id:
        raise HTTPException(403, 'Изменять событие может только автор.')
    if scope not in ('single', 'series'):
        raise HTTPException(422, 'Выберите одно событие или всю серию.')
    if scope == 'single':
        return [event]
    if not event.series_id:
        raise HTTPException(422, 'Событие не входит в серию.')
    targets = db.query(Event).filter(Event.series_id == event.series_id).order_by(Event.event_date, Event.id).all()
    if any(target.user_id != actor_id for target in targets):
        raise HTTPException(403, 'Нельзя изменять чужие события серии.')
    return targets


def update_events(db, event, data, actor_id, scope='single', uploads=()):
    targets = mutation_targets(db, event, actor_id, scope)
    data = dict(data)
    if 'title' in data:
        data['title'] = data['title'].strip()
        if not data['title']:
            raise HTTPException(422, 'Укажите название события.')
    if 'event_date' in data:
        data['event_date'] = normalized_date(data['event_date'])
    if 'group_id' in data and any(target.group_id != data['group_id'] for target in targets):
        check_group(db, actor_id, data['group_id'])
    delta = local_datetime(data['event_date']) - local_datetime(event.event_date) if 'event_date' in data else None
    written = []
    try:
        for target in targets:
            before = snapshot(target)
            for key in ('title', 'description', 'category', 'group_id'):
                if key in data:
                    setattr(target, key, data[key])
            if delta is not None:
                target.event_date = normalized_date((local_datetime(target.event_date) + delta).isoformat())
            if target.id == event.id:
                add_uploads(db, target, uploads, written)
            revision(db, target, actor_id, 'updated', before)
        db.commit()
        return event
    except (ValueError, OverflowError):
        db.rollback()
        cleanup_written(written)
        raise HTTPException(422, 'Дата серии выходит за допустимый диапазон.') from None
    except Exception:
        db.rollback()
        cleanup_written(written)
        raise


def unlink_unused(db, names):
    for name in names:
        if db.query(File.id).filter(File.stored_name == name).first() is None:
            cleanup_written([name])


def delete_events(db, event, actor_id, scope='single'):
    targets = mutation_targets(db, event, actor_id, scope)
    names = {file.stored_name for target in targets for file in target.files}
    series_id = event.series_id
    for target in targets:
        db.delete(target)
    db.flush()
    if series_id and not db.query(Event.id).filter(Event.series_id == series_id).first():
        series = db.get(EventSeries, series_id)
        if series:
            db.delete(series)
    db.commit()
    unlink_unused(db, names)


def remove_file(db, event, record, actor_id):
    before = snapshot(event)
    after = {**before, 'files': [file.original_name for file in event.files if file.id != record.id]}
    name = record.stored_name
    db.delete(record)
    revision(db, event, actor_id, 'file_deleted', before, after)
    db.commit()
    unlink_unused(db, [name])


def history_rows(event):
    from app.services.collaboration import CATEGORIES
    def display(key, value):
        if value is None or value == '':
            return '—'
        if key == 'event_date':
            return format_event_date(value)
        if key == 'category':
            return CATEGORIES.get(value, value)
        if key == 'group_id':
            return f'Группа №{value}' if value else 'Только мне'
        if isinstance(value, list):
            return ', '.join(value) or '—'
        return str(value)
    return [{'actor': row.actor_name, 'action': ACTIONS.get(row.action, row.action),
             'created_at': row.created_at,
             'changes': [{'label': FIELDS[key], 'before': display(key, values['before']),
                          'after': display(key, values['after'])}
                         for key, values in json.loads(row.changes).items() if key in FIELDS]}
            for row in event.revisions]
