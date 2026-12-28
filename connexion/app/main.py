from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import secrets
import logging

from dotenv import load_dotenv
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .security import DUMMY_HASH, decrypt, digest, encrypt, lookup, normalize_login, passwords, read_key, verify_password
from .mailer import MailDeliveryError
from .verification import check_verification_cooldown, deliver_verification, email_key, normalize_email, pending_view

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / '.env')
ORIGIN = os.environ['APP_ORIGIN'].rstrip('/')
PRODUCTION = os.getenv('APP_ENV') == 'production'
if PRODUCTION and not ORIGIN.startswith('https://'):
    raise RuntimeError('Production requires HTTPS APP_ORIGIN')
if read_key('APP_DATA_KEY') == read_key('APP_LOOKUP_KEY'):
    raise RuntimeError('Data encryption and lookup keys must be different')
SECURE_COOKIES = PRODUCTION or ORIGIN.startswith('https://')
COOKIE = '__Host-kontakt' if SECURE_COOKIES else 'kontakt_session'
pool = ConnectionPool(os.environ['DATABASE_URL'], min_size=1, max_size=8, open=False,
                      kwargs={'row_factory': dict_row}, timeout=5)


@asynccontextmanager
async def lifespan(app):
    pool.open()
    pool.wait(timeout=15)
    yield
    pool.close()


app = FastAPI(title='connexion — авторизация', docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.middleware('http')
async def browser_security(request: Request, call_next):
    if request.method not in ('GET', 'HEAD', 'OPTIONS'):
        if request.headers.get('origin') != ORIGIN or request.headers.get('x-app-request') != '1':
            return JSONResponse({'detail': 'Запрос отклонён. Обновите страницу.'}, status_code=403)
        path = request.url.path
        limit = 16384
        if path.startswith('/homeworks') or path.startswith('/api/chats/'):
            # Authenticate before buffering large attachment bodies.
            from starlette.concurrency import run_in_threadpool
            try:
                actor = await run_in_threadpool(lambda: session(account_session(request)))
                await run_in_threadpool(rate_limit, request, 'workspace-write:' + str(actor['id']), 120, 60, False)
            except HTTPException as error:
                return JSONResponse({'detail': error.detail}, status_code=error.status_code)
            limit = (71 if path.startswith('/homeworks') else 15) * 1024 * 1024
        try:
            oversized = int(request.headers.get('content-length', '0')) > limit
        except ValueError:
            oversized = True
        media = request.headers.get('content-type', '').split(';')[0].strip().lower()
        if media and media != 'application/json':
            return JSONResponse({'detail': 'Поддерживается только JSON.'}, status_code=415)
        if oversized:
            return JSONResponse({'detail': 'Слишком большой запрос.'}, status_code=413)
        body = bytearray()
        async for part in request.stream():
            if len(body) + len(part) > limit:
                return JSONResponse({'detail': 'Слишком большой запрос.'}, status_code=413)
            body.extend(part)
        # Starlette replays the cached body for the downstream route.
        request._body = bytes(body)
    response = await call_next(request)
    response.headers.update({
        'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; frame-src 'self' blob:; connect-src 'self'; font-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        'X-Content-Type-Options': 'nosniff',
        'Referrer-Policy': 'no-referrer',
        'Permissions-Policy': 'camera=(), microphone=(), geolocation=()',
        'X-Frame-Options': 'DENY',
    })
    if not request.url.path.startswith('/static/'):
        response.headers['Cache-Control'] = 'no-store'
    if PRODUCTION:
        response.headers['Strict-Transport-Security'] = 'max-age=31536000'
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    # Never reflect submitted passwords or other request input in validation errors.
    return JSONResponse({'detail': 'Проверьте заполнение полей и длину введённых данных.'}, status_code=422)


class Credentials(BaseModel):
    login: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)
    remember: bool = False


class Registration(Credentials):
    name: str = Field(min_length=2, max_length=80)
    role: str = Field(pattern='^(tutor|student)$')
    invitation: str | None = Field(default=None, max_length=100)


class Profile(BaseModel):
    name: str = Field(min_length=2, max_length=80)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)


class VerificationRequest(BaseModel):
    email: str | None = Field(default=None, max_length=254)


