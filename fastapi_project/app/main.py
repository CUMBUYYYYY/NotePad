"""FastAPI application entry point for the migrated calendar."""
from calendar import monthrange
from datetime import date
from pathlib import Path
import secrets
import time
from fastapi import Depends, FastAPI, File as UploadParam, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy.orm import Session
from werkzeug.security import check_password_hash
from dotenv import dotenv_values, set_key
from app.api.v1.api import api_router
from app.core.config import settings
from app.db.models import Event, User, File as EventFile
from app.db.session import get_db_session, init_db
from notifications import send_daily_notifications

BASE_DIR = Path(__file__).resolve().parents[1]
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    docs_url=None if settings.APP_ENV == "production" else "/docs",
    redoc_url=None if settings.APP_ENV == "production" else "/redoc",
    openapi_url=None if settings.APP_ENV == "production" else "/openapi.json",
)
app.add_middleware(SessionMiddleware, secret_key=settings.APP_SECRET_KEY, max_age=settings.SESSION_LIFETIME_MINUTES * 60, same_site="lax", https_only=settings.SESSION_COOKIE_SECURE)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
app.include_router(api_router, prefix="/api/v1")
scheduler = BackgroundScheduler()
login_attempts: dict[str, list[float]] = {}
ALLOWED_UPLOAD_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp", "application/pdf", "text/plain"}
ENV_FILE = BASE_DIR.parent / ".env"
MONTH_NAMES = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"]
WEEK_DAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
HOLIDAYS = {"01-01", "02-23", "03-08", "05-01", "05-09", "06-12", "11-04"}

@app.on_event("startup")
def startup():
    init_db()
    reload_telegram_settings()
    if settings.APP_ENV == "production":
        if len(settings.APP_SECRET_KEY) < 32 or settings.APP_SECRET_KEY.lower().startswith(("dev-", "replace", "change")):
            raise RuntimeError("APP_SECRET_KEY must be a long random value in production")
        if not settings.APP_PASSWORD_HASH:
            raise RuntimeError("APP_PASSWORD_HASH must be configured in production")
        if not settings.SESSION_COOKIE_SECURE:
            raise RuntimeError("SESSION_COOKIE_SECURE must be enabled in production")
    start_notification_scheduler()

def start_notification_scheduler() -> None:
    if not settings.TELEGRAM_BOT_TOKEN or not settings.TELEGRAM_CHAT_ID:
        return
    hour, minute = (int(value) for value in settings.NOTIFICATION_TIME.split(":", 1))
    scheduler.add_job(send_daily_notifications, "cron", hour=hour, minute=minute, id="daily_event_notifications", replace_existing=True, kwargs={"db_path": settings.APP_DATABASE_PATH, "token": settings.TELEGRAM_BOT_TOKEN, "chat_id": settings.TELEGRAM_CHAT_ID})
    if not scheduler.running:
        scheduler.start()

def stop_notification_scheduler() -> None:
    if scheduler.running:
        try:
            scheduler.remove_job("daily_event_notifications")
        except Exception:
            pass

def reload_telegram_settings() -> None:
    values = dotenv_values(ENV_FILE)
    settings.TELEGRAM_BOT_TOKEN = (values.get("TELEGRAM_BOT_TOKEN") or "").strip() or None
    settings.TELEGRAM_CHAT_ID = (values.get("TELEGRAM_CHAT_ID") or "").strip() or None

def db_dep(): yield from get_db_session()
def ctx(request: Request, **values):
    csrf_token = request.session.get("csrf_token")
    if not csrf_token:
        csrf_token = secrets.token_urlsafe(32)
        request.session["csrf_token"] = csrf_token
    values.update(request=request, session=request.session, csrf_token=csrf_token)
    return values
def guard(request: Request): return None if request.session.get("logged_in") else RedirectResponse("/login", status_code=303)
def safe_return_to(value: str | None) -> str:
    return value if value and value.startswith("/") and not value.startswith("//") else "/"
def verify_csrf(request: Request, token: str) -> None:
    if not token or not secrets.compare_digest(token, request.session.get("csrf_token", "")):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

