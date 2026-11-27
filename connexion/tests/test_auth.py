import secrets
from urllib.parse import urlparse, parse_qs

from fastapi.testclient import TestClient
from app.security import digest, lookup
from tests.mail_helpers import last_token

PASSWORD = 'Correct horse battery staple!'


def register(client, **extra):
    data = {'login': 'tutor_' + secrets.token_hex(5) + '@example.com', 'name': 'Анна Иванова', 'password': PASSWORD, 'role': 'tutor', **extra}
    response = client.post('/api/auth/register', json=data)
    if response.status_code == 201:
        assert client.post('/api/auth/verify-email', json={'token': last_token()}).status_code == 200
        response = client.post('/api/auth/login', json={key: data[key] for key in ('login', 'password')} | {'remember': data.get('remember', False)})
        assert response.status_code == 200
        client.headers['X-CSRF-Token'] = response.json()['csrf']
    return response, data


def test_registration_encryption_and_session(app_client, db):
    response, data = register(app_client, remember=True)
    assert response.status_code == 200
    assert 'password' not in response.text
    row = db.execute('SELECT * FROM users WHERE login_lookup=%s', (lookup(data['login']),)).fetchone()
    assert row['password_hash'].startswith('$argon2id$')
    assert PASSWORD not in str(row)
    assert data['login'] not in row['login_encrypted']
    assert data['name'] not in row['name_encrypted']
    assert 'HttpOnly' in response.headers['set-cookie']
    assert 'SameSite=strict' in response.headers['set-cookie']
    assert 'Max-Age=2592000' in response.headers['set-cookie']
    token = app_client.cookies['kontakt_session']
    stored = db.execute('SELECT * FROM sessions WHERE token_hash=%s', (digest(token),)).fetchone()
    assert stored and token not in str(stored)
    assert app_client.get('/api/auth/me').json()['user']['name'] == data['name']
    assert app_client.post('/api/auth/logout').status_code == 204
    assert app_client.get('/api/auth/me').status_code == 401


def test_login_normalization_duplicate_and_generic_errors(app_client):
    response, data = register(app_client)
    assert response.status_code == 200
    assert app_client.post('/api/auth/register', json={**data, 'login': '  ' + data['login'].upper() + '  '}).status_code == 409
    app_client.cookies.clear()
    wrong = app_client.post('/api/auth/login', json={'login': data['login'], 'password': 'bad'})
    unknown = app_client.post('/api/auth/login', json={'login': 'unknown.user', 'password': 'bad'})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    ok = app_client.post('/api/auth/login', json={'login': data['login'].upper(), 'password': PASSWORD})
    assert ok.status_code == 200
    assert 'Max-Age' not in ok.headers['set-cookie']


def test_csrf_origin_and_validation_do_not_leak_secrets(app_client):
    register(app_client)
    assert app_client.patch('/api/profile', json={'name': 'Другое имя'}, headers={'X-CSRF-Token': ''}).status_code == 403
    assert app_client.post('/api/auth/logout', headers={'Origin': 'https://evil.example'}).status_code == 403
    assert app_client.post('/api/auth/login', json={}, headers={'X-App-Request': ''}).status_code == 403
    result = app_client.post('/api/auth/login', json={'login': 'a', 'password': PASSWORD})
    assert result.status_code == 422 and PASSWORD not in result.text
    assert app_client.get('/').headers['content-security-policy'].startswith("default-src 'self'")
    assert app_client.get('/api/auth/me').headers['cache-control'] == 'no-store'


