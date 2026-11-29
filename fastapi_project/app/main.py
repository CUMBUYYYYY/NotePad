"""FastAPI application entry point for the migrated calendar."""
from calendar import monthrange
from datetime import date, datetime, timedelta
from pathlib import Path
import secrets
import time
from urllib.parse import urlencode
from fastapi import Depends, FastAPI, File as UploadParam, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy.orm import Session
from werkzeug.security import check_password_hash
from app.api.v1.api import api_router
from app.core.config import settings
from app.core.session_activity import SessionActivityMiddleware
from app.db.models import Event, GroupMember, User, File as EventFile
from app.db.session import get_db_session, init_db
from notifications import send_event_reminders
from app.schemas.event import Category
from app.services.event_service import require_event_datetime
from app.services.collaboration import CATEGORIES, visible_events, user_groups, check_group, require_event, create_group, join_group, add_comment
from app.services.user_service import create_user
from app.services.collaboration import leave_group, delete_comment
from app.core.event_time import EVENT_TIMEZONE_LABEL, to_event_timezone, event_today, format_event_date
from app.core.event_time import EVENT_TIMEZONE
from app.services.telegram_service import telegram_profile_context, update_telegram_destination, poll_telegram_updates, shared_bot_token
from app.services.file_service import ALLOWED_UPLOAD_TYPES, store_upload, attachment_response
from app.services.reminders import reminder_context, save_reminder
from app.services.comment_reads import event_comment_counts, unread_comment_ids, mark_comments_read
from app.services.event_workflow import create_events, update_events, delete_events, remove_file, history_rows
from app.services.event_search import filtered_events, visible_authors, SORT_OPTIONS

BASE_DIR = Path(__file__).resolve().parents[1]
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
templates.env.filters['event_local_time'] = to_event_timezone
templates.env.filters['event_date_display'] = format_event_date
app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    docs_url=None if settings.APP_ENV == "production" else "/docs",
    redoc_url=None if settings.APP_ENV == "production" else "/redoc",
    openapi_url=None if settings.APP_ENV == "production" else "/openapi.json",
)
app.add_middleware(SessionActivityMiddleware, timeout_seconds=settings.SESSION_LIFETIME_MINUTES * 60)
app.add_middleware(SessionMiddleware, secret_key=settings.APP_SECRET_KEY, max_age=settings.SESSION_LIFETIME_MINUTES * 60, same_site="lax", https_only=settings.SESSION_COOKIE_SECURE)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
app.include_router(api_router, prefix="/api/v1")
scheduler = BackgroundScheduler()
login_attempts: dict[str, list[float]] = {}
MONTH_NAMES = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"]
WEEK_DAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
HOLIDAYS = {"01-01", "02-23", "03-08", "05-01", "05-09", "06-12", "11-04"}

@app.on_event("startup")
def startup():
    init_db()
    if settings.APP_ENV == "production":
        if len(settings.APP_SECRET_KEY) < 32 or settings.APP_SECRET_KEY.lower().startswith(("dev-", "replace", "change")):
            raise RuntimeError("APP_SECRET_KEY must be a long random value in production")
        if not settings.APP_PASSWORD_HASH:
            raise RuntimeError("APP_PASSWORD_HASH must be configured in production")
        if not settings.SESSION_COOKIE_SECURE:
            raise RuntimeError("SESSION_COOKIE_SECURE must be enabled in production")
    start_notification_scheduler()

def start_notification_scheduler() -> None:
    scheduler.add_job(send_event_reminders, 'interval', seconds=30, id='event_reminders', replace_existing=True, coalesce=True, max_instances=1, next_run_time=datetime.now(EVENT_TIMEZONE), kwargs={'db_path': settings.APP_DATABASE_PATH})
    if shared_bot_token():
        scheduler.add_job(poll_telegram_updates, 'interval', seconds=5, id='telegram_bot_updates', replace_existing=True, coalesce=True, max_instances=1, next_run_time=datetime.now(EVENT_TIMEZONE))
    if not scheduler.running:
        scheduler.start()

@app.on_event('shutdown')
def stop_notification_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)


