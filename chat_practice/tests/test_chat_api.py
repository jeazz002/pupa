"""Integration tests for the real FastAPI routes and disposable PostgreSQL 17.

Run from chat_practice:
    python -B -m unittest discover -s tests -v
The module NEVER uses the application's normal get_connection().
"""
import queue
import secrets
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import psycopg
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

CHAT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CHAT_DIR))
import API_practice as api

LABEL = "com.pupa.chat-test-run"


def docker(*args, timeout=30):
    """Run Docker locally; do not download images or access existing DBs."""
    try:
        result = subprocess.run(
            ["docker", *args], check=True, capture_output=True,
            text=True, timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("Docker is required to run the chat tests.") from exc
    except subprocess.CalledProcessError as exc:
        # Docker's stderr is sufficient for diagnosis; never display arguments
        # (the startup command includes a temporary database password).
        raise RuntimeError(f"Docker command {args[0]} failed: {exc.stderr.strip()}") from None
    return result.stdout.strip()


class ChatAPITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.token = secrets.token_hex(8)
        cls.db_name = f"pupa_test_{cls.token}"
        cls.db_user = f"tester_{cls.token}"
        cls.db_password = secrets.token_hex(24)
        cls.container_name = f"pupa-chat-test-{cls.token}"

        # Fail explicitly if Docker or the local PostgreSQL 17 image is absent.
        # Pulling an image is deliberately left to whoever runs the tests.
        docker("image", "inspect", "postgres:17", "--format", "{{.Id}}")
        cls.addClassCleanup(cls.stop_test_container)
        cls.container_id = docker(
            "run", "--detach", "--rm", "--pull=never",
            "--name", cls.container_name,
            "--label", f"{LABEL}={cls.token}",
            "--tmpfs", "/var/lib/postgresql/data:rw,nosuid,nodev,size=256m",
            "--publish", "127.0.0.1::5432",
            "--env", f"POSTGRES_DB={cls.db_name}",
            "--env", f"POSTGRES_USER={cls.db_user}",
            "--env", f"POSTGRES_PASSWORD={cls.db_password}",
            "postgres:17", timeout=60,
        )
        address = docker("port", cls.container_id, "5432/tcp")
        host, port = address.rsplit(":", 1)
        if host != "127.0.0.1" or int(port) == 5433:
            raise RuntimeError("Refusing to use a non-isolated database port.")
        cls.port = int(port)

        deadline = time.monotonic() + 40
        while True:
            try:
                with cls.connect() as conn:
                    conn.execute((Path(__file__).with_name("schema.sql")).read_text())
                break
            except psycopg.OperationalError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("Disposable PostgreSQL did not become ready.") from None
                time.sleep(0.5)

        # The production connector is replaced for the entire test suite. If
        # the disposable database fails, the test fails; there is no fallback.
        connection_patch = patch.object(api, "get_connection", new=cls.connect)
        connection_patch.start()
        cls.addClassCleanup(connection_patch.stop)

    @classmethod
    def stop_test_container(cls):
        # Even if docker run timed out, reclaim only containers with our
        # unpredictable per-run label; never touch unrelated containers/volumes.
        ids = docker(
            "ps", "-aq", "--no-trunc", "--filter",
            f"label={LABEL}={cls.token}",
        ).splitlines()
        for container_id in ids:
            docker("stop", "--time", "2", container_id)

    @classmethod
    def connect(cls):
        conn = psycopg.connect(
            host="127.0.0.1", port=cls.port,
            dbname=cls.db_name, user=cls.db_user, password=cls.db_password,
            connect_timeout=3, options="-c statement_timeout=5000",
        )
        try:
            database, user, version = conn.execute(
                "SELECT current_database(), current_user, current_setting('server_version_num')"
            ).fetchone()
            if (database, user) != (cls.db_name, cls.db_user) or int(version) // 10000 != 17:
                raise RuntimeError("Unexpected database identity; refusing all writes.")
            return conn
        except BaseException:
            conn.close()
            raise

    def setUp(self):
        # The schema, all records, and every truncate are confined to the
        # verified disposable database. Each test starts from identical data.
        with self.connect() as conn:
            conn.execute(
                "TRUNCATE message_reads, messages, chat_members, chats, users "
                "RESTART IDENTITY CASCADE"
            )
            conn.execute(
                """INSERT INTO users (username) VALUES ('alice'), ('bob'), ('outsider');
                INSERT INTO chats DEFAULT VALUES;
                INSERT INTO chats DEFAULT VALUES;
                INSERT INTO chat_members (chat_id, user_id)
                    VALUES (1, 1), (1, 2), (2, 1), (2, 3);"""
            )
        self.enterContext(patch.object(api, "manager", new=api.ConnectionManager()))
        self.client = self.enterContext(TestClient(api.app))

    def message_count(self):
        with self.connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]

    def success(self, response):
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def page(self, chat_id=1, user_id=1, **params):
        return self.success(self.client.get(
            f"/chats/{chat_id}/messages", params={"user_id": user_id, **params},
        ))

    def send(self, text="hello", sender_id=1, chat_id=1):
        self.assertEqual(self.success(self.client.post(
            f"/chats/{chat_id}/messages",
            json={"text": text, "sender_id": sender_id},
        )), {"text": text})
        return self.page(chat_id, sender_id)["messages"][-1]["message_id"]

    def chat_details(self, user_id):
        data = self.success(self.client.get(f"/users/{user_id}/chats"))
        return {chat["chat_id"]: chat for chat in data["chat_details"]}

    def seed_messages(self, n, chat_id=1):
        ids = []
        with self.connect() as conn:
            for i in range(n):
                ids.append(conn.execute(
                    "INSERT INTO messages (chat_id, text, sender_id) VALUES (%s, %s, 1) RETURNING id",
                    (chat_id, f"message {i + 1}"),
                ).fetchone()[0])
                # Interleave messages from a different chat to make ID gaps.
                if chat_id == 1 and i % 10 == 0:
                    conn.execute(
                        "INSERT INTO messages (chat_id, text, sender_id) VALUES (2, 'other chat', 3)"
                    )
        return ids

    def test_create_chat_persists_members(self):
        result = self.success(self.client.post("/chats", json={"user_ids": [2, 3]}))
        chat_id = result["chat_id"]
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT user_id FROM chat_members WHERE chat_id = %s ORDER BY user_id", (chat_id,)
            ).fetchall()
        self.assertEqual(rows, [(2,), (3,)])
        self.assertEqual(self.page(chat_id, 2)["messages"], [])

    def test_create_chat_invalid_members_is_atomic(self):
        for users, status in [([], 400), ([1, 1], 400), ([1, 999], 404)]:
            with self.subTest(users=users):
                self.assertEqual(self.client.post("/chats", json={"user_ids": users}).status_code, status)
        with self.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM chats").fetchone()[0], 2)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM chat_members").fetchone()[0], 4)

    def test_create_message_and_get_persisted(self):
        text = "Привет!"
        message_id = self.send(text)
        messages = self.page(user_id=2)["messages"]
        self.assertEqual(len(messages), 1)
        self.assertGreater(message_id, 0)
        self.assertEqual(messages[0]["message_id"], message_id)
        self.assertEqual(messages[0]["text"], text)
        self.assertEqual(messages[0]["username"], "alice")
        self.assertEqual(messages[0]["read_by"], [])
        self.assertTrue(messages[0]["send_time"])
        with self.connect() as conn:
            row = conn.execute(
                "SELECT text, sender_id, chat_id FROM messages WHERE id = %s", (message_id,)
            ).fetchone()
        self.assertEqual(row, (text, 1, 1))

    def test_blank_message_rejected_without_insert(self):
        for text in ("", " ", "\n\t "):
            with self.subTest(text=repr(text)):
                self.assertEqual(self.client.post(
                    "/chats/1/messages", json={"text": text, "sender_id": 1}
                ).status_code, 400)
        self.assertEqual(self.message_count(), 0)
        self.assertEqual(self.page()["messages"], [])

    def test_nonmember_cannot_send_or_get_messages(self):
        self.assertEqual(self.client.post(
            "/chats/1/messages", json={"text": "not allowed", "sender_id": 3}
        ).status_code, 403)
        self.assertEqual(self.client.get("/chats/1/messages?user_id=3").status_code, 403)
        self.assertEqual(self.message_count(), 0)

    def test_missing_chat_and_sender_rejected(self):
        self.assertEqual(self.client.post(
            "/chats/999/messages", json={"text": "hello", "sender_id": 1}
        ).status_code, 404)
        self.assertEqual(self.client.get("/chats/999/messages?user_id=1").status_code, 404)
        self.assertEqual(self.client.post(
            "/chats/1/messages", json={"text": "hello", "sender_id": 999}
        ).status_code, 404)
        self.assertEqual(self.client.get("/users/999/chats").status_code, 404)
        self.assertEqual(self.message_count(), 0)

    def test_malformed_request_422(self):
        for payload in ({"text": "hello"}, {"text": [], "sender_id": 1},
                        {"text": "hello", "sender_id": "not an integer"}):
            with self.subTest(payload=payload):
                self.assertEqual(self.client.post(
                    "/chats/1/messages", json=payload
                ).status_code, 422)
        self.assertEqual(self.client.get("/chats/1/messages").status_code, 422)
        self.assertEqual(self.message_count(), 0)

    def test_author_can_edit_and_delete(self):
        earlier_id = self.send("earlier")
        message_id = self.send("original")
        self.assertEqual(self.success(self.client.patch(
            f"/messages/{message_id}", json={"user_id": 1, "text": "edited"}
        )), {"message_id": message_id, "text": "edited"})
        self.assertEqual(self.page()["messages"][-1]["text"], "edited")
        self.assertEqual(self.chat_details(2)[1]["last_message"]["text"], "edited")
        self.success(self.client.post(f"/messages/{message_id}/read?user_id=2"))
        self.assertEqual(self.success(self.client.delete(
            f"/messages/{message_id}?user_id=1"
        )), {"message_id": message_id, "deleted": True})
        self.assertEqual([m["message_id"] for m in self.page()["messages"]], [earlier_id])
        self.assertEqual(self.chat_details(2)[1]["last_message"]["message_id"], earlier_id)
        with self.connect() as conn:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM message_reads WHERE message_id = %s", (message_id,)
            ).fetchone()[0], 0)

    def test_non_author_cannot_edit_or_delete(self):
        message_id = self.send("original")
        for user_id in (2, 3):
            with self.subTest(user_id=user_id):
                self.assertEqual(self.client.patch(
                    f"/messages/{message_id}", json={"user_id": user_id, "text": "changed"}
                ).status_code, 403)
                self.assertEqual(self.client.delete(
                    f"/messages/{message_id}?user_id={user_id}"
                ).status_code, 403)
        self.assertEqual(self.client.patch(
            f"/messages/{message_id}", json={"user_id": 1, "text": "  "}
        ).status_code, 400)
        self.assertEqual(self.page()["messages"][0]["text"], "original")

    def test_missing_message_404(self):
        self.assertEqual(self.client.patch("/messages/999", json={"text": "hi", "user_id": 1}).status_code, 404)
        self.assertEqual(self.client.delete("/messages/999?user_id=1").status_code, 404)
        self.assertEqual(self.client.post("/messages/999/read?user_id=1").status_code, 404)

    def test_reads_unread_count_and_last_message(self):
        before = self.chat_details(1)
        self.assertEqual(before[1]["unread_count"], 0)
        self.assertIsNone(before[1]["last_message"])
        self.assertEqual(set(before), {1, 2})
        first = self.send("alice's message")
        second = self.send("bob's reply", sender_id=2)
        self.assertEqual(self.chat_details(1)[1]["unread_count"], 1)
        self.assertEqual(self.chat_details(2)[1]["unread_count"], 1)
        self.assertEqual(self.chat_details(2)[1]["last_message"]["message_id"], second)
        self.assertEqual(self.chat_details(2)[1]["last_message"]["username"], "bob")
        self.assertEqual(self.chat_details(1)[2]["unread_count"], 0)
        self.assertIsNone(self.chat_details(1)[2]["last_message"])
        self.assertEqual(set(self.chat_details(3)), {2})
        self.assertEqual(self.client.post(f"/messages/{first}/read?user_id=3").status_code, 403)
        for _ in range(2):
            self.assertEqual(self.success(self.client.post(
                f"/messages/{first}/read?user_id=2"
            )), {"message_id": first, "user_id": 2, "read": True})
        self.success(self.client.post(f"/messages/{first}/read?user_id=1"))
        self.assertEqual(self.page()["messages"][0]["read_by"], [1, 2])
        self.assertEqual(self.chat_details(2)[1]["unread_count"], 0)
        self.assertEqual(self.chat_details(1)[1]["unread_count"], 1)
        with self.connect() as conn:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM message_reads WHERE message_id = %s", (first,)
            ).fetchone()[0], 2)

    def test_pagination_all_pages_without_duplicates(self):
        ids = self.seed_messages(57)
        self.success(self.client.post(f"/messages/{ids[10]}/read?user_id=2"))
        newest = self.page()
        self.assertEqual([m["message_id"] for m in newest["messages"]], ids[-50:])
        self.assertEqual(newest["messages"][3]["read_by"], [2])
        self.assertTrue(newest["has_more"])
        self.assertEqual(newest["next_before_id"], ids[7])
        # New arrivals must not shift older pages or duplicate a seen message.
        self.send("arrived after first page")
        older = self.page(limit=5, before_id=newest["next_before_id"])
        self.assertEqual([m["message_id"] for m in older["messages"]], ids[2:7])
        self.assertTrue(older["has_more"])
        self.assertEqual(older["next_before_id"], ids[2])
        oldest = self.page(limit=5, before_id=older["next_before_id"])
        self.assertEqual([m["message_id"] for m in oldest["messages"]], ids[:2])
        self.assertFalse(oldest["has_more"])
        self.assertIsNone(oldest["next_before_id"])
        actual = [m["message_id"] for p in (oldest, older, newest) for m in p["messages"]]
        self.assertEqual(actual, ids)
        self.assertEqual(len(actual), len(set(actual)))

    def test_pagination_empty_exact_and_max_limit(self):
        self.assertEqual(self.page(), {
            "chat_id": 1, "messages": [], "has_more": False, "next_before_id": None
        })
        ids = self.seed_messages(3)
        exact = self.page(limit=3)
        self.assertEqual([m["message_id"] for m in exact["messages"]], ids)
        self.assertFalse(exact["has_more"])
        self.assertIsNone(exact["next_before_id"])
        self.assertEqual(self.page(limit=100), exact)
        only_one = self.page(limit=1)
        self.assertEqual([m["message_id"] for m in only_one["messages"]], [ids[-1]])
        self.assertTrue(only_one["has_more"])
        self.assertEqual(only_one["next_before_id"], ids[-1])
        self.assertEqual(self.page(before_id=ids[0])["messages"], [])
        self.assertEqual(self.page(before_id=9223372036854775807), exact)
        self.assertEqual(self.page()["messages"][0]["read_by"], [])

    def test_pagination_rejects_bad_params_and_unauthorized_access(self):
        for params in ({"limit": 0}, {"limit": 101}, {"limit": "abc"},
                       {"before_id": 0}, {"before_id": -1}, {"before_id": 9223372036854775808},
                       {"before_id": "abc"}):
            with self.subTest(params=params):
                self.assertEqual(self.client.get(
                    "/chats/1/messages", params={"user_id": 1, **params}
                ).status_code, 422)
        self.assertEqual(self.client.get(
            "/chats/1/messages?user_id=3&limit=2&before_id=100"
        ).status_code, 403)
        self.assertEqual(self.client.get(
            "/chats/999/messages?user_id=1&limit=2"
        ).status_code, 404)

    @staticmethod
    def receive_event(socket):
        # TestClient's public receive_json has no timeout. A bounded wait in a
        # daemon thread prevents a missing broadcast from hanging the suite.
        result = queue.Queue(maxsize=1)
        def receive():
            try:
                result.put(socket.receive_json())
            except BaseException as exc:
                result.put(exc)
        threading.Thread(target=receive, daemon=True).start()
        try:
            event = result.get(timeout=5)
        except queue.Empty:
            raise AssertionError("Expected WebSocket event did not arrive within 5 seconds.") from None
        if isinstance(event, BaseException):
            raise event
        return event

    def test_websocket_rejects_nonmember_and_missing_chat(self):
        for url in ("/ws/chats/1?user_id=3", "/ws/chats/999?user_id=1"):
            with self.subTest(url=url), self.assertRaises(WebSocketDisconnect) as error:
                with self.client.websocket_connect(url):
                    pass
            self.assertEqual(error.exception.code, 1008)

    def test_websocket_created_read_edited_deleted_for_two_clients(self):
        with self.client.websocket_connect("/ws/chats/1?user_id=1") as alice, \
             self.client.websocket_connect("/ws/chats/1?user_id=2") as bob:
            message_id = self.send("hello")
            event_a = self.receive_event(alice)
            event_b = self.receive_event(bob)
            self.assertEqual(event_a, event_b)
            self.assertEqual(event_a["type"], "message_created")
            self.assertEqual(event_a["chat_id"], 1)
            self.assertEqual(event_a["message_id"], message_id)
            self.assertEqual(event_a["sender_id"], 1)
            self.assertEqual(event_a["text"], "hello")
            self.assertEqual(event_a["read_by"], [])
            self.success(self.client.post(f"/messages/{message_id}/read?user_id=2"))
            expected = {"type": "message_read", "chat_id": 1, "message_id": message_id, "user_id": 2}
            for socket in (alice, bob):
                self.assertEqual(self.receive_event(socket), expected)
            # A repeated mark-as-read must NOT create a second read event.
            self.success(self.client.post(f"/messages/{message_id}/read?user_id=2"))
            self.success(self.client.patch(
                f"/messages/{message_id}", json={"text": "updated", "user_id": 1}
            ))
            expected = {"type": "message_edited", "chat_id": 1, "message_id": message_id, "text": "updated"}
            for socket in (alice, bob):
                self.assertEqual(self.receive_event(socket), expected)
            self.success(self.client.delete(f"/messages/{message_id}?user_id=1"))
            expected = {"type": "message_deleted", "chat_id": 1, "message_id": message_id}
            for socket in (alice, bob):
                self.assertEqual(self.receive_event(socket), expected)
            self.assertEqual(self.page()["messages"], [])

    def test_websocket_typing_true_and_false_without_insert(self):
        with self.client.websocket_connect("/ws/chats/1?user_id=1") as alice, \
             self.client.websocket_connect("/ws/chats/1?user_id=2") as bob:
            for is_typing in (True, False):
                bob.send_json({"type": "typing", "is_typing": is_typing})
                expected = {
                    "type": "typing", "chat_id": 1, "user_id": 2,
                    "is_typing": is_typing,
                }
                for socket in (alice, bob):
                    self.assertEqual(self.receive_event(socket), expected)
            self.assertEqual(self.page()["messages"], [])
        self.assertEqual(self.message_count(), 0)

    def test_websocket_typing_rejects_bad_frames_and_keeps_connection(self):
        with self.client.websocket_connect("/ws/chats/1?user_id=1") as alice, \
             self.client.websocket_connect("/ws/chats/1?user_id=2") as bob:
            invalid_texts = (
                "{broken json",
                "null",
                "[]",
                '{"type":"typing"}',
                '{"type":"typing","is_typing":1}',
                '{"type":"typing","is_typing":"true"}',
                '{"type":"typing","is_typing":null}',
                '{"type":"message","is_typing":true}',
                '{"type":"typing","is_typing":true,"text":"not a chat message"}',
                '{"type":"typing","is_typing":true}' + " " * 513,
            )
            expected_error = {"type": "error", "code": "invalid_typing_event"}
            for frame in invalid_texts:
                with self.subTest(frame=frame[:80]):
                    alice.send_text(frame)
                    self.assertEqual(self.receive_event(alice), expected_error)
            alice.send_bytes(b'{"type":"typing","is_typing":true}')
            self.assertEqual(self.receive_event(alice), expected_error)

            # A valid frame still works on this socket. If an invalid event
            # leaked into the room, Bob's next event would fail this check.
            alice.send_json({"type": "typing", "is_typing": True})
            expected = {"type": "typing", "chat_id": 1, "user_id": 1, "is_typing": True}
            for socket in (alice, bob):
                self.assertEqual(self.receive_event(socket), expected)
        self.assertEqual(self.message_count(), 0)

    def test_websocket_typing_identity_cannot_be_overwritten(self):
        with self.client.websocket_connect("/ws/chats/1?user_id=1") as alice, \
             self.client.websocket_connect("/ws/chats/1?user_id=2") as bob:
            for extra in ({"user_id": 2}, {"chat_id": 2}, {"chat_id": 2, "user_id": 3}):
                with self.subTest(extra=extra):
                    alice.send_json({"type": "typing", "is_typing": True, **extra})
                    self.assertEqual(self.receive_event(alice), {
                        "type": "error", "code": "invalid_typing_event",
                    })
            alice.send_json({"type": "typing", "is_typing": False})
            expected = {"type": "typing", "chat_id": 1, "user_id": 1, "is_typing": False}
            for socket in (alice, bob):
                self.assertEqual(self.receive_event(socket), expected)
        self.assertEqual(self.message_count(), 0)

    def test_websocket_typing_isolation_between_rooms(self):
        with self.client.websocket_connect("/ws/chats/1?user_id=1") as alice, \
             self.client.websocket_connect("/ws/chats/1?user_id=2") as bob, \
             self.client.websocket_connect("/ws/chats/2?user_id=3") as other:
            alice.send_json({"type": "typing", "is_typing": True})
            expected = {"type": "typing", "chat_id": 1, "user_id": 1, "is_typing": True}
            for socket in (alice, bob):
                self.assertEqual(self.receive_event(socket), expected)

            # Other must receive their own room's event first, not Alice's.
            other.send_json({"type": "typing", "is_typing": False})
            self.assertEqual(self.receive_event(other), {
                "type": "typing", "chat_id": 2, "user_id": 3, "is_typing": False,
            })

            # Likewise, room 1 must not have received this room 2 event.
            bob.send_json({"type": "typing", "is_typing": True})
            expected = {"type": "typing", "chat_id": 1, "user_id": 2, "is_typing": True}
            for socket in (alice, bob):
                self.assertEqual(self.receive_event(socket), expected)
        self.assertEqual(self.message_count(), 0)


if __name__ == "__main__":
    unittest.main()
