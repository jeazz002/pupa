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
from .homework import router as homework_router
from .models import Lesson

app = FastAPI(title="connexion")
app_directory = Path(__file__).resolve().parent
app.mount("/static", StaticFiles(directory=app_directory / "static"), name="static")
app.include_router(homework_router)

LessonId = Annotated[int, ApiPath(gt=0, le=2147483647)]
DurationMinutes = Annotated[int, Field(ge=15, le=240, strict=True)]
SCHEDULE_FIELDS = ("date", "time", "duration_minutes")


LessonText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, pattern=r"^[^\x00]+$")]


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
    student_name: LessonText
    date: DateValue
    time: TimeValue
    duration_minutes: DurationMinutes = 60


class LessonRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # Earlier versions accepted empty subjects and names. Keep those rows readable.
    id: int
    subject: str
    student_name: str
    date: DateValue
    time: TimeValue
    duration_minutes: int
    status: Literal["scheduled", "cancelled"]


class LessonUpdate(LessonFields):

    subject: LessonText | None = None
    student_name: LessonText | None = None
    date: DateValue | None = None
    time: TimeValue | None = None
    duration_minutes: DurationMinutes | None = None
    status: Literal["cancelled"] | None = None

    @field_validator("subject", "student_name", "date", "time", "duration_minutes", "status")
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

    # Until tutor ownership is implemented, all scheduled lessons share one timetable.
    query = select(Lesson.time, Lesson.duration_minutes).where(
        Lesson.date == lesson.date, Lesson.status == "scheduled",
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
    return FileResponse(app_directory / "templates" / "schedule.html")


@app.get("/homework", include_in_schema=False)
def homework_page() -> FileResponse:
    return FileResponse(app_directory / "templates" / "homework.html")


@app.get("/", response_class=HTMLResponse)
def home() -> str:
    return """<!doctype html>
<html lang="ru">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Платформа для репетиторов</title>
  </head>
  <body>
    <main>
      <h1>connexion</h1>
      <a href="/schedule">Расписание</a>
      <a href="/homework">Домашние задания</a>
    </main>
  </body>
</html>"""

@app.get("/hello")
def hello() -> dict:
    return {
        "message": "Привет!",
        "project": "Платформа для репетиторов"
    }

@app.post("/lessons", status_code=201)
def create_lesson(lesson: LessonCreate) -> LessonRead:
    new_lesson = Lesson(**lesson.model_dump())
    with SessionLocal() as session:
        lock_schedule(session)
        validate_lesson_slot(session, new_lesson)
        session.add(new_lesson)
        session.commit()
        session.refresh(new_lesson)
        return LessonRead.model_validate(new_lesson)


@app.get("/lessons")
def get_lessons() -> list[LessonRead]:
    with SessionLocal() as session:
        lessons = session.scalars(select(Lesson).order_by(Lesson.id))
        return [LessonRead.model_validate(lesson) for lesson in lessons]


@app.patch("/lessons/{lesson_id}")
def update_lesson(lesson_id: LessonId, update: LessonUpdate) -> LessonRead:
    changes = update.model_dump(exclude_unset=True)
    with SessionLocal() as session:
        lock_schedule(session)
        lesson = session.get(Lesson, lesson_id, with_for_update=True)
        if lesson is None:
            raise HTTPException(status_code=404, detail="Занятие не найдено")
        if lesson.status == "cancelled" and changes != {"status": "cancelled"}:
            raise HTTPException(
                status_code=409, detail="Отменённое занятие нельзя редактировать"
            )

        slot_changed = any(
            field in changes and changes[field] != getattr(lesson, field)
            for field in SCHEDULE_FIELDS
        )
        for field, value in changes.items():
            setattr(lesson, field, value)
        if slot_changed:
            validate_lesson_slot(session, lesson)
        result = LessonRead.model_validate(lesson)
        session.commit()
        return result


@app.delete("/lessons/{lesson_id}", status_code=204, response_class=Response)
def delete_lesson(lesson_id: LessonId) -> Response:
    try:
        with SessionLocal() as session:
            lock_schedule(session)
            # Issue a direct DELETE so future ORM relationships cannot cascade it.
            statement = delete(Lesson).where(Lesson.id == lesson_id).returning(Lesson.id)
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


@app.get("/db-check")
def db_check() -> dict[str, str | int]:
    try:
        with SessionLocal() as session:
            result = session.execute(text("SELECT 1")).scalar_one()
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503, detail="Не удалось выполнить запрос к PostgreSQL"
        ) from exc

    return {"status": "ok", "result": result}