def db_dep(): yield from get_db_session()
def ctx(request: Request, **values):
    csrf_token = request.session.get("csrf_token")
    if not csrf_token:
        csrf_token = secrets.token_urlsafe(32)
        request.session["csrf_token"] = csrf_token
    values.update(request=request, session=request.session, csrf_token=csrf_token, categories=CATEGORIES, event_timezone_label=EVENT_TIMEZONE_LABEL)
    return values
def guard(request: Request): return None if request.session.get("logged_in") and request.session.get('user_id') else RedirectResponse("/login", status_code=303)
def safe_return_to(value: str | None) -> str:
    return value if value and value.startswith("/") and not value.startswith("//") else "/"


def event_url(event_id: int, return_to: str = '', fragment: str = '') -> str:
    destination = f'/event/{event_id}'
    if return_to:
        destination += '?' + urlencode({'return_to': safe_return_to(return_to)})
    return destination + (f'#{fragment}' if fragment else '')


def comments_url(event_id: int, return_to: str = '') -> str:
    destination = f'/event/{event_id}/comments'
    if return_to:
        destination += '?' + urlencode({'return_to': safe_return_to(return_to)})
    return destination + '#comments'
def verify_csrf(request: Request, token: str) -> None:
    if not token or not secrets.compare_digest(token, request.session.get("csrf_token", "")):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")


def require_admin(request: Request, db: Session) -> None:
    user = db.get(User, request.session['user_id'])
    if user is None or user.username != 'admin':
        raise HTTPException(status_code=403, detail='Доступ только для администратора')


def admin_users_response(request: Request, db: Session, error: str | None = None, username: str = '', status_code: int = 200):
    users = db.query(User.id, User.username, User.avatar).order_by(User.id).all()
    return templates.TemplateResponse(
        request=request,
        name='admin_users.html',
        context=ctx(request, users=users, error=error, username=username, success=request.session.pop('admin_message', None)),
        status_code=status_code,
    )


@app.get('/admin')
def admin_page(request: Request, db: Session = Depends(db_dep)):
    if response := guard(request): return response
    require_admin(request, db)
    return RedirectResponse('/admin/users', status_code=303)


@app.get('/admin/users', response_class=HTMLResponse)
def admin_users_page(request: Request, db: Session = Depends(db_dep)):
    if response := guard(request): return response
    require_admin(request, db)
    return admin_users_response(request, db)


@app.post('/admin/users', response_class=HTMLResponse)
def admin_create_user(
    request: Request,
    username: str = Form(''),
    password: str = Form(''),
    confirm_password: str = Form(''),
    csrf_token: str = Form(...),
    db: Session = Depends(db_dep),
):
    if response := guard(request): return response
    require_admin(request, db)
    verify_csrf(request, csrf_token)
    try:
        user = create_user(db, username, password, confirm_password)
    except ValueError as exc:
        return admin_users_response(request, db, error=str(exc), username=username.strip(), status_code=400)
    request.session['admin_message'] = f'Пользователь «{user.username}» создан. Теперь он может войти на сайт.'
    return RedirectResponse('/admin/users', status_code=303)

def save_upload(upload: UploadFile, event_id: int | None = None, images_only: bool = False) -> str:
    return store_upload(upload, event_id, images_only)

def event_display_labels(db: Session, user_id: int) -> dict[int, str]:
    rows = visible_events(db, user_id).with_entities(Event.id, Event.title).order_by(Event.event_date, Event.id).all()
    counters: dict[str, int] = {}
    labels: dict[int, str] = {}
    for event_id, title in rows:
        key = " ".join((title or "").split()).casefold()
        counters[key] = counters.get(key, 0) + 1
        labels[event_id] = f"{title} — {counters[key]}"
    return labels

def apply_event_labels(events, labels: dict[int, str]):
    for event in events:
        event.display_title = labels.get(event.id, event.title)
    return events


