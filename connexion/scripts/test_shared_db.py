"""Run the shared database migrations and API tests in a disposable PostgreSQL 17.

Default: use an already installed local Docker image postgres:17. Alternatively,
pass --postgres-bin /path/to/bin for a native PostgreSQL 17 installation.
Never load the application's normal DB credentials or reuse an existing cluster.
"""

import argparse
import base64
from contextlib import contextmanager
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import time

import psycopg
from psycopg.conninfo import make_conninfo

ROOT = Path(__file__).resolve().parents[1]
LABEL = 'com.pupa.shared-db-test'


def run(args, *, env=None, capture=False, timeout=60):
    try:
        result = subprocess.run(args, cwd=ROOT, env=env, check=True, text=True,
                                capture_output=capture, timeout=timeout)
    except subprocess.CalledProcessError as exc:
        if capture and exc.stderr:
            print(exc.stderr.strip(), file=sys.stderr)
        raise
    return result.stdout.strip() if capture else None


@contextmanager
def docker_database(owner, password, database, token):
    # Never pull implicitly, use existing containers, or attach a volume.
    run(['docker', 'info', '--format', '{{.ServerVersion}}'], capture=True)
    run(['docker', 'image', 'inspect', 'postgres:17', '--format', '{{.Id}}'], capture=True)
    env = dict(os.environ, POSTGRES_DB=database, POSTGRES_USER=owner, POSTGRES_PASSWORD=password)
    name = 'pupa-shared-test-' + token
    try:
        container = run(['docker', 'run', '--detach', '--rm', '--pull=never',
                         '--name', name, '--label', f'{LABEL}={token}',
                         '--tmpfs', '/var/lib/postgresql/data:rw,nosuid,nodev,size=256m',
                         '--publish', '127.0.0.1::5432',
                         '--env', 'POSTGRES_DB', '--env', 'POSTGRES_USER', '--env', 'POSTGRES_PASSWORD',
                         'postgres:17'], env=env, capture=True)
        host, port = run(['docker', 'port', container, '5432/tcp'], capture=True).rsplit(':', 1)
        if host != '127.0.0.1':
            raise RuntimeError('Refusing to use a non-local database.')
        yield {'host': host, 'port': int(port)}
    finally:
        # Clean up only the container with this run's unique label.
        ids = run(['docker', 'ps', '-aq', '--filter', f'label={LABEL}={token}'], capture=True)
        for container in ids.splitlines():
            run(['docker', 'stop', '--time', '2', container], capture=True)


@contextmanager
def native_database(bin_dir, owner, password, database):
    # A private Unix socket only; no TCP listener or existing data directory.
    with tempfile.TemporaryDirectory(prefix='pupa-db-', dir='/tmp') as name:
        root = Path(name)
        data, socket = root / 'data', root / 'socket'
        socket.mkdir(mode=0o700)
        pwfile = root / 'password'
        pwfile.write_text(password + '\n')
        pwfile.chmod(0o600)
        run([str(bin_dir / 'initdb'), '-D', str(data), '-U', owner,
             '--pwfile', str(pwfile), '--auth=scram-sha-256', '--locale=C', '--encoding=UTF8'], capture=True)
        pwfile.unlink()
        pg_ctl = str(bin_dir / 'pg_ctl')
        try:
            run([pg_ctl, '-D', str(data), '-l', str(root / 'postgres.log'), '-o',
                 f"-c listen_addresses='' -k '{socket}' -p 5432", '-w', 'start'], capture=True)
            with psycopg.connect(host=str(socket), port=5432, dbname='postgres', user=owner,
                                 password=password, autocommit=True) as conn:
                from psycopg import sql
                conn.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(database)))
            yield {'host': str(socket), 'port': 5432}
        finally:
            if (data / 'postmaster.pid').exists():
                run([pg_ctl, '-D', str(data), '-w', '-m', 'fast', 'stop'], capture=True)


def verify_connection(dsn, database, user):
    end = time.monotonic() + 40
    while True:
        try:
            with psycopg.connect(dsn) as conn:
                actual_db, actual_user, version = conn.execute(
                    "SELECT current_database(), current_user, current_setting('server_version_num')"
                ).fetchone()
            if (actual_db, actual_user) != (database, user) or int(version) // 10000 != 17:
                raise RuntimeError('Unexpected database identity or version; refusing migration.')
            return
        except psycopg.OperationalError:
            if time.monotonic() >= end:
                raise RuntimeError('Disposable PostgreSQL did not become ready.') from None
            time.sleep(0.5)


