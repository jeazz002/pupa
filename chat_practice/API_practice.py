import os
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
import psycopg

app = FastAPI()

class Message(BaseModel):
    text: str
    sender_id: int

class ChatCreate(BaseModel):
    user_ids: list[int]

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
def get_chat_messages(chat_id: int, user_id: int):
    with get_connection() as conn:
        with conn.cursor() as cursor:
            check_chat_exists(cursor, chat_id)
            check_chat_member(cursor, user_id, chat_id)

            cursor.execute(
                """
                SELECT messages.text, users.username
                FROM messages
                LEFT JOIN users ON messages.sender_id = users.id
                WHERE messages.chat_id = %s
                ORDER BY messages.id
                """,
                (chat_id,)
            )
            rows = cursor.fetchall()

    messages = [
        {"text": row[0], "username": row[1]}
        for row in rows
    ]

    return {
        "chat_id": chat_id,
        "messages": messages
    }

@app.post("/chats/{chat_id}/messages")
def send_message(chat_id: int, message: Message):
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
                "INSERT INTO messages (chat_id, text, sender_id) VALUES (%s, %s, %s)",
                (chat_id, message.text, message.sender_id)
            )

    return {"text": message.text} 