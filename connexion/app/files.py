"""Bounded private chat attachments; never write client filenames to disk."""

from io import BytesIO
from pathlib import PurePosixPath
import re
import unicodedata
from urllib.parse import quote, unquote
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException, Request, Response

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_CHAT_FILE_BYTES = 100 * 1024 * 1024
MAX_USER_FILE_BYTES = 200 * 1024 * 1024
MAX_CHAT_FILES = 100
MAX_USER_FILES = 200

OFFICE_TYPES = {
    '.docx': ('application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'word/document.xml'),
    '.xlsx': ('application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'xl/workbook.xml'),
    '.pptx': ('application/vnd.openxmlformats-officedocument.presentationml.presentation', 'ppt/presentation.xml'),
}
MEDIA_TYPES = {
    '.pdf': 'application/pdf',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.png': 'image/png',
    '.txt': 'text/plain',
    **{ext: media_type for ext, (media_type, _) in OFFICE_TYPES.items()},
}


def upload_request_limit(method: str, path: str) -> int:
    # Only the binary upload endpoint gets the larger Content-Length limit.
    if method == 'POST' and re.fullmatch(r'/api/chats/[0-9]+/files', path):
        return MAX_FILE_BYTES
    return 16384


def decode_filename(encoded: str | None) -> str:
    if not encoded or len(encoded) > 1024:
        raise HTTPException(400, 'Укажите имя файла в X-File-Name.')
    try:
        # Browser clients use encodeURIComponent(file.name).
        encoded.encode('ascii')
        filename = unicodedata.normalize('NFC', unquote(encoded, encoding='utf-8', errors='strict'))
    except UnicodeError:
        raise HTTPException(400, 'Имя файла должно быть закодировано в UTF-8.') from None
    if (not filename or len(filename.encode('utf-8')) > 255 or filename != filename.strip()
            or filename in ('.', '..') or filename.endswith('.')
            or any(ch in filename for ch in ('/', '\\', ':'))
            or any(unicodedata.category(ch).startswith('C') for ch in filename)):
        raise HTTPException(400, 'Недопустимое имя файла.')
    if PurePosixPath(filename).suffix.lower() not in MEDIA_TYPES:
        raise HTTPException(415, 'Этот тип файла не поддерживается.')
    return filename


async def read_upload(request: Request) -> tuple[str, bytes]:
    if request.headers.get('content-type', '').strip().lower() != 'application/octet-stream':
        raise HTTPException(415, 'Отправьте файл как application/octet-stream.')
    if request.headers.get('content-encoding', 'identity').strip().lower() != 'identity':
        raise HTTPException(415, 'Сжатие тела запроса не поддерживается.')
    filename = decode_filename(request.headers.get('x-file-name'))
    data = bytearray()
    # Do not rely on Content-Length: even a request without it is bounded.
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_FILE_BYTES:
            raise HTTPException(413, 'Файл превышает 10 МБ.')
        data.extend(chunk)
    if not data:
        raise HTTPException(400, 'Файл не может быть пустым.')
    return filename, bytes(data)


def validate_file(filename: str, data: bytes) -> str:
    """Basic format checks, not malware detection; downloads are always attachments."""
    if not data or len(data) > MAX_FILE_BYTES:
        raise HTTPException(413 if data else 400, 'Недопустимый размер файла.')
    ext = PurePosixPath(filename).suffix.lower()
    if ext not in MEDIA_TYPES:
        raise HTTPException(415, 'Этот тип файла не поддерживается.')
    valid = False
    if ext == '.pdf':
        valid = data.startswith(b'%PDF-')
    elif ext in ('.jpg', '.jpeg'):
        valid = data.startswith(b'\xff\xd8\xff')
    elif ext == '.png':
        valid = data.startswith(b'\x89PNG\r\n\x1a\n')
    elif ext == '.txt':
        try:
            text = data.decode('utf-8-sig')
            valid = not any(unicodedata.category(ch) == 'Cc' and ch not in '\t\r\n' for ch in text)
        except UnicodeError:
            valid = False
    elif ext in OFFICE_TYPES:
        # Inspect archive directory only. Never unpack or execute its contents.
        try:
            with ZipFile(BytesIO(data)) as archive:
                entries = archive.infolist()
                if len(entries) <= 10000:
                    names = {item.filename for item in entries}
                    valid = ('[Content_Types].xml' in names and OFFICE_TYPES[ext][1] in names
                             and not any(PurePosixPath(name).name.casefold() == 'vbaproject.bin' for name in names))
        except (BadZipFile, UnicodeError, ValueError, OSError, RuntimeError):
            valid = False
    if not valid:
        raise HTTPException(415, 'Содержимое файла не соответствует его расширению.')
    return MEDIA_TYPES[ext]


def check_quota(conn, chat_id: int, user_id: int, size: int):
    # Serialize uploads per owner and per chat (always in this order) to avoid
    # concurrent requests exceeding quotas. No privileges to update chats needed.
    for key in (f'chat-files:user:{user_id}', f'chat-files:chat:{chat_id}'):
        conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', (key,))
    for column, value, max_bytes, max_count in (
        ('chat_id', chat_id, MAX_CHAT_FILE_BYTES, MAX_CHAT_FILES),
        ('sender_id', user_id, MAX_USER_FILE_BYTES, MAX_USER_FILES),
    ):
        usage = conn.execute(f'''SELECT COUNT(*) AS count, COALESCE(SUM(f.size_bytes), 0) AS bytes
            FROM message_files f JOIN messages m ON m.id=f.message_id WHERE m.{column}=%s''',
            (value,)).fetchone()
        if usage['bytes'] + size > max_bytes or usage['count'] >= max_count:
            raise HTTPException(413, 'Лимит хранения вложений исчерпан.')


def attachment_view(row):
    if row.get('file_id') is None:
        return None
    return {
        'file_id': row['file_id'],
        'filename': row['filename'],
        'media_type': row['media_type'],
        'size_bytes': row['size_bytes'],
        'download_url': f"/api/files/{row['file_id']}",
    }


def download_response(filename: str, data: bytes) -> Response:
    # Never render an uploaded file in the application origin. The ASCII
    # fallback contains only a fixed stem and an allowlisted extension.
    ext = PurePosixPath(filename).suffix.lower()
    if ext not in MEDIA_TYPES:
        ext = ''
    disposition = f"attachment; filename=\"download{ext}\"; filename*=UTF-8''{quote(filename, safe='')}"
    return Response(content=data, media_type='application/octet-stream', headers={
        'Content-Disposition': disposition,
        'Cache-Control': 'no-store',
        'X-Content-Type-Options': 'nosniff',
    })
