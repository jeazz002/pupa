import asyncio
import json
import logging
import os
from typing import Annotated
from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel
import psycopg

app = FastAPI()
logger = logging.getLogger(__name__)


class ConnectionManager:
    def __init__(self):
        self.connections: dict[int, list[WebSocket]] = {}

    async def connect(self, chat_id: int, websocket: WebSocket):
        await websocket.accept()
        self.connections.setdefault(chat_id, []).append(websocket)

    def disconnect(self, chat_id: int, websocket: WebSocket):
        connections = self.connections.get(chat_id)
        if connections is None:
            return

        if websocket in connections:
            connections.remove(websocket)

        if not connections:
            self.connections.pop(chat_id, None)

    async def broadcast(self, chat_id: int, data: dict):
        for websocket in list(self.connections.get(chat_id, [])):
            try:
                await asyncio.wait_for(websocket.send_json(data), timeout=5)
            except Exception:
                logger.warning("WebSocket send failed for chat %s", chat_id, exc_info=True)
                self.disconnect(chat_id, websocket)
                try:
                    await asyncio.wait_for(websocket.close(code=1011), timeout=1)
                except Exception:
                    pass


manager = ConnectionManager()

class Message(BaseModel):
    text: str
    sender_id: int

class ChatCreate(BaseModel):
    user_ids: list[int]

class MessageEdit(BaseModel):
    user_id: int
    text: str

def get_connection():
    return psycopg.connect(
        host="127.0.0.1",
        port=5433,
        dbname="tutor_practice",
        user="postgres",
        password=os.environ["POSTGRES_PASSWORD"]
    )

def check_chat_member(cursor, user_id, chat_id):
    cursor.execute(
            "SELECT * FROM chat_members WHERE chat_id = %s and user_id = %s",
            (chat_id, user_id)
        )
    
    if cursor.fetchone() is None:
        raise HTTPException(status_code=403, detail="Пользователь не состоит в чате")

def check_chat_exists(cursor, chat_id):
    cursor.execute(
        "SELECT id FROM chats WHERE id = %s",
        (chat_id,)
    )

    if cursor.fetchone() is None:
        raise HTTPException(status_code=404, detail="Чат не найден")

def check_senderID_exists(cursor, sender_id):
    cursor.execute(
            "SELECT id FROM users WHERE id = %s",
            (sender_id,)
        )

    if cursor.fetchone() is None:
            raise HTTPException(status_code=404, detail="Пользователь не найден")

def validate_chat_access(chat_id: int, user_id: int):
    with get_connection() as conn:
        with conn.cursor() as cursor:
            check_chat_exists(cursor, chat_id)
            check_chat_member(cursor, user_id, chat_id)


MAX_TYPING_EVENT_BYTES = 512


def parse_typing_event(raw: str | None) -> bool | None:
    """Return a boolean typing state, or None for an invalid event."""
    if raw is None or len(raw) > MAX_TYPING_EVENT_BYTES:
        return None

    try:
        if len(raw.encode("utf-8")) > MAX_TYPING_EVENT_BYTES:
            return None
        event = json.loads(raw)
    except (json.JSONDecodeError, UnicodeEncodeError):
        return None

    if (
        not isinstance(event, dict)
        or set(event) != {"type", "is_typing"}
        or event["type"] != "typing"
        or type(event["is_typing"]) is not bool
    ):
        return None

    return event["is_typing"]


@app.websocket("/ws/chats/{chat_id}")
async def chat_websocket(websocket: WebSocket, chat_id: int, user_id: int):
    try:
        await run_in_threadpool(validate_chat_access, chat_id, user_id)
    except HTTPException:
        await websocket.close(code=1008)
        return

    await manager.connect(chat_id, websocket)

    try:
        while True:
            # Messages still go through POST. WebSocket handles ephemeral events.
            frame = await websocket.receive()
            if frame["type"] == "websocket.disconnect":
                break

            is_typing = parse_typing_event(frame.get("text"))
            if is_typing is None:
                # Reject malformed, oversized, binary, and unsupported events
                # only to the sender; a valid connection can continue working.
                try:
                    await asyncio.wait_for(websocket.send_json({
                        "type": "error",
                        "code": "invalid_typing_event"
                    }), timeout=5)
                except (WebSocketDisconnect, OSError, RuntimeError, TimeoutError):
                    break
                continue

            # Never trust a user_id/chat_id in client-supplied JSON. These are
            # fixed for this connection after the membership check above.
            await manager.broadcast(chat_id, {
                "type": "typing",
                "chat_id": chat_id,
                "user_id": user_id,
                "is_typing": is_typing
            })
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(chat_id, websocket)