def month_grid(db: Session, year: int, month: int, labels: dict[int, str], user_id: int, events: list[Event] | None = None):
    start, end = f"{year:04d}-{month:02d}-01", f"{year:04d}-{month:02d}-{monthrange(year, month)[1]:02d}"
    next_day = (date.fromisoformat(end) + timedelta(days=1)).isoformat()
    if events is None:
        events = visible_events(db, user_id).filter(Event.event_date >= start, Event.event_date < next_day).order_by(Event.event_date, Event.id).all()
    apply_event_labels(events, labels)
    grouped = {}
    for event in events: grouped.setdefault(event.event_date[:10], []).append(event)
    first, total = date(year, month, 1).weekday(), monthrange(year, month)[1]
    days = [{"day": "", "is_current_month": False, "events": [], "date": "", "is_weekend": False, "is_holiday": False, "is_planned": False} for _ in range(first)]
    for number in range(1, total + 1):
        current = date(year, month, number); key = current.isoformat(); items = grouped.get(key, [])
        days.append({"day": number, "is_current_month": True, "events": items, "date": key, "events": items, "is_weekend": current.weekday() >= 5, "is_holiday": key[5:] in HOLIDAYS, "is_planned": bool(items)})
    return [days[i:i + 7] for i in range(0, len(days), 7)]

def shift_month(year: int, month: int, delta: int):
    index = year * 12 + month - 1 + delta; return divmod(index, 12)[0], divmod(index, 12)[1] + 1

def normalize_period(from_year: int | None, from_month: int | None, to_year: int | None, to_month: int | None):
    today = event_today()
    default_year, default_month = (today.year, 10) if today.month >= 10 else (today.year - 1, 10)
    start_year, start_month = from_year or default_year, from_month or default_month
    end_year, end_month = to_year, to_month
    if end_year is None or end_month is None: end_year, end_month = shift_month(start_year, start_month, 11)
    start_index, end_index = start_year * 12 + start_month - 1, end_year * 12 + end_month - 1
    if start_index > end_index: start_index, end_index = end_index, start_index
    start_year, start_month = divmod(start_index, 12)[0], divmod(start_index, 12)[1] + 1
    end_year, end_month = divmod(end_index, 12)[0], divmod(end_index, 12)[1] + 1
    return start_year, start_month, end_year, end_month

@app.get("/health")
def health_check(): return {"status": "healthy"}


@app.get('/favicon.ico', include_in_schema=False)
def favicon():
    return FileResponse(BASE_DIR / 'static' / 'favicon.ico', media_type='image/vnd.microsoft.icon')

@app.middleware("http")
async def security_headers(request: Request, call_next):
    client_ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    if request.url.path == "/login" and request.method == "POST":
        recent = [stamp for stamp in login_attempts.get(client_ip, []) if now - stamp < 300]
        if len(recent) >= 5:
            return HTMLResponse("Too many login attempts", status_code=429)
    response = await call_next(request)
    if request.url.path == "/login" and request.method == "POST":
        if response.status_code == 401:
            login_attempts[client_ip] = [stamp for stamp in login_attempts.get(client_ip, []) if now - stamp < 300] + [now]
        elif response.status_code in {302, 303}:
            login_attempts.pop(client_ip, None)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    if settings.APP_ENV == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request): return templates.TemplateResponse(request=request, name="login.html", context=ctx(request, error=None))

@app.post("/login")
def login(request: Request, username: str = Form(""), password: str = Form(""), db: Session = Depends(db_dep)):
    user = db.query(User).filter(User.username == username.strip()).first()
    if not user or not check_password_hash(user.password_hash, password): return templates.TemplateResponse(request=request, name="login.html", context=ctx(request, error="Неверный логин или пароль."), status_code=401)
    request.session.clear(); request.session.update(logged_in=True, user_id=user.id, username=user.username, avatar=user.avatar or "")
    return RedirectResponse("/", status_code=303)

@app.get("/logout")
def logout(request: Request): request.session.clear(); return RedirectResponse("/login", status_code=303)