class VerificationToken(BaseModel):
    token: str = Field(min_length=40, max_length=100, pattern=r'^[A-Za-z0-9_-]+$')


def rate_limit(request, category, limit=40, seconds=900, per_ip=True):
    suffix = (request.client.host if request.client else 'unknown') if per_ip else 'all'
    bucket = lookup(category + ':' + suffix, 'rate')
    with pool.connection() as conn:
        row = conn.execute('''INSERT INTO rate_limits(bucket, attempts, reset_at)
            VALUES (%s,1,now()+%s::interval)
            ON CONFLICT (bucket) DO UPDATE SET
            attempts=CASE WHEN rate_limits.reset_at <= now() THEN 1 ELSE rate_limits.attempts+1 END,
            reset_at=CASE WHEN rate_limits.reset_at <= now() THEN excluded.reset_at ELSE rate_limits.reset_at END
            RETURNING attempts''', (bucket, f'{seconds} seconds')).fetchone()
        conn.execute('DELETE FROM rate_limits WHERE reset_at < now() - interval \'1 day\'')
        conn.execute('DELETE FROM sessions WHERE expires_at < now()')
    if row['attempts'] == limit + 1:
        logging.getLogger('connexion.security').warning('rate_limit bucket=%s', bucket[:16])
    if row['attempts'] > limit:
        raise HTTPException(429, 'Слишком много попыток. Попробуйте позже.', headers={'Retry-After': str(seconds)})


def user_view(user):
    return {'id': user['id'], 'name': decrypt(user['name_encrypted'], 'name'),
            'login': decrypt(user['login_encrypted'], 'login'), 'role': user['role'],
            'email': decrypt(user['email_encrypted'], 'email') if user['email_encrypted'] else None,
            'email_verified': bool(user['email_verified_at'])}


def issue_session(conn, user_id, response, remember=False):
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    seconds = 30 * 86400 if remember else 12 * 3600
    conn.execute('INSERT INTO sessions(token_hash,user_id,csrf_token,expires_at) VALUES (%s,%s,%s,%s)',
                 (digest(token), user_id, csrf, datetime.now(timezone.utc) + timedelta(seconds=seconds)))
    response.set_cookie(COOKIE, token, max_age=seconds if remember else None,
                        httponly=True, secure=SECURE_COOKIES, samesite='strict', path='/')
    return csrf


def account_session(request: Request):
    token = request.cookies.get(COOKIE, '')
    if not token or len(token) > 100:
        raise HTTPException(401, 'Войдите в аккаунт.')
    with pool.connection() as conn:
        user = conn.execute('''SELECT u.*, s.csrf_token, s.token_hash FROM sessions s
            JOIN users u ON u.id=s.user_id WHERE s.token_hash=%s AND s.expires_at>now()''', (digest(token),)).fetchone()
    if not user:
        raise HTTPException(401, 'Сессия завершена. Войдите снова.')
    if request.method not in ('GET', 'HEAD') and not secrets.compare_digest(request.headers.get('x-csrf-token', ''), user['csrf_token']):
        raise HTTPException(403, 'Обновите страницу и повторите действие.')
    return user


def session(user=Depends(account_session)):
    if not user['email_verified_at']:
        raise HTTPException(403, 'Подтвердите электронную почту, чтобы открыть кабинет.')
    return user


