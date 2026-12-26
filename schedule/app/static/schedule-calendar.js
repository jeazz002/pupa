const monthFormat = new Intl.DateTimeFormat("ru-RU", {
  month: "long", year: "numeric", timeZone: "UTC",
});
const dayFormat = new Intl.DateTimeFormat("ru-RU", {
  weekday: "long", day: "numeric", month: "long", year: "numeric", timeZone: "UTC",
});
const visibleEventsPerDay = 2;

export function isPast(lesson) {
  return new Date(lesson.date + "T" + lesson.time).getTime() + lesson.duration_minutes * 60000 <= Date.now();
}

function todayKey() {
  const now = new Date();
  return new Date(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()))
    .toISOString().slice(0, 10);
}

function monthOf(date) {
  return new Date(date.slice(0, 7) + "-01T00:00:00Z");
}

function button(className, label, onClick) {
  const element = document.createElement("button");
  element.type = "button";
  element.className = className;
  element.textContent = label;
  element.addEventListener("click", onClick);
  return element;
}

export function createScheduleCalendar({ openLesson, createOnDate, hasHomework }) {
  const monthHeading = document.querySelector("#calendar-month");
  const grid = document.querySelector("#calendar-days");
  const dayDialog = document.querySelector("#calendar-day-dialog");
  const dayHeading = document.querySelector("#calendar-day-heading");
  const dayList = document.querySelector("#calendar-day-lessons");
  const closeDay = document.querySelector("#calendar-close-day");
  let month = monthOf(todayKey());
  let lessonsByDate = new Map();
  let selectedDate;

  function eventButton(lesson, fromDayDialog = false) {
    const time = lesson.time.slice(0, 5);
    const isCancelled = lesson.status === "cancelled";
    const element = button("calendar-event", "", () => {
      if (fromDayDialog) dayDialog.close();
      openLesson(lesson.id);
    });
    element.classList.toggle("has-homework", hasHomework(lesson.id));
    element.classList.toggle("past", isPast(lesson));
    element.dataset.lessonId = lesson.id;
    element.classList.toggle("is-cancelled", isCancelled);
    element.setAttribute("aria-label", `${time} ${lesson.subject}, ${lesson.student_name}${hasHomework(lesson.id) ? ", есть ДЗ" : ""}${isCancelled ? ", отменено" : ""}`);
    const clock = document.createElement("time");
    clock.dateTime = lesson.date + "T" + lesson.time;
    clock.textContent = time;
    const subject = document.createElement("span");
    subject.className = "calendar-event-subject";
    subject.textContent = lesson.subject;
    const student = document.createElement("span");
    student.className = "event-name";
    student.textContent = lesson.student_name;
    element.append(clock, subject, student);
    if (isCancelled && fromDayDialog) {
      const status = document.createElement("span");
      status.className = "calendar-event-status";
      status.textContent = "Отменено";
      element.append(status);
    }
    return element;
  }

  function openDay(date, label, lessons) {
    selectedDate = date;
    dayHeading.textContent = label;
    dayList.replaceChildren(...lessons.map((lesson) => {
      const row = document.createElement("li");
      row.append(eventButton(lesson, true));
      return row;
    }));
    dayDialog.showModal();
    closeDay.focus();
  }

  function fillDay(cell, date, today) {
    const key = date.toISOString().slice(0, 10);
    const label = dayFormat.format(date);
    const lessons = lessonsByDate.get(key) ?? [];
    cell.className = "calendar-cell";
    cell.dataset.calendarDate = key;
    const dateButton = button("calendar-day", date.getUTCDate(), () => {
      if (lessons.length) openDay(key, label, lessons);
      else createOnDate?.(key);
    });
    dateButton.disabled = !lessons.length && !createOnDate;
    dateButton.dataset.date = key;
    const action = lessons.length ? "Показать занятия" : createOnDate ? "Создать занятие" : "Нет занятий";
    dateButton.setAttribute("aria-label", `${label}. ${action}`);
    if (key === today) dateButton.setAttribute("aria-current", "date");
    cell.classList.toggle("is-empty", lessons.length === 0);
    cell.append(dateButton);
    if (!lessons.length) return;

    const events = document.createElement("div");
    events.className = "calendar-events";
    for (const lesson of lessons.slice(0, visibleEventsPerDay)) events.append(eventButton(lesson));
    if (lessons.length > visibleEventsPerDay) {
      const more = button("calendar-more", `Ещё ${lessons.length - visibleEventsPerDay}`, () => {
        openDay(key, label, lessons);
      });
      more.setAttribute("aria-label", `Все занятия на ${label}, всего ${lessons.length}`);
      events.append(more);
    }
    cell.append(events);
  }

  function renderMonth() {
    const monthLabel = monthFormat.format(month);
    monthHeading.textContent = monthLabel[0].toUpperCase() + monthLabel.slice(1);
    const year = month.getUTCFullYear();
    const monthIndex = month.getUTCMonth();
    const offset = (month.getUTCDay() + 6) % 7;
    const days = new Date(Date.UTC(year, monthIndex + 1, 0)).getUTCDate();
    const today = todayKey();
    const rows = document.createDocumentFragment();
    for (let weekStart = -offset; weekStart < days; weekStart += 7) {
      const week = document.createElement("tr");
      for (let column = 0; column < 7; column++) {
        const index = weekStart + column;
        const cell = document.createElement("td");
        if (index >= 0 && index < days) {
          fillDay(cell, new Date(Date.UTC(year, monthIndex, index + 1)), today);
        }
        week.append(cell);
      }
      rows.append(week);
    }
    grid.replaceChildren(rows);
  }

  function showDate(date) {
    month = monthOf(date);
    renderMonth();
  }

  for (const [id, delta] of [["#previous-month", -1], ["#next-month", 1]]) {
    document.querySelector(id).addEventListener("click", () => {
      month.setUTCMonth(month.getUTCMonth() + delta);
      renderMonth();
    });
  }
  document.querySelector("#current-month").addEventListener("click", () => showDate(todayKey()));
  closeDay.addEventListener("click", () => dayDialog.close());
  document.querySelector("#calendar-add-lesson").addEventListener("click", () => {
    dayDialog.close();
    createOnDate(selectedDate);
  });

  return {
    showDate,
    render(lessons) {
      lessonsByDate = new Map();
      for (const lesson of lessons) {
        if (!lessonsByDate.has(lesson.date)) lessonsByDate.set(lesson.date, []);
        lessonsByDate.get(lesson.date).push(lesson);
      }
      renderMonth();
    },
  };
}
