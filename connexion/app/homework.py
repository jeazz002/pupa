from datetime import datetime, timezone
from hashlib import sha256
from typing import Annotated, Literal

from fastapi import Depends, APIRouter, Header, HTTPException, Path, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import selectinload

from .database import SessionLocal
from .models import Homework, Lesson, Submission

from .lessons import authenticated, tutor, student, scope

router = APIRouter(prefix="/homeworks", tags=["homework"])
ReferenceId = Annotated[int, Field(gt=0, le=2147483647, strict=True)]
HomeworkId = Annotated[int, Path(gt=0, le=2147483647)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160, pattern=r"^[^\x00]+$")]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12000, pattern=r"^[^\x00]+$")]


from .homework_files import WithFiles
from .models import HomeworkFile
from urllib.parse import quote


class FileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    kind: str


class HomeworkTerms(WithFiles):
    model_config = ConfigDict(extra="forbid")

    title: Title
    description: LongText | Literal[""] = ""
    deadline: AwareDatetime


class HomeworkCreate(HomeworkTerms):
    lesson_id: ReferenceId


class SubmissionCreate(WithFiles):
    model_config = ConfigDict(extra="forbid")

    answer_text: LongText | Literal[""] = ""


class SubmissionReview(WithFiles):
    model_config = ConfigDict(extra="forbid")

    status: Literal["reviewed", "returned"] = "reviewed"
    submission_id: ReferenceId | None = None
    teacher_comment: LongText | Literal[""] = ""


class SubmissionRead(BaseModel):
    files: list[FileRead] = []
    model_config = ConfigDict(from_attributes=True)

    id: int
    homework_id: int
    answer_text: str
    status: Literal["submitted", "reviewed", "returned"]
    teacher_comment: str | None
    submitted_at: datetime


class HomeworkRead(BaseModel):
    files: list[FileRead] = []
    model_config = ConfigDict(from_attributes=True)

    id: int
    lesson_id: int
    title: str
    description: str
    deadline: datetime
    created_at: datetime
    history: list[SubmissionRead] = []
    status: Literal["pending", "overdue", "submitted", "reviewed", "returned"] = "pending"
    submission: SubmissionRead | None = None


def read_homework(session, homework_id, user, *, lock=False):
    stmt = select(Homework).options(selectinload(Homework.attempts)).where(Homework.id == homework_id, Homework.lesson_id.in_(select(Lesson.id).where(scope(user))))
    if lock:
        stmt = stmt.with_for_update()
    homework = session.scalar(stmt)
    if homework is None:
        raise HTTPException(404, "Домашнее задание не найдено.")
    return homework


def response(homework):
    attempts = [SubmissionRead.model_validate(row) for row in homework.attempts]
    latest = attempts[-1] if attempts else None
    status = latest.status if latest else "pending"
    if status in ("pending", "returned") and homework.deadline <= datetime.now(timezone.utc):
        status = "overdue"
    return HomeworkRead.model_validate(homework).model_copy(update={
        "submission": latest, "history": attempts, "status": status,
    })


def require_editable(homework):
    if homework.attempts:
        raise HTTPException(409, "После отправки решения изменять или удалять задание нельзя.")


@router.post("", status_code=201)
def create_homework(
    data: HomeworkCreate,
    idempotency_key: Annotated[str | None, Header(min_length=1, max_length=128, pattern=r"^[!-~]+$")] = None,
    user=Depends(tutor),
) -> HomeworkRead:
    if idempotency_key:
        idempotency_key = f"{user['id']}:{idempotency_key}"
    values = data.model_dump(exclude={"files"})
    if idempotency_key:
        # Keep the original fingerprint even if the teacher later edits the terms.
        values["request_key"] = idempotency_key
        values["request_hash"] = sha256(data.model_dump_json().encode()).hexdigest()

    with SessionLocal.begin() as session:
        if session.scalar(select(Lesson).where(Lesson.id == data.lesson_id, scope(user)).with_for_update()) is None:
            raise HTTPException(404, "Занятие не найдено.")
        # PostgreSQL waits for competing inserts, including those from other workers.
        stmt = insert(Homework).values(**values).on_conflict_do_nothing(
            constraint="uq_homeworks_request_key"
        ).returning(Homework)
        homework = session.scalar(stmt)
        if homework is not None:
            homework.files = data.attachments("task")
            session.flush()
        else:
            homework = session.scalar(
                select(Homework).where(Homework.request_key == idempotency_key).with_for_update()
            )
            if homework is None or homework.request_hash != values["request_hash"]:
                raise HTTPException(409, "Ключ запроса уже использован для другого задания.")
        return response(homework)


