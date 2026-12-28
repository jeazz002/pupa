from urllib.parse import parse_qs,urlsplit
from fastapi.testclient import TestClient
from psycopg.errors import InsufficientPrivilege
import pytest
from app.security import digest
from tests.test_auth import register

def test_administration(app_client, db):
    from app.main import app, pool
    paths = ['/admin','/api/admin/summary']
    assert all(app_client.get(path).status_code == 401 for path in paths)
    registered, _ = register(app_client)
    uid = registered.json()['user']['id']
    assert all(app_client.get(path).status_code == 403 for path in paths)
    invite = app_client.post('/api/invitations').json()
    token = parse_qs(urlsplit(invite['url']).fragment)['invite'][0]
    student = TestClient(app,headers={'Origin':'http://localhost:8000','X-App-Request':'1'})
    register(student, role='student', invitation=token)
    assert all(student.get(path).status_code == 403 for path in paths)
    with pytest.raises(InsufficientPrivilege), pool.connection() as conn:
        conn.execute('INSERT INTO administrators VALUES (%s)',(uid,))
    db.execute('INSERT INTO administrators VALUES (%s)',(uid,))
    db.commit()
    assert app_client.get('/admin').status_code == 200
    assert set(app_client.get(paths[1]).json()) == {'accounts','verified'}
    db.execute('DELETE FROM administrators WHERE user_id=%s',(uid,))
    db.commit()
    assert app_client.get(paths[1]).status_code == 403

def test_password_recovery(app_client, db, monkeypatch):
    from app import mailer
    _, data = register(app_client)
    tokens = []
    monkeypatch.setattr(mailer,'send_account_email',lambda address,url,reset: tokens.append(urlsplit(url).fragment))
    start='/api/auth/reset/request'
    finish='/api/auth/reset/confirm'
    unknown=app_client.post(start,json={'email':'absent@example.com'})
    email={'email':data['login']}
    assert app_client.post(start,json=email).json()==unknown.json()
    assert len(tokens)==1
    password='New disposable password.'
    def confirm(token):
        return app_client.post(finish,json={'token':token,'password':password})
    db.execute("UPDATE password_resets SET expires_at=now() WHERE token_hash=%s",(digest(tokens[0]),))
    db.commit()
    assert confirm(tokens[0]).status_code==400
    app_client.post(start,json=email)
    app_client.post(start,json=email)
    assert app_client.post(start,json=email).status_code==429
    assert confirm(tokens[-2]).status_code==400
    assert confirm(tokens[-1]).status_code==204
    assert confirm(tokens[-1]).status_code==400
    assert app_client.get('/api/auth/me').status_code==401
    assert app_client.post('/api/auth/login',json={'login':data['login'],'password':password}).status_code==200

def test_request_limits(app_client):
    parts=iter([b' ' * 9000,b' ' * 9000])
    assert app_client.post('/api/auth/login',content=parts,headers={'Content-Type':'application/json'}).status_code==413
    assert app_client.post('/api/auth/login',content=b'text',headers={'Content-Type':'text/plain'}).status_code==415

def test_production_session_cookie(monkeypatch, app_client):
    from app import main
    monkeypatch.setattr(main,'SECURE_COOKIES', True)
    monkeypatch.setattr(main,'COOKIE','__Host-kontakt')
    monkeypatch.setattr(main,'PRODUCTION',True)
    _, data = register(app_client)
    response = app_client.post('/api/auth/login',json={'login':data['login'],'password':data['password']})
    cookie = response.headers['set-cookie']
    assert all(value in cookie for value in ['__Host-kontakt=', 'Secure','HttpOnly','SameSite=strict','Path=/'])
    assert 'Domain=' not in cookie
    assert response.headers['Strict-Transport-Security'].startswith('max-age=')

def test_runtime_role_cannot_change_account_role(app_client):
    from app.main import pool
    with pytest.raises(InsufficientPrivilege), pool.connection() as conn:
        conn.execute("UPDATE users SET role='tutor' WHERE false")