@app.post("/chats")
def create_chat(chat_data: ChatCreate):
    if not chat_data.user_ids:
        raise HTTPException(
            status_code=400,
            detail="Список участников не может быть пустым"
        )

    if len(chat_data.user_ids) != len(set(chat_data.user_ids)):
        raise HTTPException(
            status_code=400,
            detail="ID участников не должны повторяться"
        )
    
    with get_connection() as conn:
        with conn.cursor() as cursor:
            for user_id in chat_data.user_ids:
                check_senderID_exists(cursor, user_id)

            cursor.execute(
                "INSERT INTO chats DEFAULT VALUES RETURNING id"
            )
            chat = cursor.fetchone()

            chat_id = chat[0]

            for user_id in chat_data.user_ids:
                cursor.execute(
                    "INSERT INTO chat_members (chat_id, user_id) VALUES (%s, %s)",
                    (chat_id, user_id)
                )

    return {"chat_id": chat_id}   

@app.get("/chats/{chat_id}/messages")
def get_chat_messages(
    chat_id: int,
    user_id: int,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    before_id: Annotated[int | None, Query(ge=1, le=9223372036854775807)] = None,
):
    with get_connection() as conn:
        with conn.cursor() as cursor:
            check_chat_exists(cursor, chat_id)
            check_chat_member(cursor, user_id, chat_id)

            cursor.execute(
                """
                WITH page AS (
                    SELECT id, text, sender_id, created_at
                    FROM messages
                    WHERE chat_id = %s
                      AND (%s::bigint IS NULL OR id < %s::bigint)
                    ORDER BY id DESC
                    LIMIT %s
                )
                SELECT page.id, page.text, users.username, page.created_at,
                       COALESCE(
                           ARRAY_AGG(message_reads.user_id ORDER BY message_reads.user_id)
                           FILTER (WHERE message_reads.user_id IS NOT NULL),
                           ARRAY[]::INT[]
                       ) AS read_by
                FROM page
                LEFT JOIN users ON page.sender_id = users.id
                LEFT JOIN message_reads ON page.id = message_reads.message_id
                GROUP BY page.id, page.text, users.username, page.created_at
                ORDER BY page.id DESC
                """,
                (chat_id, before_id, before_id, limit + 1)
            )
            rows = cursor.fetchall()

    has_more = len(rows) > limit
    rows = rows[:limit]
    next_before_id = rows[-1][0] if has_more else None
    # Fetch newest first, then present the page in chronological order.
    rows.reverse()

    messages = [
        {
            "message_id": row[0],
            "text": row[1],
            "username": row[2],
            "send_time": row[3],
            "read_by": row[4]
        }
        for row in rows
    ]

    return {
        "chat_id": chat_id,
        "messages": messages,
        "has_more": has_more,
        "next_before_id": next_before_id
    }

def save_message(chat_id: int, message: Message):
    if not message.text.strip():
        raise HTTPException(
            status_code=400,
            detail="Сообщение не может быть пустым"
        )

    with get_connection() as conn:
        with conn.cursor() as cursor:
            check_chat_exists(cursor, chat_id)
            check_senderID_exists(cursor, message.sender_id)
            check_chat_member(cursor, message.sender_id, chat_id)

            cursor.execute(
                """
                INSERT INTO messages (chat_id, text, sender_id)
                VALUES (%s, %s, %s)
                RETURNING id, created_at
                """,
                (chat_id, message.text, message.sender_id)
            )
            message_id, created_at = cursor.fetchone()

            cursor.execute(
                "SELECT username FROM users WHERE id = %s",
                (message.sender_id,)
            )
            username = cursor.fetchone()[0]

    # The connection context commits before the event is returned.
    return {
        "type": "message_created",
        "chat_id": chat_id,
        "message_id": message_id,
        "sender_id": message.sender_id,
        "text": message.text,
        "username": username,
        "send_time": created_at,
        "read_by": []
    }


@app.post("/chats/{chat_id}/messages")
async def send_message(chat_id: int, message: Message):
    data = await run_in_threadpool(save_message, chat_id, message)
    await manager.broadcast(chat_id, jsonable_encoder(data))
    return {"text": message.text}