def save_upload(upload: UploadFile, event_id: int | None = None, images_only: bool = False) -> str:
    content_type = (upload.content_type or "").lower()
    allowed_types = {item for item in ALLOWED_UPLOAD_TYPES if not images_only or item.startswith("image/")}
    if content_type not in allowed_types:
        raise HTTPException(status_code=415, detail="Unsupported file type")
    safe_name = Path(upload.filename or "file").name
    stored = f"{event_id or 'upload'}_{date.today().strftime('%Y%m%d')}_{abs(hash(safe_name))}{Path(safe_name).suffix}"
    path = Path(settings.APP_UPLOAD_FOLDER) / stored
    path.parent.mkdir(parents=True, exist_ok=True)
    data = upload.file.read(settings.MAX_CONTENT_LENGTH + 1)
    if len(data) > settings.MAX_CONTENT_LENGTH:
        raise HTTPException(status_code=413, detail="File is too large")
    path.write_bytes(data)
    return stored

def month_grid(db: Session, year: int, month: int):
    start, end = f"{year:04d}-{month:02d}-01", f"{year:04d}-{month:02d}-{monthrange(year, month)[1]:02d}"
    events = db.query(Event).filter(Event.event_date >= start, Event.event_date <= end).order_by(Event.event_date, Event.id).all()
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
    today = date.today()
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
    today = date.today()
    if from_year is None and from_month is None and to_year is None and to_month is None:
        from_year, from_month = year, month
    start_year, start_month, end_year, end_month = normalize_period(from_year, from_month, to_year, to_month)
    months = []
    offset = 0
    while True:
        current_year, current_month = shift_month(start_year, start_month, offset)
        events = db.query(Event).filter(Event.event_date.like(f"{current_year:04d}-{current_month:02d}-%")).order_by(Event.event_date).all()
        months.append({"year": current_year, "month": current_month, "name": MONTH_NAMES[current_month - 1], "weeks": month_grid(db, current_year, current_month), "events": events})
        if current_year == end_year and current_month == end_month: break
        offset += 1
    prev_year, prev_month = shift_month(start_year, start_month, -12); next_year, next_month = shift_month(start_year, start_month, 12)
    return templates.TemplateResponse(request=request, name="summary.html", context=ctx(request, months=months, today=today, start_year=start_year, start_month=start_month, end_year=end_year, end_month=end_month, prev_year=prev_year, prev_month=prev_month, next_year=next_year, next_month=next_month, month_names=MONTH_NAMES, available_years=list(range(today.year - 6, today.year + 7))))

@app.get("/calendar", response_class=HTMLResponse)
@app.get("/calendar/{year}/{month}", response_class=HTMLResponse)
def calendar_page(request: Request, year: int | None = None, month: int | None = None, db: Session = Depends(db_dep)):
    if response := guard(request): return response
    today = date.today(); year = year or today.year; month = month or today.month
    upcoming = db.query(Event).filter(Event.event_date >= today.isoformat()).order_by(Event.event_date, Event.id).limit(6).all()
    return templates.TemplateResponse(request=request, name="calendar.html", context=ctx(request, year=year, month=month, month_name=MONTH_NAMES[month - 1], weeks=month_grid(db, year, month), week_days=WEEK_DAYS, prev_month=12 if month == 1 else month - 1, prev_year=year - 1 if month == 1 else year, next_month=1 if month == 12 else month + 1, next_year=year + 1 if month == 12 else year, upcoming=upcoming, today=today))

@app.get("/events", response_class=HTMLResponse)
def events_page(request: Request, db: Session = Depends(db_dep)):
    if response := guard(request): return response
    return templates.TemplateResponse(request=request, name="events_list.html", context=ctx(request, events=db.query(Event).order_by(Event.event_date).all()))

@app.get("/events/create", response_class=HTMLResponse)
def create_page(request: Request):
    response = guard(request); return response or templates.TemplateResponse(request=request, name="create_event.html", context=ctx(request))

