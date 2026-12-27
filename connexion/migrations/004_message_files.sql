-- One attachment per message. Store small files transactionally in PostgreSQL.
CREATE TABLE message_files (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    message_id bigint NOT NULL UNIQUE REFERENCES messages(id) ON DELETE CASCADE,
    filename text NOT NULL CHECK (octet_length(filename) BETWEEN 1 AND 255),
    media_type text NOT NULL CHECK (media_type IN (
        'application/pdf', 'image/jpeg', 'image/png', 'text/plain',
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'application/vnd.openxmlformats-officedocument.presentationml.presentation'
    )),
    size_bytes integer NOT NULL CHECK (size_bytes BETWEEN 1 AND 10485760),
    content bytea NOT NULL CHECK (octet_length(content) = size_bytes)
);
CREATE INDEX messages_sender_id_idx ON messages(sender_id) WHERE sender_id IS NOT NULL;
GRANT SELECT, INSERT ON message_files TO tutor_app;
GRANT USAGE ON SEQUENCE message_files_id_seq TO tutor_app;
