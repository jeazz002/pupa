import base64
import hashlib
import hmac
import os
import secrets
import unicodedata

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

passwords = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)
DUMMY_HASH = passwords.hash(secrets.token_urlsafe(32))


def read_key(name):
    raw = base64.b64decode(os.environ[name], altchars=b'-_', validate=True)
    if len(raw) != 32:
        raise RuntimeError(f'{name} must contain a base64-encoded 32-byte key')
    return raw


def normalize_login(value):
    return unicodedata.normalize('NFKC', value).strip().casefold()


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def lookup(value, purpose='login'):
    return hmac.new(read_key('APP_LOOKUP_KEY'), f'{purpose}:{value}'.encode(), hashlib.sha256).hexdigest()


def encrypt(value, purpose):
    nonce = secrets.token_bytes(12)
    data = AESGCM(read_key('APP_DATA_KEY')).encrypt(nonce, value.encode(), purpose.encode())
    return base64.urlsafe_b64encode(nonce + data).decode()


def decrypt(value, purpose):
    raw = base64.urlsafe_b64decode(value)
    return AESGCM(read_key('APP_DATA_KEY')).decrypt(raw[:12], raw[12:], purpose.encode()).decode()


def verify_password(encoded, password):
    try:
        return passwords.verify(encoded, password)
    except VerificationError:
        return False
