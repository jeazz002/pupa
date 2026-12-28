ALTER TABLE messages ADD COLUMN seen boolean NOT NULL DEFAULT false;
GRANT UPDATE(seen) ON messages TO tutor_app;
CREATE TABLE chat_files (
 message_id bigint PRIMARY KEY REFERENCES messages ON DELETE CASCADE,
 name text NOT NULL,
 content bytea NOT NULL
);
GRANT SELECT, INSERT ON chat_files TO tutor_app;
