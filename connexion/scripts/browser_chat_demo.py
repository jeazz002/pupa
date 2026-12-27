"""Start the real app and two synthetic accounts in a disposable local database.

Run from a normal terminal, then use two independent browser sessions.
The ordinary application database and .env are never used or modified.
Ctrl+C stops the preview and removes its temporary PostgreSQL instance.
"""

import argparse
import base64
import os
from pathlib import Path
import secrets
import sys

import psycopg
from psycopg.conninfo import make_conninfo

from test_shared_db import ROOT, docker_database, native_database, run, verify_connection


def serve(address, database, owner, password, port):
    origin = f'http://127.0.0.1:{port}'
    admin = make_conninfo(**address, dbname=database, user=owner, password=password, connect_timeout=3)
    verify_connection(admin, database, owner)
    app_pw = secrets.token_hex(24)
    app_dsn = make_conninfo(**address, dbname=database, user='tutor_app', password=app_pw, connect_timeout=3)
    env = dict(os.environ, DATABASE_ADMIN_URL=admin, DATABASE_URL=app_dsn,
               APP_DB_PASSWORD=app_pw, APP_ORIGIN=origin, APP_ENV='development',
               APP_DATA_KEY=base64.b64encode(secrets.token_bytes(32)).decode(),
               APP_LOOKUP_KEY=base64.b64encode(secrets.token_bytes(32)).decode(),
               SMTP_HOST='127.0.0.1', SMTP_PORT='1', SMTP_SECURITY='none',
               SMTP_FROM='test@example.com', SMTP_USERNAME='', SMTP_PASSWORD='')
    run([sys.executable, 'scripts/migrate.py'], env=env)
    verify_connection(app_dsn, database, 'tutor_app')
    os.environ.update(env)
    sys.path.insert(0, str(ROOT))
    from app.security import encrypt, lookup, normalize_login, passwords
    from app.verification import email_key
    import uvicorn

    # These are disposable, pre-verified demo accounts only. No real email is
    # sent, and the normal registration/verification code is not altered.
    demo_password = 'Pupa-Local-Test-2026!'
    with psycopg.connect(admin) as conn:
        ids = []
        for role, name in [('tutor', 'Тестовый репетитор'), ('student', 'Тестовый ученик')]:
            email = f'{role}@example.com'
            ids.append(conn.execute('''INSERT INTO users(login_lookup, login_encrypted,
                name_encrypted, password_hash, role, email_lookup, email_encrypted, email_verified_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,now()) RETURNING id''',
                (lookup(normalize_login(email)), encrypt(email, 'login'), encrypt(name, 'name'),
                 passwords.hash(demo_password), role, email_key(email), encrypt(email, 'email'))).fetchone()[0])
        conn.execute('INSERT INTO tutor_students(tutor_id,student_id) VALUES (%s,%s)', ids)
    # The serving code uses only the restricted application role.
    os.environ.pop('DATABASE_ADMIN_URL', None)
    os.environ.pop('APP_DB_PASSWORD', None)
    print(f'\nBrowser chat demo: {origin}\n'
          f'  tutor@example.com / {demo_password}\n'
          f'  student@example.com / {demo_password}\n'
          'Synthetic accounts in a disposable database. Ctrl+C to stop.\n', flush=True)
    uvicorn.run('app.main:app', host='127.0.0.1', port=port, proxy_headers=False,
                access_log=False, ws_max_size=4096, workers=1)
    # Print counts on a clean shutdown as an extra independent verification.
    with psycopg.connect(admin) as conn:
        for label, query in [
            ('Chats', 'SELECT count(*) FROM chats'),
            ('Messages', 'SELECT count(*) FROM messages'),
            ('Read receipts', 'SELECT count(*) FROM message_reads'),
            ('Attachments', 'SELECT count(*) FROM message_files'),
        ]:
            print(f'{label}: {conn.execute(query).fetchone()[0]}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--postgres-bin', type=Path, help='Native PostgreSQL 17 bin directory, instead of Docker.')
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('Choose an unprivileged port between 1024 and 65535.')
    token = secrets.token_hex(8)
    database, owner, password = 'pupa_browser_' + token, 'owner_' + token, secrets.token_hex(24)
    instance = (native_database(args.postgres_bin.resolve(), owner, password, database)
                if args.postgres_bin else docker_database(owner, password, database, token))
    with instance as address:
        serve(address, database, owner, password, args.port)


if __name__ == '__main__':
    main()
