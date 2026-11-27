"""Use a unique disposable schema, never delete or truncate application data."""
from pathlib import Path
import os
import secrets

from dotenv import load_dotenv
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
import pytest
from tests.mail_helpers import MAILBOX

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / '.env')
SCHEMA = 'test_auth_' + secrets.token_hex(6)
ADMIN = os.environ['DATABASE_ADMIN_URL']
os.environ['DATABASE_URL'] = make_conninfo(os.environ['DATABASE_URL'], options=f'-c search_path={SCHEMA}')


@pytest.fixture(scope='session')
def app_client():
    with psycopg.connect(ADMIN) as conn:
        conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(SCHEMA)))
        conn.execute(sql.SQL('SET search_path TO {}').format(sql.Identifier(SCHEMA)))
        for path in sorted((ROOT / 'migrations').glob('*.sql')):
            conn.execute(path.read_text())
        conn.execute(sql.SQL('GRANT USAGE ON SCHEMA {} TO tutor_app').format(sql.Identifier(SCHEMA)))
    from fastapi.testclient import TestClient
    from app.main import app
    try:
        with TestClient(app, headers={'Origin': os.environ['APP_ORIGIN'], 'X-App-Request': '1'}) as client:
            yield client
    finally:
        with psycopg.connect(ADMIN) as conn:
            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(SCHEMA)))


@pytest.fixture(autouse=True)
def clear_throttles(app_client):
    app_client.cookies.clear()
    app_client.headers.pop('X-CSRF-Token', None)
    with psycopg.connect(ADMIN) as conn:
        conn.execute(sql.SQL('DELETE FROM {}.rate_limits').format(sql.Identifier(SCHEMA)))


@pytest.fixture(autouse=True)
def capture_verification_email(app_client, monkeypatch):
    from app import mailer
    MAILBOX.clear()
    def capture(address, url):
        MAILBOX.append({'address': address, 'url': url})
    monkeypatch.setattr(mailer, 'send_verification_email', capture)


@pytest.fixture
def db():
    from psycopg.rows import dict_row
    with psycopg.connect(make_conninfo(ADMIN, options=f'-c search_path={SCHEMA}'), row_factory=dict_row) as conn:
        yield conn
