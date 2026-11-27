"""Generate local secrets once. Never overwrite an existing environment."""
import base64
import os
from pathlib import Path
import secrets

root = Path(__file__).resolve().parents[1]
path = root / '.env'
if path.exists():
    print('.env already exists; retained without changes.')
else:
    owner, app = secrets.token_hex(24), secrets.token_hex(24)
    key = lambda: base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    content = f'''APP_ORIGIN=http://localhost:8000
APP_ENV=development
APP_DATA_KEY={key()}
APP_LOOKUP_KEY={key()}
POSTGRES_PASSWORD={owner}
APP_DB_PASSWORD={app}
DATABASE_URL=postgresql://tutor_app:{app}@localhost:54329/tutor
DATABASE_ADMIN_URL=postgresql://tutor_owner:{owner}@localhost:54329/tutor
SMTP_HOST=127.0.0.1
SMTP_PORT=1025
SMTP_SECURITY=none
SMTP_FROM=connexion <no-reply@connexion.local>
SMTP_USERNAME=
SMTP_PASSWORD=
'''
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as file:
        file.write(content)
    print('Created .env with unique secrets and mode 0600.')