@app.get("/", name="index", response_class=HTMLResponse)
@app.get("/summary", response_class=HTMLResponse)
def summary(request: Request, year: int | None = None, month: int | None = None, from_year: int | None = None, from_month: int | None = None, to_year: int | None = None, to_month: int | None = None, db: Session = Depends(db_dep)):
    if response := guard(request): return response
    today = event_today()
    if from_year is None and from_month is None and to_year is None and to_month is None:
        from_year, from_month = year, month
    start_year, start_month, end_year, end_month = normalize_period(from_year, from_month, to_year, to_month)
    if not 1 <= start_year <= end_year <= 9998 or (end_year - start_year) * 12 + end_month - start_month >= 120:
        raise HTTPException(status_code=422, detail='Выберите период не более 120 месяцев с корректными годами.')
    labels = event_display_labels(db, request.session['user_id'])
    after_year, after_month = shift_month(end_year, end_month, 1)
    all_events = apply_event_labels(visible_events(db, request.session['user_id']).filter(
        Event.event_date >= f'{start_year:04d}-{start_month:02d}-01',
        Event.event_date < f'{after_year:04d}-{after_month:02d}-01').order_by(Event.event_date, Event.id).all(), labels)
    events_by_month = {}
    for item in all_events:
        events_by_month.setdefault(item.event_date[:7], []).append(item)
    months = []
    offset = 0
    while True:
        current_year, current_month = shift_month(start_year, start_month, offset)
        events = events_by_month.get(f'{current_year:04d}-{current_month:02d}', [])
        months.append({"year": current_year, "month": current_month, "name": MONTH_NAMES[current_month - 1], "weeks": month_grid(db, current_year, current_month, labels, request.session['user_id'], events=events), "events": events})
        if current_year == end_year and current_month == end_month: break
        offset += 1
    prev_year, prev_month = shift_month(start_year, start_month, -12); next_year, next_month = shift_month(start_year, start_month, 12)
    comment_counts = event_comment_counts(db, [event for item in months for event in item['events']], request.session['user_id'])
    return templates.TemplateResponse(request=request, name="summary.html", context=ctx(request, months=months, today=today, start_year=start_year, start_month=start_month, end_year=end_year, end_month=end_month, prev_year=prev_year, prev_month=prev_month, next_year=next_year, next_month=next_month, month_names=MONTH_NAMES, available_years=list(range(today.year - 6, today.year + 7)), comment_counts=comment_counts))

@app.get("/calendar", response_class=HTMLResponse)
@app.get("/calendar/{year}/{month}", response_class=HTMLResponse)
def calendar_page(request: Request, year: int | None = None, month: int | None = None, category: str = '', group: str = '', db: Session = Depends(db_dep)):
    if response := guard(request): return response
    today = event_today()
    year = today.year if year is None else year
    month = today.month if month is None else month
    if not 1 <= year <= 9998 or not 1 <= month <= 12:
        raise HTTPException(status_code=422, detail='Некорректный год или месяц')
    if category and category not in CATEGORIES:
        raise HTTPException(status_code=422, detail='Неизвестная категория')
    user_id = request.session['user_id']
    group_id = None
    if group and group != 'personal':
        try:
            group_id = int(group)
        except ValueError:
            raise HTTPException(status_code=422, detail='Некорректная группа') from None
        check_group(db, user_id, group_id)
    next_year, next_month = shift_month(year, month, 1)
    prev_year, prev_month = shift_month(year, month, -1)
    query = visible_events(db, user_id).filter(
        Event.event_date >= f'{year:04d}-{month:02d}-01',
        Event.event_date < f'{next_year:04d}-{next_month:02d}-01',
    )
    total_count = query.count()
    if category:
        query = query.filter(Event.category == category)
    if group == 'personal':
        query = query.filter(Event.group_id.is_(None))
    elif group_id is not None:
        query = query.filter(Event.group_id == group_id)
    labels = event_display_labels(db, request.session['user_id'])
    month_events = apply_event_labels(query.order_by(Event.event_date, Event.id).all(), labels)
    filters = {key: value for key, value in {'category': category, 'group': group}.items() if value}
    filter_query = '?' + urlencode(filters) if filters else ''
    return templates.TemplateResponse(request=request, name='calendar.html', context=ctx(
        request, year=year, month=month, month_name=MONTH_NAMES[month - 1],
        weeks=month_grid(db, year, month, labels, user_id, events=month_events), week_days=WEEK_DAYS,
        prev_month=prev_month, prev_year=prev_year, next_month=next_month, next_year=next_year,
        today=today, month_events=month_events, total_count=total_count,
        comment_counts=event_comment_counts(db, month_events, user_id),
        selected_category=category, selected_group=group, groups=user_groups(db, user_id),
        filter_query=filter_query, month_url=f'/calendar/{year}/{month}{filter_query}',
    ))