def test_invitation_roles_reuse_and_connection_isolation(app_client):
    from app.main import app
    tutor, _ = register(app_client)
    assert tutor.status_code == 200
    invited = app_client.post('/api/invitations')
    assert invited.status_code == 201
    token = parse_qs(urlparse(invited.json()['url']).fragment)['invite'][0]
    student = TestClient(app, headers={'Origin': 'http://localhost:8000', 'X-App-Request': '1'})
    missing, _ = register(student, role='student')
    assert missing.status_code == 422
    registered, _ = register(student, role='student', invitation=token, name='Иван Петров')
    assert registered.status_code == 200
    assert student.post('/api/invitations').status_code == 403
    assert student.get('/api/connections').json()['connections'][0]['id'] == tutor.json()['user']['id']
    assert app_client.get('/api/connections').json()['connections'][0]['name'] == 'Иван Петров'
    other = TestClient(app, headers={'Origin': 'http://localhost:8000', 'X-App-Request': '1'})
    reused, _ = register(other, role='student', invitation=token)
    assert reused.status_code == 422
    outsider, _ = register(other)
    assert outsider.status_code == 200
    assert other.get('/api/connections').json()['connections'] == []


def test_expired_invitation_and_session(app_client, db):
    register(app_client)
    invitation = app_client.post('/api/invitations').json()['url']
    token = parse_qs(urlparse(invitation).fragment)['invite'][0]
    db.execute("UPDATE invitations SET expires_at=now()-interval '1 second' WHERE token_hash=%s", (digest(token),))
    db.commit()
    result, _ = register(app_client, role='student', invitation=token)
    assert result.status_code == 422
    token = app_client.cookies['kontakt_session']
    db.execute("UPDATE sessions SET expires_at=now()-interval '1 second' WHERE token_hash=%s", (digest(token),))
    db.commit()
    assert app_client.get('/api/auth/me').status_code == 401


def test_password_change_revokes_all_previous_sessions(app_client):
    from app.main import app
    _, data = register(app_client)
    second = TestClient(app, headers={'Origin': 'http://localhost:8000', 'X-App-Request': '1'})
    assert second.post('/api/auth/login', json={'login': data['login'], 'password': PASSWORD}).status_code == 200
    before = app_client.cookies['kontakt_session']
    invalid = app_client.post('/api/auth/password', json={'current_password': 'wrong', 'new_password': 'Another very long password!'})
    assert invalid.status_code == 422
    result = app_client.post('/api/auth/password', json={'current_password': PASSWORD, 'new_password': 'Another very long password!'})
    assert result.status_code == 200
    assert before != app_client.cookies['kontakt_session']
    assert app_client.get('/api/auth/me').status_code == 200
    assert second.get('/api/auth/me').status_code == 401
    assert second.post('/api/auth/login', json={'login': data['login'], 'password': PASSWORD}).status_code == 401
    assert second.post('/api/auth/login', json={'login': data['login'], 'password': 'Another very long password!'}).status_code == 200


def test_profile_is_scoped_to_current_user(app_client):
    from app.main import app
    tutor, _ = register(app_client)
    other = TestClient(app, headers={'Origin': 'http://localhost:8000', 'X-App-Request': '1'})
    _, _ = register(other, name='Другой преподаватель')
    changed = other.patch('/api/profile', json={'name': 'Обновлённое имя', 'user_id': tutor.json()['user']['id']})
    assert changed.status_code == 200
    assert other.get('/api/auth/me').json()['user']['name'] == 'Обновлённое имя'
    assert app_client.get('/api/auth/me').json()['user']['name'] == 'Анна Иванова'


def test_login_throttling_is_database_backed(app_client):
    _, data = register(app_client)
    # The helper has already performed one successful password login.
    for _ in range(7):
        assert app_client.post('/api/auth/login', json={'login': data['login'], 'password': 'wrong'}).status_code == 401
    response = app_client.post('/api/auth/login', json={'login': data['login'], 'password': PASSWORD})
    assert response.status_code == 429
    assert response.headers['retry-after'] == '900'


def test_app_database_role_cannot_drop_tables(app_client):
    import psycopg
    import pytest
    from app.main import pool
    with pool.connection() as conn:
        assert conn.execute('SELECT rolsuper FROM pg_roles WHERE rolname=current_user').fetchone()['rolsuper'] is False
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with conn.transaction():
                conn.execute('DROP TABLE users')
