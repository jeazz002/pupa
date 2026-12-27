"""Authenticated chat API using connexion's shared database and sessions."""

import asyncio
from collections import deque
import json
import logging
import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field

from .security import decrypt
from .files import attachment_view, check_quota, download_response, read_upload, validate_file

logger = logging.getLogger(__name__)
MAX_ID = 9223372036854775807
Id = Annotated[int, Field(gt=0, le=MAX_ID)]
PathId = Annotated[int, Path(gt=0, le=MAX_ID)]
MAX_TYPING_EVENT_BYTES = 512


class ChatCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    # Other participants only. The current user is added by the server.
    user_ids: list[Id] = Field(min_length=1, max_length=99)


class MessageText(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: str = Field(max_length=4000)


def check_chat_access(conn, chat_id, user_id):
    if not conn.execute('SELECT 1 FROM chats WHERE id=%s', (chat_id,)).fetchone():
        raise HTTPException(404, 'Чат не найден.')
    if not conn.execute('SELECT 1 FROM chat_members WHERE chat_id=%s AND user_id=%s',
                        (chat_id, user_id)).fetchone():
        raise HTTPException(403, 'Пользователь не состоит в чате.')


def check_message_access(conn, message_id, user_id, *, owner=False):
    # Lock the target until the transaction finishes (edit/delete/read).
    # A non-member cannot interact with a message, even if they know its ID.
    lock = 'UPDATE' if owner else 'SHARE'
    row = conn.execute(f'SELECT chat_id, sender_id FROM messages WHERE id=%s FOR {lock}',
                       (message_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'Сообщение не найдено.')
    check_chat_access(conn, row['chat_id'], user_id)
    if owner and row['sender_id'] != user_id:
        raise HTTPException(403, 'Сообщение принадлежит другому пользователю.')
    return row['chat_id']


def message_view(row):
    return {
        'message_id': row['id'],
        'text': row['text'],
        'sender_id': row['sender_id'],
        'sender_name': decrypt(row['name_encrypted'], 'name') if row['name_encrypted'] else None,
        'send_time': row['created_at'],
        'attachment': attachment_view(row),
        **({'read_by': row['read_by']} if 'read_by' in row else {}),
    }


def validate_text(text):
    if not text.strip():
        raise HTTPException(400, 'Сообщение не может быть пустым.')
    if '\x00' in text:
        raise HTTPException(400, 'Сообщение содержит недопустимый символ.')


def parse_typing_event(raw):
    if not isinstance(raw, str) or len(raw) > MAX_TYPING_EVENT_BYTES:
        return None
    try:
        if len(raw.encode('utf-8')) > MAX_TYPING_EVENT_BYTES:
            return None
        event = json.loads(raw)
    except (UnicodeEncodeError, json.JSONDecodeError):
        return None
    if (not isinstance(event, dict) or set(event) != {'type', 'is_typing'}
            or event['type'] != 'typing' or type(event['is_typing']) is not bool):
        return None
    return event['is_typing']


def build_chat_router(pool, session, get_session_user, cookie_name, origin):
    router = APIRouter(prefix='/api', tags=['chats'])
    # One-process event delivery, as in the standalone prototype.
    connections: dict[int, dict[WebSocket, int]] = {}

    def socket_user(websocket, chat_id):
        user = get_session_user(websocket.cookies.get(cookie_name, ''))
        if not user['email_verified_at']:
            raise HTTPException(403, 'Подтвердите электронную почту.')
        with pool.connection() as conn:
            check_chat_access(conn, chat_id, user['id'])
        return user['id']

    def disconnect(chat_id, websocket):
        room = connections.get(chat_id)
        if room is not None:
            room.pop(websocket, None)
            if not room:
                connections.pop(chat_id, None)

    async def close_socket(chat_id, websocket, code):
        disconnect(chat_id, websocket)
        try:
            await asyncio.wait_for(websocket.close(code=code), timeout=1)
        except Exception:
            pass

    async def broadcast(chat_id, event):
        for websocket, user_id in list(connections.get(chat_id, {}).items()):
            try:
                # Re-check the session and membership before delivering private data.
                if await run_in_threadpool(socket_user, websocket, chat_id) != user_id:
                    raise HTTPException(403)
                await asyncio.wait_for(websocket.send_json(jsonable_encoder(event)), timeout=5)
            except HTTPException:
                await close_socket(chat_id, websocket, 1008)
            except Exception:
                logger.warning('Chat event delivery failed for chat %s', chat_id, exc_info=True)
                await close_socket(chat_id, websocket, 1011)

    @router.websocket('/ws/chats/{chat_id}')
    async def chat_websocket(websocket: WebSocket, chat_id: PathId):
        # Cookies alone do not authenticate the origin of a WebSocket handshake.
        if websocket.headers.get('origin') != origin:
            await websocket.close(code=1008)
            return
        try:
            user_id = await run_in_threadpool(socket_user, websocket, chat_id)
        except HTTPException:
            await websocket.close(code=1008)
            return
        await websocket.accept()
        connections.setdefault(chat_id, {})[websocket] = user_id
        recent_events = deque()
        try:
            while True:
                frame = await websocket.receive()
                if frame['type'] == 'websocket.disconnect':
                    break
                # Limit ephemeral events per connection; they never reach the DB.
                now = time.monotonic()
                while recent_events and now - recent_events[0] >= 1:
                    recent_events.popleft()
                if len(recent_events) >= 20:
                    await close_socket(chat_id, websocket, 1008)
                    break
                recent_events.append(now)
                if await run_in_threadpool(socket_user, websocket, chat_id) != user_id:
                    raise HTTPException(403)
                state = parse_typing_event(frame.get('text'))
                if state is None:
                    await asyncio.wait_for(websocket.send_json({'type': 'error', 'code': 'invalid_typing_event'}), timeout=5)
                else:
                    await broadcast(chat_id, {'type': 'typing', 'chat_id': chat_id,
                                              'user_id': user_id, 'is_typing': state})
        except HTTPException:
            await close_socket(chat_id, websocket, 1008)
        except WebSocketDisconnect:
            pass
        except (OSError, RuntimeError, TimeoutError):
            await close_socket(chat_id, websocket, 1011)
        finally:
            disconnect(chat_id, websocket)

    @router.post('/chats', status_code=201)
    def create_chat(data: ChatCreate, user=Depends(session)):
        user_id, others = user['id'], data.user_ids
        if len(set(others)) != len(others) or user_id in others:
            raise HTTPException(400, 'Укажите других участников без повторов.')
        # Tutors can create a room with their linked students; students can
        # create a direct chat with one of their linked tutors.
        if user['role'] == 'student' and len(others) != 1:
            raise HTTPException(403, 'Ученик может создать чат с одним своим репетитором.')
        query = ('SELECT student_id AS id FROM tutor_students WHERE tutor_id=%s'
                 if user['role'] == 'tutor' else
                 'SELECT tutor_id AS id FROM tutor_students WHERE student_id=%s')
        with pool.connection() as conn:
            linked = {row['id'] for row in conn.execute(query, (user_id,)).fetchall()}
            if not set(others) <= linked:
                raise HTTPException(403, 'Можно добавить только связанных с вами пользователей.')
            chat_id = conn.execute('INSERT INTO chats DEFAULT VALUES RETURNING id').fetchone()['id']
            with conn.cursor() as cursor:
                cursor.executemany('INSERT INTO chat_members(chat_id,user_id) VALUES (%s,%s)',
                                   [(chat_id, member_id) for member_id in [user_id, *others]])
        return {'chat_id': chat_id}

    @router.get('/chats')
    def list_chats(user=Depends(session)):
        user_id = user['id']
        with pool.connection() as conn:
            rows = conn.execute('''
                SELECT cm.chat_id, (
                    SELECT COUNT(*) FROM messages m
                    WHERE m.chat_id=cm.chat_id AND m.sender_id IS DISTINCT FROM cm.user_id
                      AND NOT EXISTS (SELECT 1 FROM message_reads r WHERE r.message_id=m.id AND r.user_id=cm.user_id)
                ) AS unread_count, last_message.*
                FROM chat_members cm
                LEFT JOIN LATERAL (
                    SELECT m.id, m.text, m.sender_id, u.name_encrypted, m.created_at,
                           f.id AS file_id, f.filename, f.media_type, f.size_bytes
                    FROM messages m LEFT JOIN users u ON u.id=m.sender_id
                    LEFT JOIN message_files f ON f.message_id=m.id
                    WHERE m.chat_id=cm.chat_id ORDER BY m.id DESC LIMIT 1
                ) last_message ON true
                WHERE cm.user_id=%s ORDER BY cm.chat_id
            ''', (user_id,)).fetchall()
            members = conn.execute('''
                SELECT member.chat_id, u.id, u.role, u.name_encrypted
                FROM chat_members mine
                JOIN chat_members member ON member.chat_id=mine.chat_id
                JOIN users u ON u.id=member.user_id
                WHERE mine.user_id=%s ORDER BY member.chat_id, u.id
            ''', (user_id,)).fetchall()
        by_chat = {}
        for member in members:
            by_chat.setdefault(member['chat_id'], []).append({
                'id': member['id'], 'name': decrypt(member['name_encrypted'], 'name'),
                'role': member['role'],
            })
        return {'user_id': user_id, 'chats': [row['chat_id'] for row in rows], 'chat_details': [
            {'chat_id': row['chat_id'], 'unread_count': row['unread_count'],
             'members': by_chat.get(row['chat_id'], []),
             'last_message': message_view(row) if row['id'] is not None else None}
            for row in rows]}

    @router.get('/chats/{chat_id}/messages')
    def get_messages(chat_id: PathId, user=Depends(session),
                     limit: Annotated[int, Query(ge=1, le=100)] = 50,
                     before_id: Annotated[int | None, Query(gt=0, le=MAX_ID)] = None):
        with pool.connection() as conn:
            check_chat_access(conn, chat_id, user['id'])
            rows = conn.execute('''
                WITH page AS (
                    SELECT id, text, sender_id, created_at FROM messages
                    WHERE chat_id=%s AND (%s::bigint IS NULL OR id<%s::bigint)
                    ORDER BY id DESC LIMIT %s
                )
                SELECT page.*, u.name_encrypted, f.id AS file_id, f.filename, f.media_type, f.size_bytes, COALESCE(
                    ARRAY_AGG(r.user_id ORDER BY r.user_id) FILTER (WHERE r.user_id IS NOT NULL), ARRAY[]::bigint[]
                ) AS read_by
                FROM page LEFT JOIN users u ON u.id=page.sender_id
                LEFT JOIN message_reads r ON r.message_id=page.id
                LEFT JOIN message_files f ON f.message_id=page.id
                GROUP BY page.id, page.text, page.sender_id, page.created_at, u.name_encrypted,
                         f.id, f.filename, f.media_type, f.size_bytes
                ORDER BY page.id DESC
            ''', (chat_id, before_id, before_id, limit + 1)).fetchall()
        has_more = len(rows) > limit
        rows = rows[:limit]
        return {'chat_id': chat_id, 'messages': [message_view(row) for row in reversed(rows)],
                'has_more': has_more, 'next_before_id': rows[-1]['id'] if has_more else None}

    def save_message(chat_id, user, text):
        validate_text(text)
        with pool.connection() as conn:
            check_chat_access(conn, chat_id, user['id'])
            row = conn.execute('''INSERT INTO messages(chat_id,sender_id,text) VALUES (%s,%s,%s)
                RETURNING id, sender_id, text, created_at''', (chat_id, user['id'], text)).fetchone()
        return message_view({**row, 'name_encrypted': user['name_encrypted'], 'read_by': []})

    @router.post('/chats/{chat_id}/messages', status_code=201)
    async def send_message(chat_id: PathId, data: MessageText, user=Depends(session)):
        message = await run_in_threadpool(save_message, chat_id, user, data.text)
        await broadcast(chat_id, {'type': 'message_created', 'chat_id': chat_id, **message})
        return message

    def check_upload_access(chat_id, user_id):
        with pool.connection() as conn:
            check_chat_access(conn, chat_id, user_id)

    def save_file_message(chat_id, user, filename, data):
        media_type = validate_file(filename, data)
        with pool.connection() as conn:
            check_chat_access(conn, chat_id, user['id'])
            check_quota(conn, chat_id, user['id'], len(data))
            message = conn.execute('''INSERT INTO messages(chat_id,sender_id,text) VALUES (%s,%s,%s)
                RETURNING id, sender_id, text, created_at''', (chat_id, user['id'], filename)).fetchone()
            attachment = conn.execute('''INSERT INTO message_files(message_id,filename,media_type,size_bytes,content)
                VALUES (%s,%s,%s,%s,%s) RETURNING id AS file_id, filename, media_type, size_bytes''',
                (message['id'], filename, media_type, len(data), data)).fetchone()
        return message_view({**message, **attachment, 'name_encrypted': user['name_encrypted'], 'read_by': []})

    @router.post('/chats/{chat_id}/files', status_code=201)
    async def upload_file(chat_id: PathId, request: Request, user=Depends(session)):
        # Authenticate and check membership before reading the potentially large body.
        await run_in_threadpool(check_upload_access, chat_id, user['id'])
        filename, data = await read_upload(request)
        message = await run_in_threadpool(save_file_message, chat_id, user, filename, data)
        await broadcast(chat_id, {'type': 'message_created', 'chat_id': chat_id, **message})
        return message

    @router.get('/chats/{chat_id}/files')
    def list_files(chat_id: PathId, user=Depends(session),
                   limit: Annotated[int, Query(ge=1, le=100)] = 50,
                   before_id: Annotated[int | None, Query(gt=0, le=MAX_ID)] = None):
        with pool.connection() as conn:
            check_chat_access(conn, chat_id, user['id'])
            rows = conn.execute('''SELECT f.id AS file_id, f.filename, f.media_type, f.size_bytes,
                    m.id AS message_id, m.sender_id, m.created_at
                FROM message_files f JOIN messages m ON m.id=f.message_id
                WHERE m.chat_id=%s AND (%s::bigint IS NULL OR f.id<%s::bigint)
                ORDER BY f.id DESC LIMIT %s''', (chat_id, before_id, before_id, limit + 1)).fetchall()
        has_more = len(rows) > limit
        rows = rows[:limit]
        return {'chat_id': chat_id, 'files': [
                    {**attachment_view(row), 'message_id': row['message_id'],
                     'sender_id': row['sender_id'], 'send_time': row['created_at']}
                    for row in rows],
                'has_more': has_more, 'next_before_id': rows[-1]['file_id'] if has_more else None}

    @router.get('/files/{file_id}')
    def download_file(file_id: PathId, user=Depends(session)):
        # The membership join also prevents loading private file bytes for outsiders.
        with pool.connection() as conn:
            row = conn.execute('''SELECT f.filename, f.content FROM message_files f
                JOIN messages m ON m.id=f.message_id
                JOIN chat_members cm ON cm.chat_id=m.chat_id AND cm.user_id=%s
                WHERE f.id=%s''', (user['id'], file_id)).fetchone()
        if row is None:
            raise HTTPException(404, 'Файл не найден.')
        return download_response(row['filename'], row['content'])

    def change_message(message_id, user_id, text=None):
        if text is not None:
            validate_text(text)
        with pool.connection() as conn:
            chat_id = check_message_access(conn, message_id, user_id, owner=True)
            if text is None:
                conn.execute('DELETE FROM messages WHERE id=%s', (message_id,))
            else:
                conn.execute('UPDATE messages SET text=%s WHERE id=%s', (text, message_id))
        return chat_id

    @router.patch('/messages/{message_id}')
    async def edit_message(message_id: PathId, data: MessageText, user=Depends(session)):
        chat_id = await run_in_threadpool(change_message, message_id, user['id'], data.text)
        result = {'message_id': message_id, 'text': data.text}
        await broadcast(chat_id, {'type': 'message_edited', 'chat_id': chat_id, **result})
        return result

    @router.delete('/messages/{message_id}')
    async def delete_message(message_id: PathId, user=Depends(session)):
        chat_id = await run_in_threadpool(change_message, message_id, user['id'])
        await broadcast(chat_id, {'type': 'message_deleted', 'chat_id': chat_id, 'message_id': message_id})
        return {'message_id': message_id, 'deleted': True}

    def save_read(message_id, user_id):
        with pool.connection() as conn:
            chat_id = check_message_access(conn, message_id, user_id)
            inserted = conn.execute('''INSERT INTO message_reads(message_id,user_id) VALUES (%s,%s)
                ON CONFLICT DO NOTHING RETURNING user_id''', (message_id, user_id)).fetchone()
        return chat_id, inserted is not None

    @router.post('/messages/{message_id}/read')
    async def read_message(message_id: PathId, user=Depends(session)):
        chat_id, inserted = await run_in_threadpool(save_read, message_id, user['id'])
        result = {'message_id': message_id, 'user_id': user['id'], 'read': True}
        if inserted:
            await broadcast(chat_id, {'type': 'message_read', 'chat_id': chat_id, **result})
        return result

    return router