def test_database(address, database, user, password, all_tests):
    options = dict(address, dbname=database, connect_timeout=3)
    admin = make_conninfo(**options, user=user, password=password)
    verify_connection(admin, database, user)
    app_pw = secrets.token_hex(24)
    app_dsn = make_conninfo(**options, user='tutor_app', password=app_pw)
    env = dict(os.environ, DATABASE_ADMIN_URL=admin, DATABASE_URL=app_dsn,
               APP_DB_PASSWORD=app_pw, APP_ORIGIN='http://localhost:8000', APP_ENV='development',
               APP_DATA_KEY=base64.b64encode(secrets.token_bytes(32)).decode(),
               APP_LOOKUP_KEY=base64.b64encode(secrets.token_bytes(32)).decode(),
               SMTP_HOST='127.0.0.1', SMTP_PORT='1', SMTP_SECURITY='none',
               SMTP_FROM='test@example.com', SMTP_USERNAME='', SMTP_PASSWORD='')
    # First simulate a deployment with auth and text chats but no file table.
    # The real migration runner is copied, not reimplemented or edited.
    with tempfile.TemporaryDirectory(prefix='pupa-auth-baseline-') as name:
        baseline = Path(name)
        (baseline / 'scripts').mkdir()
        (baseline / 'migrations').mkdir()
        shutil.copy2(ROOT / 'scripts/migrate.py', baseline / 'scripts/migrate.py')
        for migration in ('001_auth.sql', '002_email_verification.sql', '003_chats.sql'):
            shutil.copy2(ROOT / 'migrations' / migration, baseline / 'migrations' / migration)
        run([sys.executable, str(baseline / 'scripts/migrate.py')], env=env)
    with psycopg.connect(admin) as conn:
        # Synthetic rows in this disposable database only. No real account data.
        ids = []
        for role in ('tutor', 'student'):
            ids.append(conn.execute('''INSERT INTO users(login_lookup, login_encrypted,
                name_encrypted, password_hash, role)
                VALUES (%s, 'test-ciphertext', 'test-ciphertext', 'test-hash', %s) RETURNING id''',
                ('test-' + role, role)).fetchone()[0])
        conn.execute('INSERT INTO tutor_students(tutor_id,student_id) VALUES (%s,%s)', ids)
        old_chat = conn.execute('INSERT INTO chats DEFAULT VALUES RETURNING id').fetchone()[0]
        for member in ids:
            conn.execute('INSERT INTO chat_members(chat_id,user_id) VALUES (%s,%s)', (old_chat, member))
        old_message = conn.execute("INSERT INTO messages(chat_id,sender_id,text) VALUES (%s,%s,'Existing message') RETURNING id", (old_chat, ids[0])).fetchone()[0]
        conn.execute('INSERT INTO message_reads(message_id,user_id) VALUES (%s,%s)', (old_message, ids[1]))
    run([sys.executable, 'scripts/migrate.py'], env=env)
    verify_connection(app_dsn, database, 'tutor_app')
    # Run again to check that existing migrations aren't repeated.
    run([sys.executable, 'scripts/migrate.py'], env=env)
    with psycopg.connect(admin) as conn:
        applied = {name for (name,) in conn.execute('SELECT name FROM schema_migrations')}
        assert applied == {path.name for path in (ROOT / 'migrations').glob('*.sql')}
        tables = {name for (name,) in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")}
        assert {'users', 'sessions', 'tutor_students', 'chats', 'chat_members', 'messages', 'message_reads', 'message_files'} <= tables
        assert conn.execute('SELECT tutor_id,student_id FROM tutor_students').fetchone() == tuple(ids)
        assert conn.execute('SELECT count(*) FROM users').fetchone()[0] == 2
        assert conn.execute('SELECT text FROM messages WHERE id=%s', (old_message,)).fetchone() == ('Existing message',)
        assert conn.execute('SELECT user_id FROM message_reads WHERE message_id=%s', (old_message,)).fetchone() == (ids[1],)
    # Verify the upgraded public schema works using the restricted app role.
    with psycopg.connect(app_dsn) as conn:
        chat_id = conn.execute('INSERT INTO chats DEFAULT VALUES RETURNING id').fetchone()[0]
        for member in ids:
            conn.execute('INSERT INTO chat_members(chat_id,user_id) VALUES (%s,%s)', (chat_id, member))
        message_id = conn.execute('INSERT INTO messages(chat_id,sender_id,text) VALUES (%s,%s,%s) RETURNING id',
                                  (chat_id, ids[0], 'migration smoke check')).fetchone()[0]
        conn.execute('INSERT INTO message_reads(message_id,user_id) VALUES (%s,%s)', (message_id, ids[1]))
        data = b'attachment smoke check'
        file_id = conn.execute('''INSERT INTO message_files(message_id,filename,media_type,size_bytes,content)
            VALUES (%s,%s,%s,%s,%s) RETURNING id''', (message_id, 'test.txt', 'text/plain', len(data), data)).fetchone()[0]
        assert conn.execute('SELECT content FROM message_files WHERE id=%s', (file_id,)).fetchone() == (data,)
        assert conn.execute('''SELECT m.sender_id, r.user_id FROM messages m
            JOIN message_reads r ON r.message_id=m.id WHERE m.id=%s''', (message_id,)).fetchone() == tuple(ids)
    print('Shared schema: upgrade, retained accounts and messages, repeat migration and app-role writes passed.', flush=True)
    targets = ['tests'] if all_tests else ['tests/test_chats.py', 'tests/test_files.py']
    report_dir = ROOT / '.runtime'
    report_dir.mkdir(exist_ok=True)
    report = report_dir / f'shared-db-{database}.xml'
    run([sys.executable, '-m', 'pytest', '-q', '--tb=short', '--junitxml', str(report), *targets], env=env, timeout=240)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--postgres-bin', type=Path, help='Use a native PostgreSQL 17 bin directory instead of Docker.')
    parser.add_argument('--all', action='store_true', help='Run all server-side tests, including auth tests.')
    args = parser.parse_args()
    token = secrets.token_hex(8)
    database, owner, password = 'pupa_test_' + token, 'owner_' + token, secrets.token_hex(24)
    instance = (native_database(args.postgres_bin.resolve(), owner, password, database)
                if args.postgres_bin else docker_database(owner, password, database, token))
    with instance as address:
        test_database(address, database, owner, password, args.all)


if __name__ == '__main__':
    main()