@app.post('/api/auth/register', status_code=201)
def register(data: Registration, request: Request, response: Response):
    rate_limit(request, 'register', limit=10, seconds=3600)
    login, name = normalize_email(data.login), data.name.strip()
    if len(name) < 2:
        raise HTTPException(422, 'Имя должно содержать от 2 символов.')
    if len(data.password) < 12:
        raise HTTPException(422, 'Используйте пароль длиной от 12 символов.')
    encoded = passwords.hash(data.password)
    try:
        with pool.connection() as conn:
            if conn.execute('SELECT 1 FROM users WHERE email_lookup=%s', (email_key(login),)).fetchone():
                raise HTTPException(409, 'Этот адрес недоступен. Войдите в существующий аккаунт или используйте другой адрес.')
            invitation = None
            if data.role == 'student':
                invitation = conn.execute('''SELECT * FROM invitations WHERE token_hash=%s
                    AND expires_at>now() AND used_at IS NULL FOR UPDATE''', (digest(data.invitation or ''),)).fetchone()
                if not invitation:
                    raise HTTPException(422, 'Для регистрации ученика нужна действующая ссылка преподавателя.')
            user = conn.execute('''INSERT INTO users(login_lookup,login_encrypted,name_encrypted,password_hash,role,email_lookup,email_encrypted)
                VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *''',
                (lookup(normalize_login(login)), encrypt(login, 'login'), encrypt(name, 'name'), encoded, data.role,
                 email_key(login), encrypt(login, 'email'))).fetchone()
            if invitation:
                conn.execute('UPDATE invitations SET used_at=now() WHERE token_hash=%s', (invitation['token_hash'],))
                conn.execute('INSERT INTO tutor_students(tutor_id,student_id) VALUES (%s,%s)', (invitation['tutor_id'], user['id']))
            csrf = issue_session(conn, user['id'], response, data.remember)
    except UniqueViolation:
        raise HTTPException(409, 'Этот логин недоступен. Используйте другой или войдите в аккаунт.')
    result = pending_view(user, csrf)
    try:
        rate_limit(request, 'verification-user:' + str(user['id']), limit=4, seconds=3600, per_ip=False)
        with pool.connection() as conn:
            fresh = conn.execute('SELECT * FROM users WHERE id=%s FOR UPDATE', (user['id'],)).fetchone()
            deliver_verification(conn, fresh)
        result['mail_sent'] = True
    except MailDeliveryError:
        result['mail_sent'] = False
    return result


@app.post('/api/auth/login')
def login(data: Credentials, request: Request, response: Response):
    rate_limit(request, 'login')
    normalized = normalize_login(data.login)
    rate_limit(request, 'account:' + lookup(normalized), limit=8, per_ip=False)
    try:
        email_lookup = email_key(normalize_email(data.login))
    except HTTPException:
        email_lookup = None
    # Resolve the account first, then limit the user id as well as the entered
    # identifier, so aliases cannot multiply the allowed password attempts.
    with pool.connection() as conn:
        candidate = conn.execute('SELECT id FROM users WHERE login_lookup=%s OR email_lookup=%s', (lookup(normalized), email_lookup)).fetchone()
    if candidate:
        rate_limit(request, 'user-login:' + str(candidate['id']), limit=8, per_ip=False)
    with pool.connection() as conn:
        user = conn.execute('SELECT * FROM users WHERE id=%s FOR UPDATE', (candidate['id'],)).fetchone() if candidate else None
        valid = verify_password(user['password_hash'] if user else DUMMY_HASH, data.password)
        if not valid or not user:
            logging.getLogger('connexion.security').warning('login_failed account=%s', lookup(normalized, 'audit')[:16])
            raise HTTPException(401, 'Неверный логин или пароль.')
        if passwords.check_needs_rehash(user['password_hash']):
            conn.execute('UPDATE users SET password_hash=%s WHERE id=%s', (passwords.hash(data.password), user['id']))
        csrf = issue_session(conn, user['id'], response, data.remember)
    if not user['email_verified_at']:
        response.status_code = 202
        return pending_view(user, csrf)
    return {'user': user_view(user), 'csrf': csrf}


@app.get('/api/auth/me')
def me(user=Depends(account_session)):
    if not user['email_verified_at']:
        return pending_view(user, user['csrf_token'])
    return {'user': user_view(user), 'csrf': user['csrf_token']}


@app.post('/api/auth/logout', status_code=204)
def logout(response: Response, user=Depends(account_session)):
    with pool.connection() as conn:
        conn.execute('DELETE FROM sessions WHERE token_hash=%s', (user['token_hash'],))
    response.delete_cookie(COOKIE, path='/', secure=SECURE_COOKIES, httponly=True, samesite='strict')


