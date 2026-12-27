from datetime import date as DateValue, time as TimeValue, timedelta
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Path as ApiPath
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from psycopg.errors import ForeignKeyViolation
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from .database import SessionLocal

from .models import Lesson, Homework

from fastapi import APIRouter, Depends
from .main import session as authenticated, ROOT
app = APIRouter(dependencies=[Depends(authenticated)])
app_directory = ROOT / 'static'
LessonId = Annotated[int, ApiPath(gt=0, le=2147483647)]
DurationMinutes = Annotated[int, Field(ge=15, le=240, strict=True)]
SCHEDULE_FIELDS = ("date", "time", "duration_minutes")


LessonText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, pattern=r"^[^\x00]+$")]


def tutor(user=Depends(authenticated)):
    if user['role'] != 'tutor':
        raise HTTPException(403, 'Доступно репетитору.')
    return user

def student(user=Depends(authenticated)):
    if user['role'] != 'student':
        raise HTTPException(403, 'Доступно ученику.')
    return user

def scope(user):
    return (Lesson.tutor_id if user['role'] == 'tutor' else Lesson.student_id) == user['id']

def check_student(db, tutor_id, student_id):
    if not db.scalar(text('SELECT 1 FROM tutor_students WHERE tutor_id=:t AND student_id=:s'),
                     {'t': tutor_id, 's': student_id}):
        raise HTTPException(403, 'Ученик не связан с репетитором.')

class LessonFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("date", "time", mode="before", check_fields=False)
    @classmethod
    def validate_local_input(cls, value):
        if not isinstance(value, (str, DateValue, TimeValue)):
            raise ValueError("Укажите дату или время строкой.")
        return value

    @field_validator("time", check_fields=False)
    @classmethod
    def local_time(cls, value):
        if value.tzinfo is not None:
            raise ValueError("Укажите местное время без часового пояса.")
        return value


class LessonCreate(LessonFields):

    subject: LessonText
    student_id: int
    date: DateValue
    time: TimeValue
    duration_minutes: DurationMinutes = 60


class LessonRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # Earlier versions accepted empty subjects and names. Keep those rows readable.
    id: int
    subject: str
    student_id: int
    student_name: str
    date: DateValue
    time: TimeValue
    duration_minutes: int
    status: Literal["scheduled", "cancelled"]


class LessonUpdate(LessonFields):

    subject: LessonText | None = None
    student_id: int | None = None
    date: DateValue | None = None
    time: TimeValue | None = None
    duration_minutes: DurationMinutes | None = None
    status: Literal["cancelled"] | None = None

    @field_validator("subject", "student_id", "date", "time", "duration_minutes", "status")
    @classmethod
    def reject_null(cls, value):
        if value is None:
            raise ValueError("Поле нельзя обнулить")
        return value

    @model_validator(mode="after")
    def require_changes(self):
        if not self.model_fields_set:
            raise ValueError("Передайте хотя бы одно поле")
        return self


def lock_schedule(session: Session) -> None:
    # Keep conflict checks and writes atomic across API workers for the shared schedule.
    session.execute(text("SELECT pg_advisory_xact_lock(1280196440, 1)"))


def time_since_midnight(value: TimeValue) -> timedelta:
    return timedelta(
        hours=value.hour, minutes=value.minute, seconds=value.second,
        microseconds=value.microsecond,
    )


def validate_lesson_slot(session: Session, lesson: Lesson) -> None:
    start = time_since_midnight(lesson.time)
    end = start + timedelta(minutes=lesson.duration_minutes)
    if end >= timedelta(days=1):
        raise HTTPException(
            status_code=422, detail="Занятие должно закончиться до полуночи в тот же день."
        )
    if lesson.status == "cancelled":
        return

    query = select(Lesson.time, Lesson.duration_minutes).where(
        ((Lesson.tutor_id == lesson.tutor_id) | (Lesson.student_id == lesson.student_id)), Lesson.date == lesson.date, Lesson.status == "scheduled",
    )
    if lesson.id is not None:
        query = query.where(Lesson.id != lesson.id)
    with session.no_autoflush:
        for other_time, other_duration in session.execute(query):
            other_start = time_since_midnight(other_time)
            other_end = other_start + timedelta(minutes=other_duration)
            if start < other_end and other_start < end:
                raise HTTPException(
                    status_code=409,
                    detail="Это время пересекается с другим занятием. Выберите другое время или продолжительность.",
                )


