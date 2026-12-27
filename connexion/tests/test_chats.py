"""Exercise the shared API with real authenticated users, not supplied actor IDs."""

import os
import secrets
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from tests.test_auth import register


@pytest.fixture
def participants(app_client):
    from app.main import app
    tutor, _ = register(app_client, name='Репетитор')
    assert tutor.status_code == 200
    invite = app_client.post('/api/invitations')
    assert invite.status_code == 201
    token = parse_qs(urlparse(invite.json()['url']).fragment)['invite'][0]
    headers = {'Origin': os.environ['APP_ORIGIN'], 'X-App-Request': '1'}
    student = TestClient(app, headers=headers)
    outsider = TestClient(app, headers=headers)
    try:
        pupil, _ = register(student, role='student', invitation=token, name='Ученик')
        other, _ = register(outsider, name='Посторонний')
        assert pupil.status_code == other.status_code == 200
        yield (tutor.json()['user']['id'], pupil.json()['user']['id'], other.json()['user']['id'], student, outsider)
    finally:
        student.close()
        outsider.close()


def create_room(client, student_id):
    response = client.post('/api/chats', json={'user_ids': [student_id]})
    assert response.status_code == 201, response.text
    return response.json()['chat_id']


def test_authenticated_creation_and_membership(app_client, participants, db):
    tutor_id, student_id, outsider_id, student, outsider = participants
    assert app_client.post('/api/chats', json={'user_ids': [outsider_id]}).status_code == 403
    assert app_client.post('/api/chats', json={'user_ids': [student_id, student_id]}).status_code == 400
    assert app_client.post('/api/chats', json={'user_ids': [tutor_id]}).status_code == 400
    chat_id = create_room(app_client, student_id)
    rows = db.execute('SELECT user_id FROM chat_members WHERE chat_id=%s ORDER BY user_id', (chat_id,)).fetchall()
    assert {row['user_id'] for row in rows} == {tutor_id, student_id}
    listing = student.get('/api/chats').json()
    assert chat_id in listing['chats']
    details = next(row for row in listing['chat_details'] if row['chat_id'] == chat_id)
    assert {member['id']: member['name'] for member in details['members']} == {
        tutor_id: 'Репетитор', student_id: 'Ученик',
    }
    assert all(set(member) == {'id', 'name', 'role'} for member in details['members'])
    assert chat_id not in outsider.get('/api/chats?user_id=' + str(tutor_id)).json()['chats']
    assert outsider.get(f'/api/chats/{chat_id}/messages?user_id={tutor_id}').status_code == 403
    assert outsider.post(f'/api/chats/{chat_id}/messages', json={'text': 'Чужой чат'}).status_code == 403
    assert student.post('/api/chats', json={'user_ids': [tutor_id]}).status_code == 201


def test_message_actions_use_authenticated_author(app_client, participants):
    tutor_id, student_id, outsider_id, student, outsider = participants
    chat_id = create_room(app_client, student_id)
    url = f'/api/chats/{chat_id}/messages'
    assert app_client.post(url, json={'text': 'Подмена', 'sender_id': student_id}).status_code == 422
    assert app_client.post(url, json={'text': ' '}).status_code == 400
    assert app_client.post(url, json={'text': 'Нет CSRF'}, headers={'X-CSRF-Token': ''}).status_code == 403
    response = app_client.post(url, json={'text': 'Привет!'})
    assert response.status_code == 201, response.text
    message = response.json()
    assert message['sender_id'] == tutor_id and message['sender_name'] == 'Репетитор'
    assert 'login' not in message and 'name_encrypted' not in message
    item_url = f"/api/messages/{message['message_id']}"
    assert student.patch(item_url, json={'text': 'Чужое', 'user_id': tutor_id}).status_code == 422
    assert student.patch(item_url, json={'text': 'Чужое'}).status_code == 403
    assert student.delete(f'{item_url}?user_id={tutor_id}').status_code == 403
    assert outsider.post(f'{item_url}/read?user_id={student_id}').status_code == 403
    details = student.get('/api/chats').json()['chat_details']
    assert next(row for row in details if row['chat_id'] == chat_id)['unread_count'] == 1
    assert student.post(f'{item_url}/read?user_id={outsider_id}').json()['user_id'] == student_id
    assert student.post(f'{item_url}/read').status_code == 200
    assert student.get(url).json()['messages'][0]['read_by'] == [student_id]
    assert next(row for row in student.get('/api/chats').json()['chat_details'] if row['chat_id'] == chat_id)['unread_count'] == 0
    assert app_client.patch(item_url, json={'text': 'Исправлено'}).status_code == 200
    assert student.get(url).json()['messages'][0]['text'] == 'Исправлено'
    assert app_client.delete(item_url).status_code == 200
    assert student.get(url).json()['messages'] == []