@app.get("/events", response_class=HTMLResponse)
def events_page(request: Request, q: str = '', category: str = '', group: str = '', author_id: str = '', date_from: str = '', date_to: str = '', period: str = '', unread: bool = False, sort: str = 'date_asc', db: Session = Depends(db_dep)):
    if response := guard(request): return response
    try:
        author = int(author_id) if author_id else None
    except ValueError:
        raise HTTPException(422, 'Некорректный автор.') from None
    filters = dict(q=q, category=category, group=group, author_id=author, date_from=date_from, date_to=date_to, period=period, unread=unread, sort=sort)
    events = apply_event_labels(filtered_events(db, request.session['user_id'], **filters).all(), event_display_labels(db, request.session['user_id']))
    source_url = request.url.path + ('?' + request.url.query if request.url.query else '')
    return templates.TemplateResponse(request=request, name="events_list.html", context=ctx(request, events=events, filters=filters, groups=user_groups(db, request.session['user_id']), authors=visible_authors(db, request.session['user_id']), sort_options=SORT_OPTIONS, source_url=source_url, comment_counts=event_comment_counts(db, events, request.session['user_id'])))

@app.get("/events/create", response_class=HTMLResponse)
def create_page(request: Request, db: Session = Depends(db_dep)):
    response = guard(request); return response or templates.TemplateResponse(request=request, name="create_event.html", context=ctx(request, groups=user_groups(db, request.session['user_id'])))

@app.post("/add_event")
def add_event(request: Request, title: str = Form(...), description: str = Form(""), event_date: str = Form(...), csrf_token: str = Form(...), category: Category = Form(...), group_id: int | None = Form(None), event_time: str | None = Form(None), repeat: str = Form('none'), repeat_count: int = Form(10), files: list[UploadFile] = UploadParam(default=[]), db: Session = Depends(db_dep)):
    if response := guard(request): return response
    verify_csrf(request, csrf_token)
    check_group(db, request.session['user_id'], group_id)
    event_date = require_event_datetime(f'{event_date}T{event_time}' if event_time is not None else event_date)
    create_events(db, dict(title=title, description=description, event_date=event_date, category=category, group_id=group_id), request.session['user_id'], files, repeat, repeat_count)
    return RedirectResponse("/", status_code=303)

@app.get("/day/{date_str}", response_class=HTMLResponse)
def day_detail(request: Request, date_str: str, db: Session = Depends(db_dep)):
    if response := guard(request): return response
    events = apply_event_labels(visible_events(db, request.session['user_id']).filter(Event.event_date.like(date_str + "%")).order_by(Event.event_date, Event.id).all(), event_display_labels(db, request.session['user_id']))
    comment_counts = event_comment_counts(db, events, request.session['user_id'])
    return templates.TemplateResponse(request=request, name="day.html", context=ctx(request, current_date=date.fromisoformat(date_str), groups=user_groups(db, request.session['user_id']), events=events, comment_counts=comment_counts))

@app.get("/event/{event_id}", response_class=HTMLResponse)
def event_detail(request: Request, event_id: int, db: Session = Depends(db_dep)):
    if response := guard(request): return response
    event = require_event(db, event_id, request.session['user_id'])
    apply_event_labels([event], event_display_labels(db, request.session['user_id']))
    return_to = safe_return_to(request.query_params.get('return_to')) if request.query_params.get('return_to') else f'/calendar/{event.event_date[:4]}/{int(event.event_date[5:7])}'
    counts = event_comment_counts(db, [event], request.session['user_id'])
    can_edit = event.user_id == request.session['user_id']
    return templates.TemplateResponse(request=request, name="event_detail.html", context=ctx(request, event=event, files=event.files, comment_count=counts.get(event.id, 0), groups=user_groups(db, request.session['user_id']), return_to=return_to, can_edit=can_edit, history=history_rows(event) if can_edit else [], event_date_label=format_event_date(event.event_date), success=request.session.pop('event_message', None), **reminder_context(db, request.session['user_id'], event)))


