"""Apply migrations, then serve with the restricted database role."""
import os
from pathlib import Path
import runpy
from urllib.parse import quote, urlsplit, urlunsplit

root = Path(__file__).resolve().parents[1]
if os.getenv('DATABASE_ADMIN_URL'):
    runpy.run_path(str(root / 'scripts' / 'migrate.py'), run_name='__main__')
    if not os.getenv('DATABASE_URL'):
        database = urlsplit(os.environ['DATABASE_ADMIN_URL'])
        host = database.netloc.rsplit('@', 1)[-1]
        credentials = 'tutor_app:' + quote(os.environ['APP_DB_PASSWORD'], safe='')
        os.environ['DATABASE_URL'] = urlunsplit(database._replace(netloc=f'{credentials}@{host}'))
    os.environ.pop('DATABASE_ADMIN_URL', None)
    os.environ.pop('APP_DB_PASSWORD', None)

os.chdir(root)
os.execvp('uvicorn', ['uvicorn', 'app.main:app', '--host', '0.0.0.0',
                     '--port', str(int(os.getenv('PORT', '8000'))),
                     '--no-proxy-headers', '--no-access-log', '--ws-max-size', '4096'])
