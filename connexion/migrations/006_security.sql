CREATE TABLE password_resets (
 user_id bigint PRIMARY KEY REFERENCES users ON DELETE CASCADE,
 token_hash text NOT NULL UNIQUE,
 expires_at timestamptz NOT NULL
);
GRANT SELECT, INSERT, UPDATE, DELETE ON password_resets TO tutor_app;
CREATE TABLE administrators (user_id bigint PRIMARY KEY REFERENCES users ON DELETE CASCADE);
GRANT SELECT ON administrators TO tutor_app;
