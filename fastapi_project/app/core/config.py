"""
Конфигурация приложения.
"""
import os
from pathlib import Path
from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict

# Определяем базовый путь к проекту
BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent

class Settings(BaseSettings):
    APP_NAME: str = "Notepad"
    APP_ENV: str = os.getenv("APP_ENV", "development").lower()
    
    # Секретные ключи
    APP_SECRET_KEY: str = os.getenv("APP_SECRET_KEY", "dev-only-secret-change-me")
    APP_USERNAME: str = os.getenv("APP_USERNAME", "admin")
    APP_PASSWORD_HASH: str = os.getenv("APP_PASSWORD_HASH", "")
    
    # Пути
    APP_DATABASE_PATH: str = os.getenv("APP_DATABASE_PATH", str(BASE_DIR / "calendar.db"))
    APP_UPLOAD_FOLDER: str = os.getenv("APP_UPLOAD_FOLDER", str(BASE_DIR / "uploads"))
    
    # Telegram (из notifications.py)
    TELEGRAM_BOT_TOKEN: Optional[str] = os.getenv("TELEGRAM_BOT_TOKEN")
    TELEGRAM_CHAT_ID: Optional[str] = os.getenv("TELEGRAM_CHAT_ID")
    
    # Уведомления
    NOTIFICATION_TIME: str = os.getenv("NOTIFICATION_TIME", "09:00")

    MAX_CONTENT_LENGTH: int = 16 * 1024 * 1024
    SESSION_COOKIE_SECURE: bool = os.getenv(
        "SESSION_COOKIE_SECURE",
        os.getenv("APP_COOKIE_SECURE", "false"),
    ).strip().lower() in {"1", "true", "yes", "on"}
    SESSION_LIFETIME_MINUTES: int = 30

    model_config = SettingsConfigDict(env_file=str(BASE_DIR / ".env"), extra="ignore")

settings = Settings()
