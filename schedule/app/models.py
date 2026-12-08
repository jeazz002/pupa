from datetime import date as DateValue, time as TimeValue

from sqlalchemy import CheckConstraint, Date, Identity, Integer, Text, Time
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base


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
    student_name: Mapped[str] = mapped_column(Text)
    date: Mapped[DateValue] = mapped_column(Date)
    time: Mapped[TimeValue] = mapped_column(Time)
    status: Mapped[str] = mapped_column(Text, server_default="scheduled")
    duration_minutes: Mapped[int] = mapped_column(Integer, server_default="60")
