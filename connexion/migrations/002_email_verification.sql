ALTER TABLE users ADD COLUMN IF NOT EXISTS email_lookup text UNIQUE;
ALTER TABLE users ADD COLUMN IF NOT EXISTS email_encrypted text;
ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified_at timestamptz;
ALTER TABLE users ADD COLUMN IF NOT EXISTS verification_sent_at timestamptz;

CREATE TABLE IF NOT EXISTS email_verifications (
    token_hash text PRIMARY KEY,
    user_id bigint NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    email_lookup text NOT NULL,
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS email_verifications_expiry_idx ON email_verifications(expires_at);
GRANT SELECT, INSERT, UPDATE, DELETE ON email_verifications TO tutor_app;