@app.post('/api/auth/verification/send')
def send_verification(data: VerificationRequest, request: Request, user=Depends(account_session)):
    rate_limit(request, 'verification-send', limit=20, seconds=3600)
    check_verification_cooldown(user)
    rate_limit(request, 'verification-user:' + str(user['id']), limit=4, seconds=3600, per_ip=False)
    try:
        with pool.connection() as conn:
            fresh = conn.execute('SELECT * FROM users WHERE id=%s FOR UPDATE', (user['id'],)).fetchone()
            fresh = deliver_verification(conn, fresh, data.email)
    except MailDeliveryError:
        raise HTTPException(503, 'Не удалось отправить письмо. Аккаунт сохранён — повторите попытку позже.')
    except UniqueViolation:
        raise HTTPException(409, 'Этот адрес недоступен. Используйте другой адрес.')
    return {**pending_view(fresh, user['csrf_token']), 'mail_sent': True}


@app.post('/api/auth/verify-email')
def verify_email(data: VerificationToken, request: Request):
    rate_limit(request, 'verify-token', limit=30)
    invalid = HTTPException(400, 'Ссылка недействительна или устарела. Войдите и запросите новое письмо.')
    with pool.connection() as conn:
        candidate = conn.execute('SELECT user_id FROM email_verifications WHERE token_hash=%s', (digest(data.token),)).fetchone()
        if not candidate:
            raise invalid
        # Lock order matches resend: user first, then verification row.
        user = conn.execute('SELECT * FROM users WHERE id=%s FOR UPDATE', (candidate['user_id'],)).fetchone()
        if not user:
            raise invalid
        token = conn.execute('''SELECT * FROM email_verifications WHERE token_hash=%s
            AND expires_at>now() AND email_lookup=%s FOR UPDATE''', (digest(data.token), user['email_lookup'])).fetchone()
        if not token or user['email_verified_at']:
            raise invalid
        conn.execute('UPDATE users SET email_verified_at=now() WHERE id=%s', (user['id'],))
        conn.execute('DELETE FROM email_verifications WHERE user_id=%s', (user['id'],))
        conn.execute('DELETE FROM sessions WHERE user_id=%s', (user['id'],))
    return {'verified': True}


@app.patch('/api/profile')
def update_profile(data: Profile, user=Depends(session)):
    name = data.name.strip()
    if len(name) < 2:
        raise HTTPException(422, 'Укажите имя от 2 символов.')
    with pool.connection() as conn:
        user = conn.execute('UPDATE users SET name_encrypted=%s WHERE id=%s RETURNING *', (encrypt(name, 'name'), user['id'])).fetchone()
    return {'user': user_view(user)}


@app.post('/api/auth/password')
def change_password(data: PasswordChange, request: Request, response: Response, user=Depends(session)):
    rate_limit(request, 'password', limit=8)
    with pool.connection() as conn:
        fresh = conn.execute('SELECT * FROM users WHERE id=%s FOR UPDATE', (user['id'],)).fetchone()
        if not verify_password(fresh['password_hash'], data.current_password):
            raise HTTPException(422, 'Текущий пароль введён неверно.')
        conn.execute('UPDATE users SET password_hash=%s WHERE id=%s', (passwords.hash(data.new_password), user['id']))
        conn.execute('DELETE FROM sessions WHERE user_id=%s', (user['id'],))
        conn.execute('DELETE FROM password_resets WHERE user_id=%s', (user['id'],))
        csrf = issue_session(conn, user['id'], response)
    return {'csrf': csrf}


@app.post('/api/invitations', status_code=201)
def invite(request: Request, user=Depends(session)):
    if user['role'] != 'tutor':
        raise HTTPException(403, 'Приглашать учеников может только репетитор.')
    rate_limit(request, 'invitation', limit=20, seconds=3600)
    token = secrets.token_urlsafe(32)
    with pool.connection() as conn:
        conn.execute('INSERT INTO invitations(token_hash,tutor_id,expires_at) VALUES (%s,%s,now()+interval \'7 days\')', (digest(token), user['id']))
    # Fragments stay in the browser and are never included in HTTP access logs.
    return {'url': ORIGIN + '/#invite=' + token, 'expires_in_days': 7}


