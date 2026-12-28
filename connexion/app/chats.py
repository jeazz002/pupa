from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, StringConstraints
from typing import Annotated
from .main import pool, session

router = APIRouter(prefix='/api/chats')

from fastapi import Response
from urllib.parse import quote
from .homework_files import Attachment


class Message(BaseModel):
    file: Attachment | None = None
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)] = ""

def members(peer: int, user=Depends(session)):
    pair = (user['id'], peer) if user['role'] == 'tutor' else (peer, user['id'])
    with pool.connection() as conn:
        if not conn.execute('SELECT 1 FROM tutor_students WHERE tutor_id=%s AND student_id=%s', pair).fetchone():
            raise HTTPException(404, 'Диалог не найден.')
    return pair

@router.get('/recent')
def recent(user=Depends(session)):
    own, peer = ('tutor_id', 'student_id') if user['role'] == 'tutor' else ('student_id', 'tutor_id')
    with pool.connection() as conn:
        return conn.execute(f"""
            SELECT ts.{peer} AS peer, last_message.*
            FROM tutor_students ts
            JOIN LATERAL (
                SELECT id, sender_id, left(text, 120) AS text, created_at, seen
                FROM messages
                WHERE tutor_id = ts.tutor_id AND student_id = ts.student_id
                ORDER BY id DESC LIMIT 1
            ) last_message ON true
            WHERE ts.{own} = %s
        """, (user['id'],)).fetchall()


@router.get('/{peer}')
def history(pair=Depends(members), before: int | None = Query(None, gt=0)):
    with pool.connection() as conn:
        rows = conn.execute('SELECT id,sender_id,text,created_at,seen,(SELECT name FROM chat_files WHERE message_id=messages.id) AS filename FROM messages WHERE tutor_id=%s AND student_id=%s AND (%s::bigint IS NULL OR id<%s) ORDER BY id DESC LIMIT 100', (*pair,before,before)).fetchall()
    return rows[::-1]

@router.post('/{peer}', status_code=201)
def send(message: Message, pair=Depends(members), user=Depends(session)):
    if not message.text and not message.file:
        raise HTTPException(422, 'Введите сообщение или выберите файл.')
    try:
        file = message.file.build("answer") if message.file else None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    with pool.connection() as conn:
        row = conn.execute('INSERT INTO messages(tutor_id,student_id,sender_id,text) VALUES (%s,%s,%s,%s) RETURNING id',
                           (*pair, user['id'], message.text or 'Файл · ' + file.name)).fetchone()
        if file:
            conn.execute('INSERT INTO chat_files(message_id,name,content) VALUES (%s,%s,%s)',
                         (row['id'], file.name, file.content))
        return row


@router.post('/{peer}/seen')
def seen(ids: list[int], pair=Depends(members), user=Depends(session)):
    with pool.connection() as conn:
        conn.execute("""UPDATE messages SET seen=true WHERE tutor_id=%s AND student_id=%s
                        AND sender_id<>%s AND NOT seen AND id=ANY(%s)""", (*pair, user['id'], ids))
    return {'ok': True}


@router.get('/{peer}/files/{message_id}')
def download(message_id: int, pair=Depends(members)):
    with pool.connection() as conn:
        file = conn.execute("""SELECT name,content FROM chat_files JOIN messages ON messages.id=message_id
                               WHERE tutor_id=%s AND student_id=%s AND message_id=%s""",
                            (*pair, message_id)).fetchone()
        if not file:
            raise HTTPException(404, 'Файл не найден.')
        return Response(bytes(file['content']), media_type='application/octet-stream', headers={
            'Content-Disposition': "attachment; filename*=UTF-8''" + quote(file['name'], safe=''),
            'Cache-Control': 'private, no-store',
        })


@router.post('/homework/{task_id}', status_code=201)
def share_homework(task_id: int, user=Depends(session)):
    own = 'tutor_id' if user['role'] == 'tutor' else 'student_id'
    with pool.connection() as conn:
        task = conn.execute(f"""
            SELECT h.title, h.deadline, l.tutor_id, l.student_id
            FROM homeworks h JOIN lessons l ON l.id=h.lesson_id
            JOIN tutor_students ts ON ts.tutor_id=l.tutor_id AND ts.student_id=l.student_id
            WHERE h.id=%s AND l.{own}=%s
        """, (task_id, user['id'])).fetchone()
        if not task:
            raise HTTPException(404, 'Задание недоступно.')
        peer = task['student_id'] if own == 'tutor_id' else task['tutor_id']
        text = f"ДЗ · {task['title']}\n{task['deadline'].isoformat()}\n/homework?task={task_id}"
        conn.execute('INSERT INTO messages(tutor_id,student_id,sender_id,text) VALUES (%s,%s,%s,%s)',
                     (task['tutor_id'], task['student_id'], user['id'], text))
        return {'peer': peer}
