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
    assert other.get(f'/api/chats/{student_id}').status_code == 404
    assert other.get(f"/homeworks/{task.json()['id']}").status_code == 404