@app.get('/api/connections')
def connections(user=Depends(session)):
    if user['role'] == 'tutor':
        query = 'SELECT u.* FROM tutor_students ts JOIN users u ON u.id=ts.student_id WHERE ts.tutor_id=%s ORDER BY u.id'
    else:
        query = 'SELECT u.* FROM tutor_students ts JOIN users u ON u.id=ts.tutor_id WHERE ts.student_id=%s ORDER BY u.id'
    with pool.connection() as conn:
        rows = conn.execute(query, (user['id'],)).fetchall()
    return {'connections': [{'id': row['id'], 'name': decrypt(row['name_encrypted'], 'name'), 'role': row['role']} for row in rows]}


@app.get('/api/health')
def health():
    with pool.connection() as conn:
        conn.execute('SELECT 1')
    return {'status': 'ok', 'database': 'postgresql'}


@app.get('/')
def index():
    return FileResponse(ROOT / 'static/index.html', headers={'Cache-Control': 'no-cache'})


app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')

from .lessons import app as lesson_router
from .homework import router as homework_router
from .chats import router as chat_router
app.include_router(lesson_router)
app.include_router(homework_router)
app.include_router(chat_router)

@app.get('/chats')
def chats_page(user=Depends(session)):
    return FileResponse(ROOT / 'static/chats.html')

class ResetStart(BaseModel):
    email: str = Field(max_length=254)

class ResetFinish(VerificationToken):
    password: str = Field(min_length=12, max_length=128)

@app.post('/api/auth/reset/request', status_code=202)
def reset_start(data: ResetStart, request: Request, background: BackgroundTasks):
    rate_limit(request, 'reset-ip', 12, 3600)
    key = email_key(normalize_email(data.email))
    rate_limit(request, 'reset-address:' + key, 3, 3600, False)
    background.add_task(deliver_reset, key)
    return {'detail':'Если почта подтверждена, на неё придёт ссылка.'}

def deliver_reset(key):
    from .mailer import send_account_email
    try:
        with pool.connection() as conn:
            u = conn.execute('SELECT id,email_encrypted FROM users WHERE email_lookup=%s AND email_verified_at IS NOT NULL FOR UPDATE', (key,)).fetchone()
            if u:
                token = secrets.token_urlsafe(32)
                conn.execute("""INSERT INTO password_resets VALUES (%s,%s,now()+interval '15 minutes')
                    ON CONFLICT(user_id) DO UPDATE SET token_hash=excluded.token_hash,expires_at=excluded.expires_at""", (u['id'], digest(token)))
                send_account_email(decrypt(u['email_encrypted'], 'email'), ORIGIN+'/reset#'+token, True)
    except MailDeliveryError:
        logging.getLogger('connexion.security').warning('reset_delivery_failed')

@app.post('/api/auth/reset/confirm', status_code=204)
def reset_finish(data: ResetFinish, request: Request):
    rate_limit(request, 'reset-confirm', 12)
    with pool.connection() as conn:
        token_hash = digest(data.token)
        row = conn.execute('SELECT u.id FROM users u JOIN password_resets r ON r.user_id=u.id WHERE r.token_hash=%s FOR UPDATE OF u', (token_hash,)).fetchone()
        if not row or not conn.execute('DELETE FROM password_resets WHERE token_hash=%s AND expires_at>now() RETURNING user_id', (token_hash,)).fetchone():
            raise HTTPException(400,'Ссылка недействительна или устарела.')
        conn.execute('UPDATE users SET password_hash=%s WHERE id=%s',(passwords.hash(data.password),row['id']))
        conn.execute('DELETE FROM sessions WHERE user_id=%s',(row['id'],))
    return Response(status_code=204)

@app.get('/reset')
def reset_page():
    return FileResponse(ROOT/'static/reset.html')

def administrator(user=Depends(session)):
    with pool.connection() as conn:
        if not conn.execute('SELECT 1 FROM administrators WHERE user_id=%s',(user['id'],)).fetchone():
            raise HTTPException(403,'Требуются права администратора.')
    return user

@app.get('/admin')
def admin_page(user=Depends(administrator)):
    return FileResponse(ROOT/'app/admin.html')

@app.get('/api/admin/summary')
def admin_summary(user=Depends(administrator)):
    with pool.connection() as conn:
        return conn.execute('SELECT count(*) AS accounts, count(email_verified_at) AS verified FROM users').fetchone()
