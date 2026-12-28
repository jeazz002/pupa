REVOKE UPDATE ON users FROM tutor_app;
GRANT UPDATE(name_encrypted,password_hash,email_lookup,email_encrypted,email_verified_at,verification_sent_at) ON users TO tutor_app;
