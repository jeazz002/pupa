from datetime import date as DateValue, time as TimeValue
from datetime import datetime

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Identity, Integer, Text, Time, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


from sqlalchemy import table, column, select
from sqlalchemy.orm import column_property
from .security import decrypt

users = table('users', column('id'), column('name_encrypted'))

class Lesson(Base):
    __tablename__ = "lessons"
    __table_args__ = (
        CheckConstraint(
            "status IN ('scheduled', 'cancelled')", name="ck_lessons_status"
        ),
        CheckConstraint(
            "duration_minutes BETWEEN 15 AND 240", name="ck_lessons_duration_minutes"
        ),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    subject: Mapped[str] = mapped_column(Text)
    tutor_id: Mapped[int]
    student_id: Mapped[int] = mapped_column()
    encrypted_name = column_property(
        select(users.c.name_encrypted).where(users.c.id == student_id).scalar_subquery()
    )

    @property
    def student_name(self):
        return decrypt(self.encrypted_name, 'name')
    date: Mapped[DateValue] = mapped_column(Date)
    time: Mapped[TimeValue] = mapped_column(Time)
    status: Mapped[str] = mapped_column(Text, server_default="scheduled")
    duration_minutes: Mapped[int] = mapped_column(Integer, server_default="60")


class Homework(Base):
    files: Mapped[list["HomeworkFile"]] = relationship(lazy="selectin", cascade="all, delete-orphan")
    __tablename__ = "homeworks"
    __table_args__ = (
        UniqueConstraint("request_key", name="uq_homeworks_request_key"),
    )

    request_key: Mapped[str | None] = mapped_column(Text)
    request_hash: Mapped[str | None] = mapped_column(Text)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    lesson_id: Mapped[int] = mapped_column(
        ForeignKey("lessons.id", name="fk_homeworks_lesson_id", ondelete="RESTRICT"),
        index=True,
    )
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


    attempts: Mapped[list["Submission"]] = relationship(
        order_by="Submission.id", viewonly=True
    )


class Submission(Base):
    files: Mapped[list["HomeworkFile"]] = relationship(lazy="selectin", cascade="all, delete-orphan")
    __tablename__ = "submissions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('submitted', 'reviewed', 'returned')", name="ck_submissions_status"
        ),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    homework_id: Mapped[int] = mapped_column(
        ForeignKey("homeworks.id", name="fk_submissions_homework_id", ondelete="RESTRICT"), index=True
    )
    answer_text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="submitted")
    teacher_comment: Mapped[str | None] = mapped_column(Text)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class HomeworkFile(Base):
    __tablename__ = "homework_files"
    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    homework_id: Mapped[int | None] = mapped_column(ForeignKey("homeworks.id", ondelete="CASCADE"))
    submission_id: Mapped[int | None] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"))
    kind: Mapped[str]
    name: Mapped[str]
    content: Mapped[bytes] = mapped_column(deferred=True)
