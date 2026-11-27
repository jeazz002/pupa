CREATE TABLE IF NOT EXISTS users (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    login_lookup text NOT NULL UNIQUE,
    login_encrypted text NOT NULL,
    name_encrypted text NOT NULL,
    password_hash text NOT NULL,
    role text NOT NULL CHECK (role IN ('tutor', 'student')),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash text PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    csrf_token text NOT NULL,
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS sessions_user_idx ON sessions(user_id);
CREATE INDEX IF NOT EXISTS sessions_expiry_idx ON sessions(expires_at);
CREATE TABLE IF NOT EXISTS invitations (
    token_hash text PRIMARY KEY,
    tutor_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL,
    used_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS invitations_tutor_idx ON invitations(tutor_id);
CREATE TABLE IF NOT EXISTS tutor_students (
    tutor_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    student_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY(tutor_id, student_id),
    CHECK(tutor_id <> student_id)
);
CREATE INDEX IF NOT EXISTS tutor_students_student_idx ON tutor_students(student_id);
CREATE TABLE IF NOT EXISTS rate_limits (
    bucket text PRIMARY KEY,
    attempts integer NOT NULL,
    reset_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS rate_limits_reset_idx ON rate_limits(reset_at);
GRANT USAGE ON SCHEMA public TO tutor_app;
GRANT SELECT, INSERT, UPDATE ON users TO tutor_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON sessions, invitations, rate_limits TO tutor_app;
GRANT SELECT, INSERT ON tutor_students TO tutor_app;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO tutor_app;
