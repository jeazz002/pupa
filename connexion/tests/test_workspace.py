from urllib.parse import parse_qs, urlparse
from fastapi.testclient import TestClient
from tests.test_auth import register

def test_connected_workspace(app_client):
    from app.main import app
    tutor, _ = register(app_client)
    tutor_id = tutor.json()['user']['id']
    invite = app_client.post('/api/invitations').json()['url']
    student = TestClient(app, headers={'Origin':'http://localhost:8000','X-App-Request':'1'})
    account, _ = register(student, role='student', invitation=parse_qs(urlparse(invite).fragment)['invite'][0])
    student_id = account.json()['user']['id']
    lesson = app_client.post('/lessons', json={'student_id':student_id,'subject':'Физика','date':'2030-10-10','time':'12:00'})
    assert lesson.status_code == 201, lesson.text
    assert student.get('/lessons').json()[0]['id'] == lesson.json()['id']
    task = app_client.post('/homeworks', json={'lesson_id':lesson.json()['id'],'title':'Задача','description':'Решите','deadline':'2030-10-12T12:00:00Z'})
    assert task.status_code == 201, task.text
    url = f"/homeworks/{task.json()['id']}/submission"
    assert student.post(url,json={'answer_text':'Ответ'}).status_code == 201
    assert student.patch(url,json={'teacher_comment':'Проверено'}).status_code == 403
    assert app_client.patch(url,json={'teacher_comment':'Проверено'}).status_code == 200
    assert app_client.post(f'/api/chats/{student_id}',json={'text':'Привет'}).status_code == 201
    assert student.get(f'/api/chats/{tutor_id}').json()[0]['text'] == 'Привет'
    other = TestClient(app, headers={'Origin':'http://localhost:8000','X-App-Request':'1'})
    register(other)
    assert other.get('/lessons').json() == other.get('/homeworks').json() == []
    assert other.get('/api/chats/recent').json() == []
    assert student.get('/api/chats/recent').json()[0]['peer'] == tutor_id
    assert student.post(f'/api/chats/{tutor_id}', json={'text':'Ответ'}).status_code == 201
    recent = app_client.get('/api/chats/recent').json()
    assert len(recent) == 1 and recent[0]['peer'] == student_id and recent[0]['text'] == 'Ответ'
    earlier = app_client.get(f"/api/chats/{student_id}?before={recent[0]['id']}").json()
    assert [row['text'] for row in earlier] == ['Привет']
    assert other.get(f'/api/chats/{student_id}').status_code == 404
    assert other.get(f"/homeworks/{task.json()['id']}").status_code == 404

    import base64
    raw = ("Решение\n" * 3000).encode()
    files = [{"name": "пример.txt", "data": base64.b64encode(raw).decode()}]
    created = app_client.post('/homeworks', json={
        'lesson_id': lesson.json()['id'], 'title': 'Вложения',
        'deadline': '2030-10-12T12:00:00Z', 'files': files,
    })
    assert created.status_code == 201, created.text[:200]
    task_url = f"/homeworks/{created.json()['id']}"
    submission_url = task_url + "/submission"
    assert student.post(submission_url, json={'files': files}).status_code == 201
    assert app_client.patch(submission_url, json={'files': files}).status_code == 200
    detail = student.get(task_url).json()
    attachments = detail['files'] + detail['submission']['files']
    assert {f['kind'] for f in attachments} == {'task', 'answer', 'review'}
    for attachment in attachments:
        path = task_url + '/files/' + str(attachment['id'])
        assert student.get(path).content == app_client.get(path).content == raw
        assert other.get(path).status_code == 404

    share = f"/api/chats/homework/{created.json()['id']}"
    assert other.post(share).status_code == 404
    assert app_client.post(share).json() == {'peer': student_id}
    assert student.get(f'/api/chats/{tutor_id}').json()[-1]['text'].endswith(
        f"/homework?task={created.json()['id']}")
    assert student.post(share).json() == {'peer': tutor_id}

    chat = f'/api/chats/{student_id}'
    inbox = f'/api/chats/{tutor_id}'
    sent = app_client.post(chat, json={'file': files[0]})
    assert sent.status_code == 201
    mid = sent.json()['id']
    assert student.get(inbox + f'/files/{mid}').content == raw
    assert other.get(chat + f'/files/{mid}').status_code == 404
    assert app_client.post(chat + '/seen', json=[mid]).status_code == 200
    assert app_client.get(chat).json()[-1]['seen'] is False
    assert student.post(inbox + '/seen', json=[mid]).status_code == 200
    assert app_client.get(chat).json()[-1]['seen'] is True
    assert student.post(inbox, json={'text':'Файл', 'file':files[0]}).status_code == 201
    assert app_client.post(chat, json={'file':{'name':'bad.jpg','data':'AAAA'}}).status_code == 422