@app.get('/event/{event_id}/comments', response_class=HTMLResponse)
def event_comments(request: Request, event_id: int, db: Session = Depends(db_dep)):
    if response := guard(request): return response
    event = require_event(db, event_id, request.session['user_id'])
    apply_event_labels([event], event_display_labels(db, request.session['user_id']))
    comments = list(event.comments)
    unread_ids = unread_comment_ids(db, comments, request.session['user_id'])
    response = templates.TemplateResponse(request=request, name='event_comments.html', context=ctx(request, event=event, comments=comments, unread_comment_ids=unread_ids, return_to=safe_return_to(request.query_params.get('return_to'))))
    mark_comments_read(db, unread_ids, request.session['user_id'])
    return response


@app.post('/event/{event_id}/reminders')
def update_event_reminders(request: Request, event_id: int, primary: str = Form(...), secondary: int | None = Form(None), csrf_token: str = Form(...), return_to: str = Form(''), db: Session = Depends(db_dep)):
    if response := guard(request): return response
    verify_csrf(request, csrf_token)
    require_event(db, event_id, request.session['user_id'])
    save_reminder(db, request.session['user_id'], event_id, primary, secondary)
    request.session['reminder_message'] = 'Моё напоминание сохранено.'
    return RedirectResponse(event_url(event_id, return_to, 'my-reminder'), status_code=303)

@app.get("/uploads/{filename}")
def uploaded_file(filename: str, request: Request, db: Session = Depends(db_dep)):
    if response := guard(request): return response
    record = db.query(EventFile).filter_by(stored_name=filename).first()
    if record is None: raise HTTPException(status_code=404, detail='File not found')
    require_event(db, record.event_id, request.session['user_id'])
    return attachment_response(Path(settings.APP_UPLOAD_FOLDER), filename, record.original_name)

@app.get("/avatars/{filename}")
def uploaded_avatar(filename: str, request: Request):
    if response := guard(request): return response
    return attachment_response(Path(settings.APP_UPLOAD_FOLDER) / 'avatars', filename, filename)

@app.get("/profile", response_class=HTMLResponse)
def profile_page(request: Request, return_to: str | None = None, db: Session = Depends(db_dep)):
    if response := guard(request): return response
    return_to = safe_return_to(return_to)
    user = db.get(User, request.session.get("user_id"))
    return templates.TemplateResponse(request=request, name="profile.html", context=ctx(request, username=user.username, avatar=user.avatar or "", return_to=return_to, **telegram_profile_context(user), error=None, success=request.session.pop("profile_message", None), form_data={"password": "", "confirm_password": ""}))

