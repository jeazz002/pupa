"""Private attachment workflow on the shared authenticated chat API."""

from io import BytesIO
from urllib.parse import quote
from zipfile import ZipFile

from tests.test_chats import create_room, participants  # pytest fixture
from app import files


def upload(client, chat_id, filename, data, **extra_headers):
    return client.post(f'/api/chats/{chat_id}/files', content=data, headers={
        'Content-Type': 'application/octet-stream', 'X-File-Name': quote(filename, safe=''), **extra_headers,
    })


def test_attachment_message_and_private_download(app_client, participants, db):
    tutor_id, _, _, student, outsider = participants
    chat_id = create_room(app_client, participants[1])
    filename = 'Домашнее задание.pdf'
    data = b'%PDF-1.7\nSynthetic test content\n%%EOF'
    res = upload(app_client, chat_id, filename, data)
    assert res.status_code == 201, res.text
    message = res.json()
    attachment = message['attachment']
    assert message['sender_id'] == tutor_id and message['text'] == filename
    assert attachment['filename'] == filename and attachment['size_bytes'] == len(data)
    assert attachment['media_type'] == 'application/pdf'
    assert 'content' not in attachment
    item_url = attachment['download_url']
    saved = db.execute('SELECT content FROM message_files WHERE id=%s', (attachment['file_id'],)).fetchone()
    assert saved['content'] == data
    result = student.get(item_url)
    assert result.status_code == 200 and result.content == data
    assert result.headers['content-type'] == 'application/octet-stream'
    assert result.headers['content-disposition'].startswith('attachment;')
    assert quote(filename, safe='') in result.headers['content-disposition']
    assert result.headers['cache-control'] == 'no-store'
    assert result.headers['x-content-type-options'] == 'nosniff'
    assert outsider.get(item_url).status_code == 404
    assert outsider.get(f'/api/chats/{chat_id}/files').status_code == 403
    assert upload(outsider, chat_id, filename, data).status_code == 403
    history = student.get(f'/api/chats/{chat_id}/messages').json()['messages']
    assert history[0]['attachment'] == attachment
    details = student.get('/api/chats').json()['chat_details']
    chat = next(row for row in details if row['chat_id'] == chat_id)
    assert chat['unread_count'] == 1 and chat['last_message']['attachment'] == attachment
    item = f"/api/messages/{message['message_id']}"
    assert student.delete(item).status_code == 403
    assert app_client.patch(item, json={'text': 'Задание к уроку'}).status_code == 200
    assert app_client.delete(item).status_code == 200
    assert student.get(item_url).status_code == 404
    assert db.execute('SELECT 1 FROM message_files WHERE id=%s', (attachment['file_id'],)).fetchone() is None
    assert student.get(f'/api/chats/{chat_id}/messages').json()['messages'] == []


def test_upload_format_size_and_security(app_client, participants):
    _, student_id, _, _, _ = participants
    chat_id = create_room(app_client, student_id)
    url = f'/api/chats/{chat_id}/files'
    assert upload(app_client, chat_id, 'a.pdf', b'').status_code == 400
    assert upload(app_client, chat_id, 'a.exe', b'MZ').status_code == 415
    assert upload(app_client, chat_id, '../a.pdf', b'%PDF-1').status_code == 400
    assert upload(app_client, chat_id, 'a\r\n.pdf', b'%PDF-1').status_code == 400
    assert upload(app_client, chat_id, 'a.pdf', b'<html>').status_code == 415
    assert upload(app_client, chat_id, 'a.txt', b'\x00').status_code == 415
    assert upload(app_client, chat_id, 'a.pdf', b'%PDF-1', **{'X-CSRF-Token': ''}).status_code == 403
    assert upload(app_client, chat_id, 'a.pdf', b'%PDF-1', Origin='https://evil.example').status_code == 403
    assert upload(app_client, chat_id, 'a.pdf', b'%PDF-1', **{'Content-Encoding': 'gzip'}).status_code == 415
    assert app_client.post(url, content=b'%PDF-1', headers={'X-File-Name': 'a.pdf', 'Content-Type': 'text/html'}).status_code == 415
    assert upload(app_client, chat_id, 'a.pdf', b'%PDF-1', **{'Content-Length': str(files.MAX_FILE_BYTES + 1)}).status_code == 413
    # HTTP client sends an iterator without Content-Length. The endpoint must
    # enforce the actual number of received bytes, not just the header.
    oversized_chunks = iter([b'%PDF-1', b'x' * files.MAX_FILE_BYTES])
    result = upload(app_client, chat_id, 'big.pdf', oversized_chunks)
    assert result.status_code == 413, result.text
    assert app_client.post(f'/api/chats/{chat_id}/messages', json={'text': 'x' * 17000}).status_code == 413
    assert app_client.get(f'/api/chats/{chat_id}/messages').json()['messages'] == []
    assert app_client.get(url).json()['files'] == []