@app.get("/users/{user_id}/chats")
def get_user_chats(user_id: int):
    with get_connection() as conn:
        with conn.cursor() as cursor:
            check_senderID_exists(cursor, user_id)
            cursor.execute(
                """
                SELECT cm.chat_id,
                    (
                        SELECT COUNT(*)
                        FROM messages AS m
                        WHERE m.chat_id = cm.chat_id
                          AND m.sender_id IS DISTINCT FROM cm.user_id
                          AND NOT EXISTS (
                              SELECT 1 FROM message_reads AS mr
                              WHERE mr.message_id = m.id
                                AND mr.user_id = cm.user_id
                          )
                    ) AS unread_count,
                    last_message.id,
                    last_message.text,
                    last_message.sender_id,
                    last_message.username,
                    last_message.created_at
                FROM chat_members AS cm
                LEFT JOIN LATERAL (
                    SELECT m.id, m.text, m.sender_id, u.username, m.created_at
                    FROM messages AS m
                    LEFT JOIN users AS u ON u.id = m.sender_id
                    WHERE m.chat_id = cm.chat_id
                    ORDER BY m.id DESC
                    LIMIT 1
                ) AS last_message ON TRUE
                WHERE cm.user_id = %s
                ORDER BY cm.chat_id
                """,
                (user_id,)
            )
            rows = cursor.fetchall()

    return {
        "user_id": user_id,
        "chats": [row[0] for row in rows],
        "chat_details": [
            {
                "chat_id": row[0],
                "unread_count": row[1],
                "last_message": {
                    "message_id": row[2],
                    "text": row[3],
                    "sender_id": row[4],
                    "username": row[5],
                    "send_time": row[6]
                } if row[2] is not None else None
            }
            for row in rows
        ]
    }


def check_message_owner(cursor, message_id, user_id):
    cursor.execute(
        "SELECT sender_id FROM messages WHERE id = %s FOR UPDATE",
        (message_id,)
    )
    row = cursor.fetchone()

    if row is None:
        raise HTTPException(status_code=404, detail="Сообщение не найдено")

    if row[0] != user_id:
        raise HTTPException(status_code=403, detail="Сообщение принадлежит другому пользователю")


def update_message_in_db(message_id: int, message: MessageEdit):
    if not message.text.strip():
        raise HTTPException(status_code=400, detail="Сообщение не может быть пустым")

    with get_connection() as conn:
        with conn.cursor() as cursor:
            check_message_owner(cursor, message_id, message.user_id)
            cursor.execute(
                "UPDATE messages SET text = %s WHERE id = %s RETURNING chat_id",
                (message.text, message_id)
            )
            chat_id = cursor.fetchone()[0]

    return chat_id


@app.patch("/messages/{message_id}")
async def edit_message(message_id: int, message: MessageEdit):
    chat_id = await run_in_threadpool(update_message_in_db, message_id, message)

    await manager.broadcast(chat_id, {
        "type": "message_edited",
        "chat_id": chat_id,
        "message_id": message_id,
        "text": message.text
    })

    return {"message_id": message_id, "text": message.text}


def delete_message_in_db(message_id: int, user_id: int):
    with get_connection() as conn:
        with conn.cursor() as cursor:
            check_message_owner(cursor, message_id, user_id)
            cursor.execute(
                "DELETE FROM messages WHERE id = %s RETURNING chat_id",
                (message_id,)
            )
            chat_id = cursor.fetchone()[0]

    return chat_id


@app.delete("/messages/{message_id}")
async def delete_message(message_id: int, user_id: int):
    chat_id = await run_in_threadpool(delete_message_in_db, message_id, user_id)

    await manager.broadcast(chat_id, {
        "type": "message_deleted",
        "chat_id": chat_id,
        "message_id": message_id
    })

    return {"message_id": message_id, "deleted": True}


def mark_message_read_in_db(message_id: int, user_id: int):
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT chat_id FROM messages WHERE id = %s FOR SHARE",
                (message_id,)
            )
            row = cursor.fetchone()

            if row is None:
                raise HTTPException(status_code=404, detail="Сообщение не найдено")

            chat_id = row[0]
            check_chat_member(cursor, user_id, chat_id)

            cursor.execute(
                """
                INSERT INTO message_reads (message_id, user_id)
                VALUES (%s, %s)
                ON CONFLICT DO NOTHING
                RETURNING user_id
                """,
                (message_id, user_id)
            )
            newly_read = cursor.fetchone() is not None

    return chat_id, newly_read


@app.post("/messages/{message_id}/read")
async def read_message(message_id: int, user_id: int):
    chat_id, newly_read = await run_in_threadpool(
        mark_message_read_in_db, message_id, user_id
    )

    if newly_read:
        await manager.broadcast(chat_id, {
            "type": "message_read",
            "chat_id": chat_id,
            "message_id": message_id,
            "user_id": user_id
        })

    return {"message_id": message_id, "user_id": user_id, "read": True}
