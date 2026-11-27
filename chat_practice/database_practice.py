import os
import psycopg

conn = psycopg.connect(
    host="127.0.0.1",
    port=5433,
    dbname="tutor_practice",
    user="postgres",
    password=os.environ["POSTGRES_PASSWORD"]
)

cursor = conn.cursor()

cursor.execute(
    "SELECT text FROM messages WHERE chat_id = %s ORDER BY id",
    (7,)
)

rows = cursor.fetchall()
messages = [row[0] for row in rows]

print(messages)

cursor.close()
conn.close()