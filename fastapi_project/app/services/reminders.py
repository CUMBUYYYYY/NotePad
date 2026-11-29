"""Personal event reminders; absence of a preference inherits the profile."""
from fastapi import HTTPException
from app.db.models import EventReminderPreference, GroupMember, User


REMINDER_OPTIONS = ((15, 'За 15 минут'), (60, 'За час'), (120, 'За 2 часа'),
                    (240, 'За 4 часа'), (1440, 'За сутки'))
PRESET_MINUTES = {minutes for minutes, _ in REMINDER_OPTIONS}


def reminder_slots(mode, primary_minutes, secondary_minutes, profile_minutes):
    if mode == 'off':
        return []
    primary = primary_minutes if mode == 'custom' else profile_minutes
    slots = [('primary', primary)]
    if secondary_minutes is not None:
        slots.append(('secondary', secondary_minutes))
    return [(slot, minutes) for slot, minutes in slots
            if isinstance(minutes, int) and 0 <= minutes <= 43200]


def reminder_context(db, user_id, event):
    user = db.get(User, user_id)
    preference = db.get(EventReminderPreference, (user_id, event.id))
    membership = db.get(GroupMember, (event.group_id, user_id)) if event.group_id else None
    primary = str(preference.primary_minutes) if preference and preference.mode == 'custom' else (
        'off' if preference and preference.mode == 'off' else 'profile')
    secondary = preference.secondary_minutes if preference and preference.mode != 'off' else None
    labels = dict(REMINDER_OPTIONS)
    default_label = labels.get(user.reminder_minutes, f'За {user.reminder_minutes} мин.')
    slots = reminder_slots(preference.mode if preference else 'profile',
                           preference.primary_minutes if preference else None, secondary, user.reminder_minutes)
    summary = 'Не напоминать' if not slots else ' · '.join(dict.fromkeys(labels.get(minutes, f'За {minutes} мин.') for _, minutes in slots))
    return {'reminder_options': REMINDER_OPTIONS, 'my_reminder': primary,
            'my_secondary': secondary, 'reminder_summary': summary,
            'reminder_default_label': default_label, 'reminder_default_minutes': user.reminder_minutes,
            'reminder_connected': bool(user.telegram_chat_id),
            'reminder_has_time': 'T' in event.event_date or ' ' in event.event_date,
            'reminder_group_muted': membership is not None and not membership.notifications_enabled}


def save_reminder(db, user_id, event_id, primary, secondary):
    user = db.get(User, user_id)
    if primary in ('profile', 'off'):
        mode, minutes = primary, None
    else:
        try:
            minutes = int(primary)
        except ValueError:
            raise HTTPException(400, 'Выберите готовый интервал напоминания.') from None
        if minutes not in PRESET_MINUTES:
            raise HTTPException(400, 'Выберите готовый интервал напоминания.')
        mode = 'custom'
    if secondary is not None and secondary not in PRESET_MINUTES:
        raise HTTPException(400, 'Выберите готовый интервал второго напоминания.')
    if mode == 'off':
        secondary = None
    elif secondary == (minutes if mode == 'custom' else user.reminder_minutes):
        raise HTTPException(400, 'Для второго напоминания выберите другой интервал.')
    preference = db.get(EventReminderPreference, (user_id, event_id))
    if mode == 'profile' and secondary is None:
        if preference:
            db.delete(preference)
    else:
        if preference is None:
            preference = EventReminderPreference(user_id=user_id, event_id=event_id)
            db.add(preference)
        preference.mode = mode
        preference.primary_minutes = minutes
        preference.secondary_minutes = secondary
    db.commit()
