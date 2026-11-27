from pathlib import Path
import os
import psycopg
from psycopg import sql
from dotenv import load_dotenv

root = Path(__file__).resolve().parents[1]
load_dotenv(root / '.env')
with psycopg.connect(os.environ['DATABASE_ADMIN_URL']) as conn:
    if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname='tutor_app'").fetchone():
        conn.execute(sql.SQL('CREATE ROLE tutor_app LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE').format(sql.Literal(os.environ['APP_DB_PASSWORD'])))
    conn.execute('REVOKE CREATE ON SCHEMA public FROM PUBLIC')
    conn.execute('CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())')
    # Serialize migration runners; existing first-version tables are retained.
    conn.execute('SELECT pg_advisory_xact_lock(70821201)')
    for path in sorted((root / 'migrations').glob('*.sql')):
        if not conn.execute('SELECT 1 FROM schema_migrations WHERE name=%s', (path.name,)).fetchone():
            conn.execute(path.read_text())
            conn.execute('INSERT INTO schema_migrations(name) VALUES (%s)', (path.name,))
            print('Applied', path.name)
print('PostgreSQL schema is ready.')
