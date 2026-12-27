import { teacher, visibleLessons, request } from "./navigation.js";
import { statusLabels, deadlineFormat } from "./homework-status.js";
import { createScheduleCalendar, isPast } from "./schedule-calendar.js";

const form = document.querySelector("#lesson-form");
const submitButton = form.querySelector('button[type="submit"]');
const formStatus = document.querySelector("#form-status");
const formError = document.querySelector("#form-error");
const list = document.querySelector("#lessons");
const listStatus = document.querySelector("#list-status");
const listError = document.querySelector("#list-error");
const retryButton = document.querySelector("#retry");
const rowTemplate = document.querySelector("#lesson-row");
const lessons = new Map();
const deletedLessonIds = new Set();
const dateFormat = new Intl.DateTimeFormat("ru-RU", {
  dateStyle: "short", timeZone: "UTC",
});
const dialog = document.querySelector("#lesson-dialog");
const summary = document.querySelector("#lesson-summary");
const editForm = document.querySelector("#edit-form");
const confirmation = document.querySelector("#cancel-confirmation");
const editButton = document.querySelector("#edit-lesson");
const cancelButton = document.querySelector("#cancel-lesson");
const closeButton = document.querySelector("#close-lesson");
const dialogStatus = document.querySelector("#dialog-status");
const dialogError = document.querySelector("#dialog-error");
const deleteDialog = document.querySelector("#delete-dialog");
const deleteButton = document.querySelector("#delete-lesson");
const confirmDelete = document.querySelector("#confirm-delete");
const keepLesson = document.querySelector("#keep-lesson");
const deleteStatus = document.querySelector("#delete-status");
const deleteError = document.querySelector("#delete-error");
let selectedLessonId;
let originalEditValues;
let updatingLesson = false;
let view = "calendar";
const calendarPanel = document.querySelector("#calendar-panel");
const calendarView = document.querySelector("#calendar-view");
const listView = document.querySelector("#list-view");
let linked = new Map();
let homeworkNotice = "Загружаем задания…";
const calendar = createScheduleCalendar({
  openLesson, createOnDate: teacher ? createOnDate : null, hasHomework: id => linked.has(id),
});

function renderLinked(id) {
  const box = document.querySelector("#linked-homeworks");
  box.replaceChildren();
  for (const item of linked.get(id) ?? []) {
    const row = document.createElement("p");
    const link = document.createElement("a");
    link.href = "/homework?task=" + item.id;
    link.textContent = item.title;
    row.append(link, " · " + deadlineFormat.format(new Date(item.deadline)) + " · " + statusLabels[item.status]);
    box.append(row);
  }
  if (!box.childElementCount) box.textContent = homeworkNotice || "Заданий пока нет.";
  document.querySelector("#issue-homework").href = "/homework?lesson=" + id + "#new-homework";
}

async function loadLinked() {
  try {
    const res = await request("/homeworks", { cache: "no-store" });
    if (!res.ok) throw new Error();
    const groups = new Map();
    for (const item of await res.json()) {
      if (!groups.has(item.lesson_id)) groups.set(item.lesson_id, []);
      groups.get(item.lesson_id).push(item);
    }
    linked = groups;
    homeworkNotice = "";
  } catch {
    linked.clear();
    homeworkNotice = "Не удалось загрузить задания. Обновите страницу.";
  }
  renderLessons();
  if (dialog.open) renderLinked(selectedLessonId);
}


const editor = document.querySelector("#create-lesson");
document.querySelector("#add-lesson").onclick = () => createOnDate("");
document.querySelector("#dismiss-create").onclick = () => editor.close();
function createOnDate(date) {
  editor.showModal();
  form.elements.namedItem("date").value = date;
  showMessage(formError, "");
  showMessage(formStatus, "");
  form.elements.namedItem("subject").focus();
}

function openLesson(lessonId) {
  selectedLessonId = lessonId;
  showDetails();
  dialog.showModal();
  closeButton.focus();
}

