import secrets
from app.security import digest, encrypt, lookup, passwords
from tests.mail_helpers import MAILBOX, last_token

PASSWORD = 'Long disposable test password!'


def signup(client, email=None):
    data = {'login': email or ('mail_' + secrets.token_hex(6) + '@example.com'),
            'name': 'Проверка Почты', 'password': PASSWORD, 'role': 'tutor'}
    response = client.post('/api/auth/register', json=data)
    if response.status_code == 201:
        client.headers['X-CSRF-Token'] = response.json()['csrf']
    return response, data


def age_last_send(db):
    db.execute("UPDATE users SET verification_sent_at=now()-interval '61 seconds'")
    db.commit()


def test_registration_waits_for_verification(app_client):
    response, data = signup(app_client)
    assert response.status_code == 201
    assert response.json().get('verification_required') is True
    assert 'user' not in response.json()
    assert app_client.get('/api/connections').status_code == 403
    assert app_client.post('/api/invitations').status_code == 403
    assert app_client.patch('/api/profile', json={'name': 'Другое Имя'}).status_code == 403
    assert app_client.post('/api/auth/password', json={'current_password': PASSWORD, 'new_password': 'Changed password is also long!'}).status_code == 403
    assert app_client.get('/api/auth/me').json()['verification_required'] is True
    assert response.json()['mail_sent'] is True
    assert MAILBOX[-1]['address'] == data['login']
    token = last_token()
    assert token not in response.text
    assert app_client.get('/#verify=' + token).status_code == 200
    assert app_client.get('/api/connections').status_code == 403
    assert app_client.post('/api/auth/verify-email', json={'token': token}).status_code == 200
    assert app_client.get('/api/auth/me').status_code == 401
    logged = app_client.post('/api/auth/login', json={'login': data['login'], 'password': PASSWORD})
    assert logged.status_code == 200
    assert logged.json()['user']['email_verified'] is True


def test_token_and_email_are_protected_in_database(app_client, db):
    _, data = signup(app_client)
    token = last_token()
    row = db.execute('SELECT * FROM users WHERE login_lookup=%s', (lookup(data['login']),)).fetchone()
    stored = db.execute('SELECT * FROM email_verifications WHERE user_id=%s', (row['id'],)).fetchone()
    assert stored['token_hash'] == digest(token)
    assert token not in str(stored)
    assert data['login'] not in row['email_encrypted']
    assert row['email_verified_at'] is None
    duration = (stored['expires_at'] - stored['created_at']).total_seconds()
    assert 1799 <= duration <= 1801


def test_invalid_expired_and_reused_links(app_client, db):
    signup(app_client)
    token = last_token()
    assert app_client.post('/api/auth/verify-email', json={'token': 'x' * 43}).status_code == 400
    db.execute("UPDATE email_verifications SET expires_at=now()-interval '1 second' WHERE token_hash=%s", (digest(token),))
    db.commit()
    assert app_client.post('/api/auth/verify-email', json={'token': token}).status_code == 400
    age_last_send(db)
    assert app_client.post('/api/auth/verification/send', json={}).status_code == 200
    token = last_token()
    assert app_client.post('/api/auth/verify-email', json={'token': token}).status_code == 200
    assert app_client.post('/api/auth/verify-email', json={'token': token}).status_code == 400


def test_resend_cooldown_and_old_link_revocation(app_client, db):
    signup(app_client)
    old = last_token()
    response = app_client.post('/api/auth/verification/send', json={})
    assert response.status_code == 429 and int(response.headers['retry-after']) <= 60
    age_last_send(db)
    assert app_client.post('/api/auth/verification/send', json={}).status_code == 200
    assert last_token() != old
    assert app_client.post('/api/auth/verify-email', json={'token': old}).status_code == 400
    assert app_client.post('/api/auth/verify-email', json={'token': last_token()}).status_code == 200


def test_cooldown_rejections_do_not_spend_the_hourly_quota(app_client, db):
    signup(app_client)
    for _ in range(2):
        assert app_client.post('/api/auth/verification/send', json={}).status_code == 429
    for _ in range(3):
        age_last_send(db)
        assert app_client.post('/api/auth/verification/send', json={}).status_code == 200
    age_last_send(db)
    assert app_client.post('/api/auth/verification/send', json={}).status_code == 429