@app.post("/add_event")
def add_event(request: Request, title: str = Form(...), description: str = Form(""), event_date: str = Form(...), csrf_token: str = Form(...), files: list[UploadFile] = UploadParam(default=[]), db: Session = Depends(db_dep)):
    if response := guard(request): return response
    verify_csrf(request, csrf_token)
    event = Event(title=title.strip(), description=description.strip(), event_date=event_date, user_id=request.session.get("user_id")); db.add(event); db.commit(); db.refresh(event)
    for upload in files:
        if upload.filename:
            db.add(EventFile(event_id=event.id, original_name=upload.filename, stored_name=save_upload(upload, event.id), file_type=upload.content_type))
    db.commit()
    return RedirectResponse("/", status_code=303)

@app.get("/day/{date_str}", response_class=HTMLResponse)
def day_detail(request: Request, date_str: str, db: Session = Depends(db_dep)):
    if response := guard(request): return response
    return templates.TemplateResponse(request=request, name="day.html", context=ctx(request, current_date=date.fromisoformat(date_str), events=db.query(Event).filter(Event.event_date.like(date_str + "%")).all()))

@app.get("/event/{event_id}", response_class=HTMLResponse)
def event_detail(request: Request, event_id: int, db: Session = Depends(db_dep)):
    if response := guard(request): return response
    event = db.get(Event, event_id)
    if not event: return RedirectResponse("/", status_code=303)
    return templates.TemplateResponse(request=request, name="event_detail.html", context=ctx(request, event=event, files=db.query(EventFile).filter_by(event_id=event_id).all(), event_date_label=event.event_date[:10]))

@app.get("/uploads/{filename}")
def uploaded_file(filename: str, request: Request):
    if response := guard(request): return response
    path = Path(settings.APP_UPLOAD_FOLDER) / Path(filename).name
    if not path.is_file(): raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(path, headers={"Content-Disposition": "inline", "X-Content-Type-Options": "nosniff"})

@app.get("/avatars/{filename}")
def uploaded_avatar(filename: str, request: Request):
    if response := guard(request): return response
    path = Path(settings.APP_UPLOAD_FOLDER) / "avatars" / Path(filename).name
    if not path.is_file(): raise HTTPException(status_code=404, detail="Avatar not found")
    return FileResponse(path, headers={"Content-Disposition": "inline", "X-Content-Type-Options": "nosniff"})

@app.get("/profile", response_class=HTMLResponse)
def profile_page(request: Request, return_to: str | None = None, db: Session = Depends(db_dep)):
    if response := guard(request): return response
    reload_telegram_settings()
    return_to = safe_return_to(return_to)
    user = db.get(User, request.session.get("user_id"))
    return templates.TemplateResponse(request=request, name="profile.html", context=ctx(request, username=user.username, avatar=user.avatar or "", return_to=return_to, telegram_connected=bool(settings.TELEGRAM_BOT_TOKEN and settings.TELEGRAM_CHAT_ID), telegram_chat_id=settings.TELEGRAM_CHAT_ID or "", error=None, success=request.session.pop("profile_message", None), form_data={"password": "", "confirm_password": ""}))

