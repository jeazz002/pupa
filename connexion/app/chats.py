from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, StringConstraints
from typing import Annotated
from .main import pool, session

router = APIRouter(prefix='/api/chats')

class Message(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]

def members(peer: int, user=Depends(session)):
    pair = (user['id'], peer) if user['role'] == 'tutor' else (peer, user['id'])
    with pool.connection() as conn:
        if not conn.execute('SELECT 1 FROM tutor_students WHERE tutor_id=%s AND student_id=%s', pair).fetchone():
            raise HTTPException(404, 'Диалог не найден.')
    return pair

@router.get('/{peer}')
def history(pair=Depends(members), before: int | None = Query(None, gt=0)):
    with pool.connection() as conn:
        rows = conn.execute('SELECT id,sender_id,text,created_at FROM messages WHERE tutor_id=%s AND student_id=%s AND (%s::bigint IS NULL OR id<%s) ORDER BY id DESC LIMIT 100', (*pair,before,before)).fetchall()
    return rows[::-1]

@router.post('/{peer}', status_code=201)
def send(message: Message, pair=Depends(members), user=Depends(session)):
    with pool.connection() as conn:
        return conn.execute('INSERT INTO messages(tutor_id,student_id,sender_id,text) VALUES (%s,%s,%s,%s) RETURNING id', (*pair,user['id'],message.text)).fetchone()