def test_changing_pending_address_revokes_old_link(app_client, db):
    signup(app_client)
    old = last_token()
    age_last_send(db)
    result = app_client.post('/api/auth/verification/send', json={'email': 'corrected@example.com'})
    assert result.status_code == 200
    assert result.json()['email'] == MAILBOX[-1]['address'] == 'corrected@example.com'
    assert app_client.post('/api/auth/verify-email', json={'token': old}).status_code == 400
    assert app_client.post('/api/auth/verify-email', json={'token': last_token()}).status_code == 200
    assert app_client.post('/api/auth/login', json={'login': 'corrected@example.com', 'password': PASSWORD}).status_code == 200


def test_mail_failure_retains_account_and_allows_retry(app_client, db, monkeypatch):
    from app import mailer
    transport = mailer.send_verification_email
    def fail(*args):
        raise mailer.MailDeliveryError('synthetic failure')
    monkeypatch.setattr(mailer, 'send_verification_email', fail)
    response, data = signup(app_client)
    assert response.status_code == 201 and response.json()['mail_sent'] is False
    user = db.execute('SELECT * FROM users WHERE login_lookup=%s', (lookup(data['login']),)).fetchone()
    assert user and user['verification_sent_at'] is None
    assert db.execute('SELECT 1 FROM email_verifications WHERE user_id=%s', (user['id'],)).fetchone() is None
    assert app_client.post('/api/auth/verification/send', json={}).status_code == 503
    monkeypatch.setattr(mailer, 'send_verification_email', transport)
    assert app_client.post('/api/auth/verification/send', json={}).status_code == 200


def test_legacy_account_can_add_email_after_password_login(app_client, db):
    login = 'legacy_' + secrets.token_hex(6)
    db.execute('''INSERT INTO users(login_lookup,login_encrypted,name_encrypted,password_hash,role)
                  VALUES (%s,%s,%s,%s,'tutor')''',
               (lookup(login), encrypt(login, 'login'), encrypt('Старый Аккаунт', 'name'), passwords.hash(PASSWORD)))
    db.commit()
    response = app_client.post('/api/auth/login', json={'login': login, 'password': PASSWORD})
    assert response.status_code == 202 and response.json()['email_required'] is True
    app_client.headers['X-CSRF-Token'] = response.json()['csrf']
    assert app_client.get('/api/connections').status_code == 403
    email = login + '@example.com'
    assert app_client.post('/api/auth/verification/send', json={'email': email}).status_code == 200
    assert app_client.post('/api/auth/verify-email', json={'token': last_token()}).status_code == 200
    assert app_client.post('/api/auth/login', json={'login': login, 'password': PASSWORD}).status_code == 200
    assert app_client.post('/api/auth/login', json={'login': email, 'password': PASSWORD}).status_code == 200


def test_send_requires_session_and_csrf(app_client):
    assert app_client.post('/api/auth/verification/send', json={}).status_code == 401
    signup(app_client)
    assert app_client.post('/api/auth/verification/send', json={}, headers={'X-CSRF-Token': ''}).status_code == 403


def test_registration_requires_valid_unique_email(app_client):
    assert signup(app_client, 'plain_username')[0].status_code == 422
    assert signup(app_client, 'not-an-email@')[0].status_code == 422
    response, data = signup(app_client)
    assert response.status_code == 201
    assert signup(app_client, data['login'].upper())[0].status_code == 409


def test_unverified_login_requires_correct_password(app_client):
    _, data = signup(app_client)
    assert app_client.post('/api/auth/login', json={'login': data['login'], 'password': 'wrong'}).status_code == 401
    assert app_client.post('/api/auth/login', json={'login': data['login'], 'password': PASSWORD}).status_code == 202


def test_verification_invalidates_all_prior_sessions(app_client):
    from app.main import app
    from fastapi.testclient import TestClient
    _, data = signup(app_client)
    other = TestClient(app, headers={'Origin': 'http://localhost:8000', 'X-App-Request': '1'})
    assert other.post('/api/auth/login', json={'login': data['login'], 'password': PASSWORD}).status_code == 202
    assert app_client.post('/api/auth/verify-email', json={'token': last_token()}).status_code == 200
    assert app_client.get('/api/auth/me').status_code == 401
    assert other.get('/api/auth/me').status_code == 401


def test_international_domain_is_not_changed_to_another_domain(app_client):
    from app.verification import normalize_email
    assert normalize_email('Person@faß.de') == 'Person@xn--fa-hia.de'
    assert normalize_email('Person@fass.de') == 'Person@fass.de'
    response, _ = signup(app_client, 'Person@faß.de')
    assert response.status_code == 201
    assert MAILBOX[-1]['address'] == 'Person@xn--fa-hia.de'