@app.post("/profile")
def profile_update(request: Request, password: str = Form(""), confirm_password: str = Form(""), return_to: str = Form("/"), csrf_token: str = Form(...), telegram_bot_token: str = Form(""), telegram_chat_id: str = Form(""), disconnect_telegram: bool = Form(False), avatar: UploadFile | None = UploadParam(default=None), db: Session = Depends(db_dep)):
    if response := guard(request): return response
    verify_csrf(request, csrf_token)
    return_to = safe_return_to(return_to)
    user = db.get(User, request.session.get("user_id"))
    if password and (len(password) < 6 or password != confirm_password):
        message = "Пароль должен быть не короче 6 символов и совпадать с подтверждением."
        return templates.TemplateResponse(request=request, name="profile.html", context=ctx(request, username=user.username, avatar=user.avatar or "", return_to=return_to, telegram_connected=bool(settings.TELEGRAM_BOT_TOKEN and settings.TELEGRAM_CHAT_ID), telegram_chat_id=settings.TELEGRAM_CHAT_ID or "", error=message, success=None, form_data={"password": "", "confirm_password": ""}), status_code=400)
    if password: user.password_hash = __import__("werkzeug.security", fromlist=["generate_password_hash"]).generate_password_hash(password)
    if avatar and avatar.filename:
        if (avatar.content_type or "").lower() not in {item for item in ALLOWED_UPLOAD_TYPES if item.startswith("image/")}:
            raise HTTPException(status_code=415, detail="Unsupported avatar type")
        avatar_dir = Path(settings.APP_UPLOAD_FOLDER) / "avatars"; avatar_dir.mkdir(parents=True, exist_ok=True)
        avatar_data = avatar.file.read(settings.MAX_CONTENT_LENGTH + 1)
        if len(avatar_data) > settings.MAX_CONTENT_LENGTH: raise HTTPException(status_code=413, detail="Avatar is too large")
        avatar_name = f"avatar_{abs(hash(avatar.filename))}{Path(avatar.filename).suffix}"; (avatar_dir / avatar_name).write_bytes(avatar_data); user.avatar = avatar_name; request.session["avatar"] = avatar_name
    env_file = str(ENV_FILE)
    if disconnect_telegram:
        settings.TELEGRAM_BOT_TOKEN = None
        settings.TELEGRAM_CHAT_ID = None
        set_key(env_file, "TELEGRAM_BOT_TOKEN", "")
        set_key(env_file, "TELEGRAM_CHAT_ID", "")
        stop_notification_scheduler()
    elif telegram_bot_token.strip() and telegram_chat_id.strip():
        settings.TELEGRAM_BOT_TOKEN = telegram_bot_token.strip()
        settings.TELEGRAM_CHAT_ID = telegram_chat_id.strip()
        set_key(env_file, "TELEGRAM_BOT_TOKEN", settings.TELEGRAM_BOT_TOKEN)
        set_key(env_file, "TELEGRAM_CHAT_ID", settings.TELEGRAM_CHAT_ID)
        start_notification_scheduler()
    db.commit(); request.session["profile_message"] = "Профиль обновлён."; return RedirectResponse(f"/profile?return_to={return_to}", status_code=303)

@app.get("/event/{event_id}/edit", response_class=HTMLResponse)
def edit_page(request: Request, event_id: int, db: Session = Depends(db_dep)):
    if response := guard(request): return response
    event = db.get(Event, event_id)
    if not event: return RedirectResponse("/", status_code=303)
    return templates.TemplateResponse(request=request, name="event_edit.html", context=ctx(request, event=event, files=db.query(EventFile).filter_by(event_id=event_id).all(), error=None))

@app.post("/event/{event_id}/edit")
def edit_event(request: Request, event_id: int, title: str = Form(...), description: str = Form(""), event_date: str = Form(...), csrf_token: str = Form(...), files: list[UploadFile] = UploadParam(default=[]), db: Session = Depends(db_dep)):
    if response := guard(request): return response
    verify_csrf(request, csrf_token)
    event = db.get(Event, event_id)
    if not event: return RedirectResponse("/", status_code=303)
    event.title, event.description, event.event_date = title.strip(), description.strip(), event_date
    for upload in files:
        if upload.filename: db.add(EventFile(event_id=event.id, original_name=upload.filename, stored_name=save_upload(upload, event.id), file_type=upload.content_type))
    db.commit(); return RedirectResponse(f"/event/{event_id}", status_code=303)

@app.post("/event/{event_id}/files/{file_id}/delete")
def delete_event_file(request: Request, event_id: int, file_id: int, csrf_token: str = Form(...), db: Session = Depends(db_dep)):
    if response := guard(request): return response
    verify_csrf(request, csrf_token)
    record = db.query(EventFile).filter_by(id=file_id, event_id=event_id).first()
    if record:
        (Path(settings.APP_UPLOAD_FOLDER) / record.stored_name).unlink(missing_ok=True); db.delete(record); db.commit()
    return RedirectResponse(f"/event/{event_id}", status_code=303)

@app.post("/delete_event/{event_id}")
def delete_event(event_id: int, request: Request, csrf_token: str = Form(...), db: Session = Depends(db_dep)):
    if response := guard(request): return response
    verify_csrf(request, csrf_token)
    event = db.get(Event, event_id)
    if event: db.delete(event); db.commit()
    return RedirectResponse("/", status_code=303)
