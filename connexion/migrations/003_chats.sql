-- Shared chat tables: user IDs refer to the authentication module's users.
CREATE TABLE chats (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE chat_members (
    chat_id bigint NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
    user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (chat_id, user_id)
);
CREATE INDEX chat_members_user_idx ON chat_members(user_id, chat_id);
CREATE TABLE messages (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    chat_id bigint NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
    sender_id bigint REFERENCES users(id) ON DELETE SET NULL,
    text text NOT NULL CHECK (char_length(text) BETWEEN 1 AND 4000),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX messages_chat_id_id_idx ON messages(chat_id, id);
CREATE TABLE message_reads (
    message_id bigint NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (message_id, user_id)
);
GRANT SELECT, INSERT ON chats, chat_members TO tutor_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON messages TO tutor_app;
GRANT SELECT, INSERT ON message_reads TO tutor_app;
GRANT USAGE ON SEQUENCE chats_id_seq, messages_id_seq TO tutor_app;