function setView(nextView) {
  view = nextView;
  past.hidden = view === "calendar" || !past.querySelector("li");
  const showCalendar = view === "calendar";
  calendarPanel.hidden = !showCalendar;
  list.hidden = showCalendar || lessons.size === 0;
  calendarView.setAttribute("aria-pressed", showCalendar);
  listView.setAttribute("aria-pressed", !showCalendar);
  document.querySelector(".schedule-layout").classList.toggle("calendar-mode", showCalendar);
}

function showMessage(element, message) {
  element.textContent = message;
  element.hidden = !message;
}

function formatDate(date) {
  return dateFormat.format(new Date(date + "T00:00:00Z"));
}

function formatTimeRange(lesson) {
  const [hours, minutes, seconds] = lesson.time.split(":");
  const end = Number(hours) * 60 + Number(minutes) + lesson.duration_minutes;
  const endHours = String(Math.floor(end / 60) % 24).padStart(2, "0");
  const endMinutes = String(end % 60).padStart(2, "0");
  const suffix = Number(seconds) ? ":" + seconds : "";
  return `${hours}:${minutes}${suffix}–${endHours}:${endMinutes}${suffix}`;
}

async function lessonError(response, fallback) {
  if ([404, 409, 422].includes(response.status)) {
    const { detail } = await response.json();
    if (typeof detail === "string") return detail;
    if (response.status === 422) return "Проверьте дату, время и продолжительность (15–240 минут).";
  }
  return fallback;
}

const past = document.querySelector("#past");
function renderLessons() {
  const sorted = [...lessons.values()].sort((first, second) =>
    first.date.localeCompare(second.date) ||
    first.time.localeCompare(second.time) ||
    first.id - second.id
  );
  const previous = sorted.filter(isPast).reverse();
  const upcoming = sorted.filter(lesson => !isPast(lesson));
  function makeRow(lesson) {
    const row = rowTemplate.content.cloneNode(true);
    row.querySelector("h3").textContent = lesson.subject;
    row.querySelector(".lesson-student").textContent = lesson.student_name;
    if (lesson.status === "cancelled") {
      row.querySelector(".lesson").classList.add("is-cancelled");
      row.querySelector(".lesson-status").hidden = false;
    }

    const detailsButton = row.querySelector(".details-button");
    detailsButton.dataset.lessonId = lesson.id;
    detailsButton.setAttribute("aria-label", "Подробнее: " + lesson.subject);
    detailsButton.addEventListener("click", () => openLesson(lesson.id));

    const dateTime = row.querySelector("time");
    dateTime.dateTime = lesson.date + "T" + lesson.time;
    const dateLabel = document.createElement("span");
    dateLabel.textContent = formatDate(lesson.date);
    const timeLabel = document.createElement("span");
    timeLabel.textContent = formatTimeRange(lesson);
    dateTime.append(dateLabel, timeLabel);
    row.querySelector(".lesson").classList.toggle("past", isPast(lesson));
    return row;
  }
  list.replaceChildren(...upcoming.map(makeRow));
  past.querySelector("ul").replaceChildren(...previous.map(makeRow));
  past.querySelector("summary").textContent = "Прошедшие занятия (" + previous.length + ")";
  past.hidden = view === "calendar" || !previous.length;
  list.hidden = view === "calendar" || sorted.length === 0;
  calendar.render(sorted);
}

