"""Docker seeding must create admin only in an empty, isolated database."""
import importlib.util
from pathlib import Path
import pytest
from werkzeug.security import generate_password_hash, check_password_hash
from app.db.models import User


@pytest.fixture
def bootstrap(db_session, monkeypatch):
    path = Path(__file__).resolve().parents[2] / 'migration' / 'docker' / 'bootstrap_admin.py'
    spec = importlib.util.spec_from_file_location('notepad_bootstrap', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, 'init_db', lambda: None)
    monkeypatch.setattr(module, 'SessionLocal', lambda: db_session)
    monkeypatch.setattr(module.settings, 'APP_PASSWORD_HASH', generate_password_hash('initial-secret'))
    return module


def test_bootstrap_creates_admin_once_without_resetting_password(bootstrap, db_session, monkeypatch):
    bootstrap.main()
    user = db_session.query(User).one()
    assert user.username == 'admin'
    assert check_password_hash(user.password_hash, 'initial-secret')
    original_hash = user.password_hash
    monkeypatch.setattr(bootstrap.settings, 'APP_PASSWORD_HASH', generate_password_hash('changed-config'))
    bootstrap.main()
    assert db_session.query(User).count() == 1
    assert db_session.query(User).one().password_hash == original_hash


def test_bootstrap_preserves_existing_accounts(bootstrap, db_session, users):
    bootstrap.main()
    assert db_session.query(User).count() == 3
    assert db_session.query(User).filter_by(username='admin').first() is None


def test_bootstrap_rejects_placeholder_without_initializing_db(bootstrap, monkeypatch):
    monkeypatch.setattr(bootstrap.settings, 'APP_PASSWORD_HASH', 'pbkdf2:sha256:1000000$CHANGE_ME$REPLACE_WITH_HASH')
    monkeypatch.setattr(bootstrap, 'init_db', lambda: pytest.fail('Must reject config before accessing database'))
    with pytest.raises(SystemExit, match='APP_PASSWORD_HASH'):
        bootstrap.main()