@app.post("/profile")
def profile_update(request: Request, password: str = Form(""), confirm_password: str = Form(""), return_to: str = Form("/"), csrf_token: str = Form(...), telegram_chat_id: str = Form(""), reminder_minutes: int | None = Form(None), disconnect_telegram: bool = Form(False), avatar: UploadFile | None = UploadParam(default=None), db: Session = Depends(db_dep)):
    if response := guard(request): return response
    verify_csrf(request, csrf_token)
    return_to = safe_return_to(return_to)
    user = db.get(User, request.session.get("user_id"))
    if password and (len(password) < 6 or password != confirm_password):
        message = "Пароль должен быть не короче 6 символов и совпадать с подтверждением."
        return templates.TemplateResponse(request=request, name="profile.html", context=ctx(request, username=user.username, avatar=user.avatar or "", return_to=return_to, **telegram_profile_context(user), error=message, success=None, form_data={"password": "", "confirm_password": ""}), status_code=400)
    try:
        if reminder_minutes is not None and not 0 <= reminder_minutes <= 43200:
            raise ValueError('Время напоминания: от 0 до 43200 минут (30 суток).')
        update_telegram_destination(db, user, telegram_chat_id, disconnect_telegram)
        if reminder_minutes is not None:
            user.reminder_minutes = reminder_minutes
    except ValueError as exc:
        return templates.TemplateResponse(request=request, name='profile.html', context=ctx(request, username=user.username, avatar=user.avatar or '', return_to=return_to, **telegram_profile_context(user), error=str(exc), success=None, form_data={}), status_code=400)
    if password: user.password_hash = __import__("werkzeug.security", fromlist=["generate_password_hash"]).generate_password_hash(password)
    if avatar and avatar.filename:
        if (avatar.content_type or "").lower() not in {item for item in ALLOWED_UPLOAD_TYPES if item.startswith("image/")}:
            raise HTTPException(status_code=415, detail="Unsupported avatar type")
        avatar_dir = Path(settings.APP_UPLOAD_FOLDER) / "avatars"; avatar_dir.mkdir(parents=True, exist_ok=True)
        avatar_data = avatar.file.read(settings.MAX_CONTENT_LENGTH + 1)
        if len(avatar_data) > settings.MAX_CONTENT_LENGTH: raise HTTPException(status_code=413, detail="Avatar is too large")
        extension = {'image/jpeg': '.jpg', 'image/png': '.png', 'image/gif': '.gif', 'image/webp': '.webp'}[avatar.content_type.lower()]
        avatar_name = f'avatar_{user.id}_{secrets.token_hex(12)}{extension}'
        (avatar_dir / avatar_name).write_bytes(avatar_data)
        user.avatar = avatar_name
        request.session['avatar'] = avatar_name
    db.commit(); request.session["profile_message"] = "Профиль обновлён."; return RedirectResponse(f"/profile?return_to={return_to}", status_code=303)

@app.get("/event/{event_id}/edit", response_class=HTMLResponse)
def edit_page(request: Request, event_id: int, db: Session = Depends(db_dep)):
    if response := guard(request): return response
    require_event(db, event_id, request.session['user_id'], edit=True)
    return RedirectResponse(event_url(event_id, request.query_params.get('return_to', ''), 'event-settings'), status_code=303)

@app.post("/event/{event_id}/edit")
def edit_event(request: Request, event_id: int, title: str = Form(...), description: str = Form(""), event_date: str = Form(...), csrf_token: str = Form(...), category: Category = Form(...), group_id: str = Form('unchanged'), scope: str = Form('single'), return_to: str = Form(''), files: list[UploadFile] = UploadParam(default=[]), db: Session = Depends(db_dep)):
    if response := guard(request): return response
    verify_csrf(request, csrf_token)
    event = require_event(db, event_id, request.session['user_id'], edit=True)
    event_date = require_event_datetime(event_date)
    changes = dict(title=title, description=description, event_date=event_date, category=category)
    if group_id != 'unchanged':
        if group_id == 'personal':
            target_group_id = None
        else:
            try:
                target_group_id = int(group_id)
            except ValueError:
                raise HTTPException(status_code=422, detail='Некорректная группа') from None
            if target_group_id != event.group_id:
                check_group(db, request.session['user_id'], target_group_id)
        changes['group_id'] = target_group_id
    update_events(db, event, changes, request.session['user_id'], scope, files)
    request.session['event_message'] = 'Изменения события сохранены.'
    return RedirectResponse(event_url(event_id, return_to), status_code=303)

@app.post("/event/{event_id}/files/{file_id}/delete")
def delete_event_file(request: Request, event_id: int, file_id: int, csrf_token: str = Form(...), return_to: str = Form(''), db: Session = Depends(db_dep)):
    if response := guard(request): return response
    verify_csrf(request, csrf_token)
    event = require_event(db, event_id, request.session['user_id'], edit=True)
    record = db.query(EventFile).filter_by(id=file_id, event_id=event_id).first()
    if record:
        remove_file(db, event, record, request.session['user_id'])
    return RedirectResponse(event_url(event_id, return_to, 'event-files'), status_code=303)

@app.post("/delete_event/{event_id}")
def delete_event(event_id: int, request: Request, csrf_token: str = Form(...), return_to: str = Form('/'), scope: str = Form('single'), db: Session = Depends(db_dep)):
    if response := guard(request): return response
    verify_csrf(request, csrf_token)
    event = require_event(db, event_id, request.session['user_id'], edit=True)
    delete_events(db, event, request.session['user_id'], scope)
    return RedirectResponse(safe_return_to(return_to), status_code=303)


