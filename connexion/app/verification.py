from datetime import datetime, timezone
import os
import secrets

from email_validator import EmailNotValidError, validate_email
from fastapi import HTTPException

from . import mailer
from .security import decrypt, digest, encrypt, lookup, normalize_login


def normalize_email(value: str):
    try:
        # Keep the delivery address intact. Case-insensitive lookup is separate;
        # casefolding a Unicode domain can silently change its actual owner.
        result = validate_email(value.strip(), check_deliverability=False, allow_smtputf8=False)
        return result.local_part + '@' + result.ascii_domain.lower()
    except EmailNotValidError:
        raise HTTPException(422, 'Укажите действующий адрес электронной почты.')


def email_key(address: str):
    # SMTPUTF8 local parts are not supported by this transport. The domain is
    # already IDNA ASCII, so casefold cannot map it to a different domain.
    return lookup(address.casefold(), 'email')


def pending_view(user, csrf):
    resend_after = 0
    if user['verification_sent_at']:
        resend_after = max(0, int(60 - (datetime.now(timezone.utc) - user['verification_sent_at']).total_seconds()))
    return {'verification_required': True, 'csrf': csrf,
            'email': decrypt(user['email_encrypted'], 'email') if user['email_encrypted'] else None,
            'email_required': not bool(user['email_encrypted']),
            'mail_preview_url': mailer.local_mail_preview(),
            'local_delivery_only': mailer.local_delivery_only(), 'resend_after': resend_after}


def check_verification_cooldown(user):
    if user['verification_sent_at']:
        elapsed = (datetime.now(timezone.utc) - user['verification_sent_at']).total_seconds()
        if elapsed < 60:
            raise HTTPException(429, 'Повторная отправка доступна через минуту.', headers={'Retry-After': str(max(1, int(60 - elapsed)))})


def deliver_verification(conn, user, address=None):
    """Caller locks the user and commits only after SMTP accepts the message."""
    if user['email_verified_at']:
        raise HTTPException(409, 'Почта уже подтверждена. Войдите в аккаунт.')
    check_verification_cooldown(user)
    email = normalize_email(address) if address else (decrypt(user['email_encrypted'], 'email') if user['email_encrypted'] else None)
    if not email:
        raise HTTPException(422, 'Укажите электронную почту для подтверждения.')
    email_lookup = email_key(email)
    if conn.execute('SELECT 1 FROM users WHERE email_lookup=%s AND id<>%s', (email_lookup, user['id'])).fetchone():
        raise HTTPException(409, 'Этот адрес недоступен. Используйте другой адрес.')
    # A legacy username that is already an email must not collide with another
    # account's verified address. New registrations use their email as username.
    if conn.execute('SELECT 1 FROM users WHERE login_lookup=%s AND id<>%s', (lookup(normalize_login(email)), user['id'])).fetchone():
        raise HTTPException(409, 'Этот адрес недоступен. Используйте другой адрес.')
    token = secrets.token_urlsafe(32)
    conn.execute('UPDATE users SET email_lookup=%s,email_encrypted=%s WHERE id=%s',
                 (email_lookup, encrypt(email, 'email'), user['id']))
    conn.execute('DELETE FROM email_verifications WHERE user_id=%s', (user['id'],))
    conn.execute("INSERT INTO email_verifications(token_hash,user_id,email_lookup,expires_at) VALUES (%s,%s,%s,now()+interval '30 minutes')",
                 (digest(token), user['id'], email_lookup))
    mailer.send_verification_email(email, os.environ['APP_ORIGIN'].rstrip('/') + '/#verify=' + token)
    return conn.execute('UPDATE users SET verification_sent_at=now() WHERE id=%s RETURNING *', (user['id'],)).fetchone()