@app.get("/schedule", include_in_schema=False)
def schedule() -> FileResponse:
    return FileResponse(app_directory / "schedule.html")


@app.get("/homework", include_in_schema=False)
def homework_page() -> FileResponse:
    return FileResponse(app_directory / "homework.html")


@app.post("/lessons", status_code=201)
def create_lesson(lesson: LessonCreate, user=Depends(tutor)) -> LessonRead:
    new_lesson = Lesson(tutor_id=user["id"], **lesson.model_dump())
    with SessionLocal() as session:
        lock_schedule(session)
        check_student(session, user["id"], lesson.student_id)
        validate_lesson_slot(session, new_lesson)
        session.add(new_lesson)
        session.commit()
        session.refresh(new_lesson)
        return LessonRead.model_validate(new_lesson)


@app.get("/lessons")
def get_lessons(user=Depends(authenticated)) -> list[LessonRead]:
    with SessionLocal() as session:
        lessons = session.scalars(select(Lesson).where(scope(user)).order_by(Lesson.id))
        return [LessonRead.model_validate(lesson) for lesson in lessons]


@app.patch("/lessons/{lesson_id}")
def update_lesson(lesson_id: LessonId, update: LessonUpdate, user=Depends(tutor)) -> LessonRead:
    changes = update.model_dump(exclude_unset=True)
    with SessionLocal() as session:
        lock_schedule(session)
        lesson = session.scalar(select(Lesson).where(Lesson.id == lesson_id, scope(user)).with_for_update())
        if lesson is None:
            raise HTTPException(status_code=404, detail="Занятие не найдено")
        if lesson.status == "cancelled" and changes != {"status": "cancelled"}:
            raise HTTPException(
                status_code=409, detail="Отменённое занятие нельзя редактировать"
            )

        if "student_id" in changes:
            check_student(session, user["id"], changes["student_id"])
            if changes["student_id"] != lesson.student_id and session.scalar(
                select(Homework.id).where(Homework.lesson_id == lesson.id).limit(1)
            ):
                raise HTTPException(409, 'У занятия уже есть задания. Создайте другое занятие для этого ученика.')
        slot_changed = any(
            field in changes and changes[field] != getattr(lesson, field)
            for field in SCHEDULE_FIELDS
        )
        for field, value in changes.items():
            setattr(lesson, field, value)
        if slot_changed or "student_id" in changes:
            validate_lesson_slot(session, lesson)
        session.flush()
        session.refresh(lesson)
        result = LessonRead.model_validate(lesson)
        session.commit()
        return result


@app.delete("/lessons/{lesson_id}", status_code=204, response_class=Response)
def delete_lesson(lesson_id: LessonId, user=Depends(tutor)) -> Response:
    try:
        with SessionLocal() as session:
            lock_schedule(session)
            # Issue a direct DELETE so future ORM relationships cannot cascade it.
            statement = delete(Lesson).where(Lesson.id == lesson_id, scope(user)).returning(Lesson.id)
            if session.execute(statement).scalar_one_or_none() is None:
                raise HTTPException(status_code=404, detail="Занятие не найдено")
            session.commit()
    except IntegrityError as exc:
        if not isinstance(exc.orig, ForeignKeyViolation):
            raise
        raise HTTPException(
            status_code=409, detail="Занятие нельзя удалить, пока с ним связаны другие записи."
        ) from exc
    return Response(status_code=204)