def test_pagination(app_client, participants):
    _, student_id, _, student, _ = participants
    chat_id = create_room(app_client, student_id)
    url = f'/api/chats/{chat_id}/messages'
    ids = []
    for i in range(3):
        result = app_client.post(url, json={'text': str(i)})
        assert result.status_code == 201
        ids.append(result.json()['message_id'])
    page = student.get(url, params={'limit': 2}).json()
    assert [row['message_id'] for row in page['messages']] == ids[1:]
    assert page['has_more'] and page['next_before_id'] == ids[1]
    older = student.get(url, params={'limit': 2, 'before_id': page['next_before_id']}).json()
    assert [row['message_id'] for row in older['messages']] == ids[:1]
    assert not older['has_more'] and older['next_before_id'] is None
    assert student.get(url, params={'limit': 101}).status_code == 422


def test_websocket_authentication_and_events(app_client, participants):
    from app.main import COOKIE, WS_ORIGIN
    csp = app_client.get('/').headers['Content-Security-Policy']
    assert f"connect-src 'self' {WS_ORIGIN};" in csp
    tutor_id, student_id, _, student, outsider = participants
    chat_id = create_room(app_client, student_id)
    path = f'/api/ws/chats/{chat_id}'
    student_headers = {'Cookie': f'{COOKIE}={student.cookies[COOKIE]}'}
    outsider_headers = {'Cookie': f'{COOKIE}={outsider.cookies[COOKIE]}'}
    for headers in ({'Origin': 'https://evil.example'}, {'Cookie': ''}, outsider_headers):
        with pytest.raises(WebSocketDisconnect):
            with app_client.websocket_connect(path, headers=headers):
                pass
    with app_client.websocket_connect(path) as tutor_ws, app_client.websocket_connect(path, headers=student_headers) as student_ws:
        student_ws.send_json({'type': 'typing', 'is_typing': True, 'user_id': tutor_id})
        assert student_ws.receive_json()['code'] == 'invalid_typing_event'
        student_ws.send_json({'type': 'typing', 'is_typing': True})
        expected = {'type': 'typing', 'chat_id': chat_id, 'user_id': student_id, 'is_typing': True}
        assert tutor_ws.receive_json() == student_ws.receive_json() == expected
        sent = app_client.post(f'/api/chats/{chat_id}/messages', json={'text': 'Событие'})
        assert sent.status_code == 201
        event = student_ws.receive_json()
        assert event['type'] == 'message_created' and event['sender_id'] == tutor_id
        assert tutor_ws.receive_json() == event
        assert app_client.post('/api/auth/logout').status_code == 204
        tutor_ws.send_json({'type': 'typing', 'is_typing': False})
        with pytest.raises(WebSocketDisconnect):
            tutor_ws.receive_json()


def test_requires_session(app_client):
    assert app_client.get('/api/chats').status_code == 401
    assert app_client.post('/api/chats', json={'user_ids': [1]}).status_code == 401


def test_unverified_account_cannot_use_chats(app_client):
    response = app_client.post('/api/auth/register', json={
        'login': f'unverified_{secrets.token_hex(5)}@example.com',
        'name': 'Неподтверждённый пользователь',
        'password': 'Long disposable test password!',
        'role': 'tutor',
    })
    assert response.status_code == 201
    assert response.json()['verification_required'] is True
    app_client.headers['X-CSRF-Token'] = response.json()['csrf']
    assert app_client.get('/api/chats').status_code == 403
    assert app_client.post('/api/chats', json={'user_ids': [1]}).status_code == 403
    with pytest.raises(WebSocketDisconnect):
        with app_client.websocket_connect('/api/ws/chats/1'):
            pass
