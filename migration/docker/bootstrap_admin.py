"""Seed a fresh Docker database from the configured password hash, without resetting users."""
import sys
from pathlib import Path

# Running a script by its absolute path puts /app/docker first on sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'fastapi_project'))

from app.core.config import settings
from app.db.models import User
from app.db.session import SessionLocal, init_db


def main() -> None:
    if not settings.APP_PASSWORD_HASH or settings.APP_PASSWORD_HASH.count('$') < 2 or 'CHANGE_ME' in settings.APP_PASSWORD_HASH:
        raise SystemExit('Configure a real APP_PASSWORD_HASH in .env before creating admin.')
    init_db()
    with SessionLocal() as db:
        if db.query(User.id).first() is not None:
            print('Users already exist; nothing changed.')
            return
        db.add(User(username='admin', password_hash=settings.APP_PASSWORD_HASH))
        db.commit()
    print('Created admin in the new database. Use the password matching APP_PASSWORD_HASH.')


if __name__ == '__main__':
    main()
