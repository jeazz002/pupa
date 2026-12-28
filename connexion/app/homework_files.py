from base64 import b64decode
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, BadZipFile

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .models import HomeworkFile

MAX_SIZE = 10 * 1024 * 1024
SIGNATURES = {
    ".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff",
    ".pdf": b"%PDF-", ".doc": bytes.fromhex("d0cf11e0a1b11ae1"),
}
OFFICE = {".docx": "word/document.xml", ".xlsx": "xl/workbook.xml", ".pptx": "ppt/presentation.xml"}


def valid_file(ext, raw):
    if ext in SIGNATURES:
        return raw.startswith(SIGNATURES[ext])
    if ext == ".webp":
        return raw.startswith(b"RIFF") and raw[8:12] == b"WEBP"
    if ext in (".txt", ".csv"):
        raw.decode("utf-8")
        return b"\0" not in raw
    if ext in OFFICE and raw.startswith(b"PK"):
        with ZipFile(BytesIO(raw)) as archive:
            entries = archive.infolist()
            if len(entries) > 2048 or sum(entry.file_size for entry in entries) > 64 * 1024 * 1024:
                return False
            if any(entry.flag_bits & 1 or 'vbaproject.bin' in entry.filename.lower() for entry in entries):
                return False
            return OFFICE[ext] in archive.namelist() and "[Content_Types].xml" in archive.namelist()
    return False


class Attachment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200, pattern=r"^[^/\\\x00-\x1f]+$")
    data: str = Field(max_length=4 * ((MAX_SIZE + 2) // 3))

    def build(self, kind):
        try:
            raw = b64decode(self.data, validate=True)
            if raw and len(raw) <= MAX_SIZE and valid_file(Path(self.name).suffix.lower(), raw):
                return HomeworkFile(name=self.name, content=raw, kind=kind)
        except (ValueError, BadZipFile, NotImplementedError):
            pass
        raise ValueError("Проверьте размер и формат файла.")


class WithFiles(BaseModel):
    model_config = ConfigDict(extra="forbid")
    files: list[Attachment] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def require_content(self):
        if not self.files and not (getattr(self, "answer_text", None) or getattr(self, "teacher_comment", None)
                                   or getattr(self, "description", None)):
            raise ValueError("Добавьте текст или файл.")
        return self

    def attachments(self, kind):
        from fastapi import HTTPException
        try:
            return [file.build(kind) for file in self.files]
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