async function loadLessons() {
  const beforeRequest = new Map(lessons);
  retryButton.disabled = true;
  listError.hidden = true;
  showMessage(listStatus, "Загружаем расписание…");
  try {
    const response = await request("/lessons", { cache: "no-store" });
    if (!response.ok) throw new Error("Не удалось загрузить занятия");
    for (const lesson of visibleLessons(await response.json())) {
      if (!deletedLessonIds.has(lesson.id) && lessons.get(lesson.id) === beforeRequest.get(lesson.id)) {
        lessons.set(lesson.id, lesson);
      }
    }
    renderLessons();
    showMessage(listStatus, lessons.size ? "" : "Пока нет занятий.");
  } catch {
    showMessage(listStatus, "");
    listError.hidden = false;
  } finally {
    retryButton.disabled = false;
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (submitButton.disabled) return;

  showMessage(formError, "");
  const data = Object.fromEntries(new FormData(form));
  data.subject = data.subject.trim();
  data.student_id = Number(data.student_id);
  data.duration_minutes = Number(data.duration_minutes);
  if (!data.subject || !data.student_id) {
    showMessage(formStatus, "");
    showMessage(formError, "Укажите предмет и имя ученика.");
    return;
  }

  submitButton.disabled = true;
  showMessage(formStatus, "Сохраняем занятие…");
  try {
    const response = await request("/lessons", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    if (!response.ok) {
      showMessage(formStatus, "");
      showMessage(formError, await lessonError(response, "Не удалось сохранить занятие."));
      return;
    }

    const lesson = await response.json();
    lessons.set(lesson.id, lesson);
    if (view === "calendar") calendar.showDate(lesson.date);
    renderLessons();
    if (!retryButton.disabled) showMessage(listStatus, "");
    form.reset();
    editor.close();
  } catch {
    showMessage(formStatus, "");
    showMessage(formError, "Не удалось подтвердить сохранение. Проверьте расписание перед повторной отправкой.");
  } finally {
    submitButton.disabled = false;
  }
});

function showDialogView(view, title) {
  document.querySelector("#dialog-heading").textContent = title;
  for (const section of [summary, editForm, confirmation]) {
    section.hidden = section !== view;
  }
  showMessage(dialogStatus, "");
  showMessage(dialogError, "");
}

function showDetails() {
  const lesson = lessons.get(selectedLessonId);
  const cancelled = lesson.status === "cancelled";
  const fields = {
    ...lesson,
    date: formatDate(lesson.date),
    time: formatTimeRange(lesson),
    duration_minutes: lesson.duration_minutes + " мин",
    status: cancelled ? "Отменено" : "Запланировано",
  };
  for (const field of summary.querySelectorAll("[data-field]")) {
    field.textContent = fields[field.dataset.field];
  }
  renderLinked(selectedLessonId);
  editButton.hidden = cancelled;
  cancelButton.hidden = cancelled;
  showDialogView(summary, "Детали занятия");
  if (dialog.open) closeButton.focus();
}

async function patchLesson(changes, successMessage) {
  if (updatingLesson) return;
  updatingLesson = true;
  const buttons = dialog.querySelectorAll("button");
  buttons.forEach((button) => { button.disabled = true; });
  showMessage(dialogError, "");
  showMessage(dialogStatus, "Сохраняем изменения…");
  try {
    const response = await request("/lessons/" + selectedLessonId, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(changes),
    });
    if (!response.ok) {
      showMessage(dialogStatus, "");
      showMessage(dialogError, await lessonError(response, "Не удалось сохранить изменения."));
      return;
    }

    const lesson = await response.json();
    lessons.set(lesson.id, lesson);
    renderLessons();
  } catch {
    showMessage(dialogStatus, "");
    showMessage(dialogError, "Не удалось подтвердить изменения. Проверьте расписание.");
    return;
  } finally {
    updatingLesson = false;
    buttons.forEach((button) => { button.disabled = false; });
  }
  showDetails();
  showMessage(dialogStatus, successMessage);
}

editButton.addEventListener("click", () => {
  const lesson = lessons.get(selectedLessonId);
  for (const name of ["subject", "student_id", "date", "time", "duration_minutes"]) {
    editForm.elements.namedItem(name).value = lesson[name];
  }
  originalEditValues = Object.fromEntries(new FormData(editForm));
  showDialogView(editForm, "Редактирование занятия");
  editForm.elements.namedItem("subject").focus();
});

editForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const fields = Object.fromEntries(new FormData(editForm));
  fields.subject = fields.subject.trim();

  if (!fields.subject || !fields.student_id) {
    showMessage(dialogError, "Укажите предмет и имя ученика.");
    return;
  }
  const changes = Object.fromEntries(
    Object.entries(fields).filter(([name, value]) => value !== originalEditValues[name])
  );
  if (!Object.keys(changes).length) {
    showDetails();
    return;
  }
  if ("duration_minutes" in changes) {
    changes.duration_minutes = Number(changes.duration_minutes);
  }
  if ("student_id" in changes) changes.student_id = Number(changes.student_id);
  patchLesson(changes, "Изменения сохранены.");
});

cancelButton.addEventListener("click", () => {
  showDialogView(confirmation, "Отменить занятие?");
  confirmation.querySelector("[data-back]").focus();
});

document.querySelector("#confirm-cancel").addEventListener("click", () => {
  patchLesson({ status: "cancelled" }, "Занятие отменено.");
});

deleteButton.addEventListener("click", () => {
  showMessage(deleteStatus, "");
  showMessage(deleteError, "");
  deleteDialog.showModal();
});

keepLesson.addEventListener("click", () => deleteDialog.close());
deleteDialog.addEventListener("cancel", (event) => {
  if (confirmDelete.disabled) event.preventDefault();
});

confirmDelete.addEventListener("click", async () => {
  if (confirmDelete.disabled) return;
  const lessonId = selectedLessonId;
  confirmDelete.disabled = true;
  keepLesson.disabled = true;
  showMessage(deleteStatus, "Удаляем занятие…");
  showMessage(deleteError, "");
  try {
    const response = await request("/lessons/" + lessonId, { method: "DELETE" });
    if (!response.ok) {
      showMessage(deleteError, await lessonError(response, "Не удалось удалить занятие."));
      return;
    }

    deletedLessonIds.add(lessonId);
    lessons.delete(lessonId);
    renderLessons();
    deleteDialog.close();
    dialog.close();
    showMessage(listStatus, lessons.size ? "Занятие удалено." : "Занятие удалено. Пока нет занятий.");
    document.querySelector("#lessons-heading").focus();
  } catch {
    showMessage(deleteError, "Не удалось подтвердить удаление. Обновите расписание и проверьте запись.");
  } finally {
    showMessage(deleteStatus, "");
    confirmDelete.disabled = false;
    keepLesson.disabled = false;
  }
});

for (const button of dialog.querySelectorAll("[data-back]")) {
  button.addEventListener("click", showDetails);
}
closeButton.addEventListener("click", () => dialog.close());
dialog.addEventListener("cancel", (event) => {
  if (updatingLesson) event.preventDefault();
});
dialog.addEventListener("close", () => {
  const visibleSchedule = view === "calendar" ? calendarPanel : list.parentElement;
  const lesson = lessons.get(selectedLessonId);
  const trigger = visibleSchedule.querySelector(`[data-lesson-id="${selectedLessonId}"]`)
    ?? (lesson && visibleSchedule.querySelector(`[data-date="${lesson.date}"]`));
  trigger?.focus();
});

calendarView.addEventListener("click", () => setView("calendar"));
listView.addEventListener("click", () => setView("list"));
retryButton.addEventListener("click", loadLessons);
calendar.render([]);
loadLessons().then(() => {
  const id = Number(new URLSearchParams(location.search).get("lesson"));
  if (lessons.has(id)) {
    calendar.showDate(lessons.get(id).date);
    openLesson(id);
  }
});
loadLinked();

if (teacher) {
  const {connections} = await (await request("/api/connections")).json();
  for (const select of document.querySelectorAll("select[name=student_id]")) {
    select.replaceChildren(new Option("Выберите ученика", ""), ...connections.map(c => new Option(c.name, c.id)));
  }
}