@router.get("")
def list_homeworks(user=Depends(authenticated)) -> list[HomeworkRead]:
    with SessionLocal() as session:
        rows = session.scalars(select(Homework).join(Lesson).where(scope(user)).options(selectinload(Homework.attempts)).order_by(Homework.id.desc()))
        return [response(row) for row in rows]


@router.get("/{homework_id}")
def get_homework(homework_id: HomeworkId, user=Depends(authenticated)) -> HomeworkRead:
    with SessionLocal() as session:
        return response(read_homework(session, homework_id, user))


@router.put("/{homework_id}")
def edit_homework(homework_id: HomeworkId, data: HomeworkTerms, user=Depends(tutor)) -> HomeworkRead:
    with SessionLocal.begin() as session:
        homework = read_homework(session, homework_id, user, lock=True)
        require_editable(homework)
        if "files" in data.model_fields_set:
            homework.files = data.attachments("task")
            session.flush()
        for field, value in data.model_dump(exclude={"files"}).items():
            setattr(homework, field, value)
        return response(homework)


@router.delete("/{homework_id}", status_code=204)
def delete_homework(homework_id: HomeworkId, user=Depends(tutor)) -> Response:
    with SessionLocal.begin() as session:
        homework = read_homework(session, homework_id, user, lock=True)
        require_editable(homework)
        session.delete(homework)
    return Response(status_code=204)


@router.post("/{homework_id}/submission", status_code=201)
def submit_homework(homework_id: HomeworkId, data: SubmissionCreate, user=Depends(student)) -> SubmissionRead:
    with SessionLocal.begin() as session:
        homework = read_homework(session, homework_id, user, lock=True)
        if homework.attempts and homework.attempts[-1].status != "returned":
            raise HTTPException(409, "Повторная отправка доступна после возврата на доработку.")
        submission = Submission(homework_id=homework_id, answer_text=data.answer_text, files=data.attachments("answer"))
        session.add(submission)
        session.flush()
        return SubmissionRead.model_validate(submission)


@router.patch("/{homework_id}/submission")
def review_submission(homework_id: HomeworkId, data: SubmissionReview, user=Depends(tutor)) -> SubmissionRead:
    with SessionLocal.begin() as session:
        homework = read_homework(session, homework_id, user, lock=True)
        if not homework.attempts:
            raise HTTPException(404, "Решение ещё не отправлено.")
        latest = homework.attempts[-1]
        if latest.status != "submitted" or data.submission_id not in (None, latest.id):
            raise HTTPException(409, "Эта попытка уже проверена. Обновите задание.")
        latest.teacher_comment = data.teacher_comment
        latest.status = data.status
        latest.files.extend(data.attachments("review"))
        session.flush()
        return SubmissionRead.model_validate(latest)


@router.get("/{homework_id}/files/{file_id}")
def download_file(homework_id: HomeworkId, file_id: HomeworkId, user=Depends(authenticated)):
    with SessionLocal() as session:
        task = read_homework(session, homework_id, user)
        files = task.files + [file for attempt in task.attempts for file in attempt.files]
        for file in files:
            if file.id == file_id:
                return Response(file.content, media_type="application/octet-stream", headers={
                    "Content-Disposition": "attachment; filename*=UTF-8''" + quote(file.name, safe=""),
                    "Cache-Control": "private, no-store",
                    "X-Content-Type-Options": "nosniff",
                })
        raise HTTPException(404, "Файл не найден.")