@app.post('/event/{event_id}/duplicate')
def duplicate_event(request: Request, event_id: int, event_date: str = Form(...), title: str = Form(''), group_id: int | None = Form(None), include_files: bool = Form(False), csrf_token: str = Form(...), db: Session = Depends(db_dep)):
    if response := guard(request): return response
    verify_csrf(request, csrf_token)
    source = require_event(db, event_id, request.session['user_id'])
    copied = create_events(db, dict(title=title.strip() or source.title + ' (копия)', description=source.description, event_date=event_date, category=source.category, group_id=group_id), request.session['user_id'], source=source, include_files=include_files)[0]
    request.session['event_message'] = 'Копия события создана.'
    return RedirectResponse(event_url(copied.id, '/events', 'event-settings'), status_code=303)

@app.get('/groups', response_class=HTMLResponse)
def groups_page(request: Request, db: Session = Depends(db_dep)):
    if response := guard(request): return response
    return templates.TemplateResponse(request=request, name='groups.html', context=ctx(request, groups=user_groups(db, request.session['user_id']), error=None, success=request.session.pop('group_message', None)))

@app.post('/groups/create')
def group_create(request: Request, name: str = Form(...), csrf_token: str = Form(...), db: Session = Depends(db_dep)):
    if response := guard(request): return response
    verify_csrf(request, csrf_token)
    create_group(db, request.session['user_id'], name)
    return RedirectResponse('/groups', status_code=303)

@app.post('/groups/join')
def group_join(request: Request, invite_code: str = Form(...), csrf_token: str = Form(...), db: Session = Depends(db_dep)):
    if response := guard(request): return response
    verify_csrf(request, csrf_token)
    try:
        join_group(db, request.session['user_id'], invite_code)
    except HTTPException as exc:
        return templates.TemplateResponse(request=request, name='groups.html', context=ctx(request, groups=user_groups(db, request.session['user_id']), error=exc.detail), status_code=exc.status_code)
    return RedirectResponse('/groups', status_code=303)

@app.post('/groups/{group_id}/leave')
def group_leave(request: Request, group_id: int, csrf_token: str = Form(...), db: Session = Depends(db_dep)):
    if response := guard(request): return response
    verify_csrf(request, csrf_token)
    name = leave_group(db, request.session['user_id'], group_id)
    request.session['group_message'] = f'Вы покинули группу «{name}».'
    return RedirectResponse('/groups', status_code=303)


@app.post('/groups/{group_id}/notifications')
def group_notifications(request: Request, group_id: int, enabled: bool = Form(...), csrf_token: str = Form(...), db: Session = Depends(db_dep)):
    if response := guard(request): return response
    verify_csrf(request, csrf_token)
    member = db.get(GroupMember, (group_id, request.session['user_id']))
    if member is None:
        raise HTTPException(status_code=403, detail='Вы не состоите в этой группе')
    member.notifications_enabled = enabled
    db.commit()
    request.session['group_message'] = 'Мои уведомления группы включены.' if enabled else 'Мои уведомления группы отключены.'
    return RedirectResponse(f'/groups#group-{group_id}', status_code=303)


@app.post('/event/{event_id}/comments')
def comment_create(request: Request, event_id: int, body: str = Form(...), csrf_token: str = Form(...), return_to: str = Form(''), db: Session = Depends(db_dep)):
    if response := guard(request): return response
    verify_csrf(request, csrf_token)
    add_comment(db, request.session['user_id'], event_id, body)
    return RedirectResponse(comments_url(event_id, return_to), status_code=303)


@app.post('/event/{event_id}/comments/{comment_id}/delete')
def comment_delete(request: Request, event_id: int, comment_id: int, csrf_token: str = Form(...), return_to: str = Form(''), db: Session = Depends(db_dep)):
    if response := guard(request): return response
    verify_csrf(request, csrf_token)
    delete_comment(db, request.session['user_id'], event_id, comment_id)
    return RedirectResponse(comments_url(event_id, return_to), status_code=303)