def test_accepted_file_formats_and_pagination(app_client, participants):
    _, student_id, _, student, _ = participants
    chat_id = create_room(app_client, student_id)
    buf = BytesIO()
    with ZipFile(buf, 'w') as archive:
        archive.writestr('[Content_Types].xml', '<Types/>')
        archive.writestr('word/document.xml', '<document/>')
    samples = [('a.txt', 'Привет'.encode()), ('b.png', b'\x89PNG\r\n\x1a\nTEST'), ('c.docx', buf.getvalue())]
    ids = []
    for name, data in samples:
        res = upload(app_client, chat_id, name, data)
        assert res.status_code == 201, res.text
        ids.append(res.json()['attachment']['file_id'])
    url = f'/api/chats/{chat_id}/files'
    page = student.get(url, params={'limit': 2}).json()
    assert [row['file_id'] for row in page['files']] == ids[:0:-1]
    assert page['has_more'] and page['next_before_id'] == ids[1]
    older = student.get(url, params={'before_id': page['next_before_id']}).json()
    assert [row['file_id'] for row in older['files']] == [ids[0]]
    assert not older['has_more'] and older['next_before_id'] is None
    assert upload(app_client, chat_id, 'wrong.xlsx', buf.getvalue()).status_code == 415
    assert student.get(url, params={'limit': 101}).status_code == 422


def test_storage_quotas_transaction_and_delete(app_client, participants, monkeypatch):
    _, student_id, _, _, _ = participants
    monkeypatch.setattr(files, 'MAX_CHAT_FILE_BYTES', 8)
    monkeypatch.setattr(files, 'MAX_USER_FILE_BYTES', 10)
    chat_id = create_room(app_client, student_id)
    second_chat = create_room(app_client, student_id)
    first = upload(app_client, chat_id, 'first.txt', b'123456')
    assert first.status_code == 201
    assert upload(app_client, chat_id, 'over.txt', b'123').status_code == 413
    assert upload(app_client, second_chat, 'over.txt', b'12345').status_code == 413
    assert app_client.get(f'/api/chats/{second_chat}/messages').json()['messages'] == []
    assert len(app_client.get(f'/api/chats/{chat_id}/messages').json()['messages']) == 1
    assert app_client.delete(f"/api/messages/{first.json()['message_id']}").status_code == 200
    assert upload(app_client, second_chat, 'now.txt', b'12345').status_code == 201


def test_attachment_websocket_event(app_client, participants):
    from app.main import COOKIE
    tutor_id, student_id, _, student, _ = participants
    chat_id = create_room(app_client, student_id)
    path = f'/api/ws/chats/{chat_id}'
    student_headers = {'Cookie': f'{COOKIE}={student.cookies[COOKIE]}'}
    with app_client.websocket_connect(path) as a, app_client.websocket_connect(path, headers=student_headers) as b:
        res = upload(app_client, chat_id, 'lesson.txt', b'Hello!')
        assert res.status_code == 201
        message = res.json()
        expected = {'type': 'message_created', 'chat_id': chat_id, **message}
        assert a.receive_json() == b.receive_json() == expected
        assert message['sender_id'] == tutor_id


def test_files_require_verified_session(app_client):
    assert upload(app_client, 1, 'a.txt', b'a').status_code == 401
    assert app_client.get('/api/files/1').status_code == 401
    assert app_client.get('/api/chats/1/files').status_code == 401
