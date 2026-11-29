"""Create ordinary accounts from the administrator console."""
import re

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from werkzeug.security import generate_password_hash

from app.db.models import User


def create_user(db: Session, username: str, password: str, confirm_password: str) -> User:
    username = username.strip()
    if not re.fullmatch(r'[\w.-]{3,64}', username):
        raise ValueError('Логин: от 3 до 64 символов — буквы, цифры, точка, дефис или подчёркивание.')
    if not 6 <= len(password) <= 128:
        raise ValueError('Пароль должен содержать от 6 до 128 символов.')
    if password != confirm_password:
        raise ValueError('Пароли не совпадают.')
    if db.query(User.id).filter(User.username == username).first():
        raise ValueError('Пользователь с таким логином уже существует.')

    user = User(username=username, password_hash=generate_password_hash(password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ValueError('Пользователь с таким логином уже существует.') from None
    db.refresh(user)
    return user
