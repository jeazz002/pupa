import { teacher, visibleLessons, request as sessionFetch } from "./navigation.js";
import { statusLabels, deadlineFormat } from "./homework-status.js";
const find = (selector) => document.querySelector(selector);
const createForm = find("#create-homework");
const submitForm = find("#submit-homework");
const reviewForm = find("#review-homework");
const dialog = find("#homework-dialog");
const lessonSelect = find("#homework-lesson");
const list = find("#homework-list");
const homework = new Map();
const lessons = new Map();
const query = new URLSearchParams(location.search);
let editingId;
const editor = find("#new-homework");
function openEditor() {
  message("#homework-create-error", "");
  message("#homework-create-status", "");
  editor.showModal();
}
find("#add-task").onclick = () => {
  resetEditor();
  openEditor();
};
find("#dismiss-task").onclick = () => editor.close();
let selectedId;
let savingDetail = false;

function message(selector, text) {
  const element = find(selector);
  element.textContent = text;
  element.hidden = !text;
}

async function request(path, method = "GET", data, key) {
  const headers = new Headers();
  if (data) headers.set("Content-Type", "application/json");
  if (key) headers.set("Idempotency-Key", key);
  const response = await sessionFetch(path, {
    method,
    cache: "no-store",
    headers,
    body: data ? JSON.stringify(data) : undefined,
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    if (typeof body?.detail === "string") throw new Error(body.detail);
    if (response.status === 422) throw new Error("Проверьте заполнение полей.");
    throw new Error("Сервер не смог выполнить запрос.");
  }
  return response.status === 204 ? null : response.json();
}

function showState(element, status) {
  element.dataset.status = status;
  element.textContent = statusLabels[status];
}

function lessonLabel(lesson) {
  const date = lesson.date.split("-").reverse().join(".");
  return `${lesson.subject} · ${lesson.student_name} · ${date} ${lesson.time.slice(0, 5)}`;
}

const listDate = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric", month: "long", hour: "2-digit", minute: "2-digit",
});

function renderList() {
  const student = find("#student-filter").value;
  const status = find("#status-filter").value;
  const priority = teacher
    ? ["submitted", "returned", "overdue", "pending", "reviewed"]
    : ["returned", "overdue", "pending", "submitted", "reviewed"];
  const rows = [...homework.values()].filter(item =>
    (!student || lessons.get(item.lesson_id)?.student_name === student) &&
    (!status || item.status === status)
  ).sort((first, second) => priority.indexOf(first.status) - priority.indexOf(second.status) || Date.parse(first.deadline) - Date.parse(second.deadline));
  list.replaceChildren(...rows.map((item) => {
    const row = find("#homework-row").content.cloneNode(true);
    const lesson = lessons.get(item.lesson_id);
    row.querySelector(".homework-lesson").textContent = lesson ? [lesson.subject, teacher && lesson.student_name].filter(Boolean).join(" · ") : "Занятие №" + item.lesson_id;
    row.querySelector("h3").textContent = item.title;
    row.querySelector(".homework-deadline").textContent =
      "До " + listDate.format(new Date(item.deadline));
    showState(row.querySelector(".homework-state"), item.status);
    const details = row.querySelector("button");
    details.dataset.homeworkId = item.id;
    details.setAttribute("aria-label", "Подробнее: " + item.title);
    details.addEventListener("click", () => openHomework(item.id));
    return row;
  }));
  message("#homework-list-status", rows.length ? "" : (student || status ? "Нет заданий по выбранным фильтрам." : "Пока нет домашних заданий."));
}

function openHomework(id) {
  selectedId = id;
  find("#shared-chat").hidden = true;
  find("#share-task").disabled = false;
  submitForm.reset();
  reviewForm.reset();
  message("#homework-detail-error", "");
  message("#homework-detail-status", "");
  renderDetails();
  dialog.showModal();
}

function renderDetails() {
  const item = homework.get(selectedId);
  const { submission } = item;
  const lesson = lessons.get(item.lesson_id);
  find("#homework-detail-title").textContent = item.title;
  find("#homework-detail-meta").textContent =
    lesson ? [lesson.subject, teacher && lesson.student_name].filter(Boolean).join(" · ") : "Занятие №" + item.lesson_id;
  find("#due").textContent = deadlineFormat.format(new Date(item.deadline));
  find("#homework-detail-description").textContent = item.description;
  find("#task-files").replaceChildren(fileLinks(item, item.files, "task"));
  showState(find("#homework-detail-state"), item.status);
  find("#related-lesson").href = "/schedule?lesson=" + item.lesson_id;
  find("#terms-actions").hidden = !teacher || Boolean(submission);
  const attempts = find("#attempts");
  attempts.replaceChildren();
  const history = document.createElement("details");
  const summary = document.createElement("summary");
  summary.textContent = "Предыдущие попытки (" + (item.history.length - 1) + ")";
  history.append(summary);
  item.history.forEach((attempt, index) => {
    const section = document.createElement("section");
    section.className = "attempt homework-copy";
    const title = document.createElement("h3");
    title.textContent = "Попытка " + (index + 1) + " · " + statusLabels[attempt.status];
    const date = document.createElement("small");
    date.textContent = deadlineFormat.format(new Date(attempt.submitted_at));
    const answer = document.createElement("p");
    answer.textContent = attempt.answer_text;
    const solution = document.createElement("h3");
    solution.textContent = "Решение ученика";
    section.append(title, date, solution, answer, fileLinks(item, attempt.files, "answer"));
    if (attempt.teacher_comment || attempt.files.some(file => file.kind === "review")) {
      const comment = document.createElement("p");
      const heading = document.createElement("h3");
      heading.textContent = "Комментарий репетитора";
      comment.textContent = attempt.teacher_comment;
      section.append(heading, comment, fileLinks(item, attempt.files, "review"));
    }
    if (attempt.id === submission.id) attempts.append(section);
    else history.append(section);
  });
  if (item.history.length > 1) attempts.append(history);
  submitForm.hidden = teacher || (submission && submission.status !== "returned");
  reviewForm.hidden = !teacher || submission?.status !== "submitted";
}

async function loadHomework() {
  const retry = find("#retry-homework");
  retry.hidden = true;
  message("#homework-list-error", "");
  message("#homework-list-status", "Загружаем задания…");
  try {
    const items = await request("/homeworks");
    homework.clear();
    for (const item of items) {
      if (teacher || lessons.has(item.lesson_id)) homework.set(item.id, item);
    }
    renderList();
  } catch {
    message("#homework-list-status", "");
    message("#homework-list-error", "Не удалось загрузить задания.");
    retry.hidden = false;
  }
}

async function loadLessons() {
  lessonSelect.replaceChildren(new Option("Выберите занятие", ""));
  message("#lesson-status", "Загружаем занятия…");
  try {
    lessons.clear();
    for (const lesson of visibleLessons(await request("/lessons"))) {
      lessons.set(lesson.id, lesson);
      lessonSelect.append(new Option(lessonLabel(lesson), lesson.id));
    }
    const filter = find("#student-filter");
    for (const name of [...new Set([...lessons.values()].map(lesson => lesson.student_name))].sort()) {
      filter.append(new Option(name, name));
    }
    if (lessons.has(Number(query.get("lesson")))) lessonSelect.value = query.get("lesson");
    createForm.querySelector("button[type=submit]").disabled = !lessons.size;
    message("#lesson-status", lessons.size ? "" : "Сначала создайте занятие в расписании.");
  } catch {
    message("#lesson-status", "Не удалось загрузить занятия. Обновите страницу.");
  }
}

let pendingCreate;
const saveButton = createForm.querySelector("button[type=submit]");
editor.addEventListener("cancel", event => {
  if (saveButton.disabled && lessons.size) event.preventDefault();
});

async function issueHomework(payload) {
  // A lost response must not turn a retry into a second assignment.
  const body = JSON.stringify(payload);
  if (pendingCreate?.body !== body) {
    pendingCreate = { body, key: crypto.randomUUID() };
  }
  return request("/homeworks", "POST", payload, pendingCreate.key);
}

createForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (saveButton.disabled) return;
  saveButton.disabled = true;
  find("#dismiss-task").disabled = true;
  find("#cancel-edit").disabled = true;
  message("#homework-create-error", "");
  message("#homework-create-status", "Сохраняем задание…");
  const data = Object.fromEntries(new FormData(createForm));
  try {
    const terms = {
      title: data.title, description: data.description,
      deadline: new Date(data.deadline).toISOString(),
    };
    const files = await readFiles(createForm);
    if (files.length || !editingId) terms.files = files;
    if (!terms.description.trim() && !files.length && !homework.get(editingId)?.files.length) {
      throw new Error("Добавьте условие или файл.");
    }
    const wasEditing = Boolean(editingId);
    const item = wasEditing
      ? await request("/homeworks/" + editingId, "PUT", terms)
      : await issueHomework({ ...terms, lesson_id: Number(data.lesson_id) });
    editor.close();
    find("#student-filter").value = "";
    find("#status-filter").value = "";
    homework.set(item.id, item);
    renderList();
    resetEditor();
    message("#homework-list-status", wasEditing ? "Задание изменено." : "Задание создано.");
  } catch (error) {
    message("#homework-create-status", "");
    message("#homework-create-error", "Не удалось сохранить задание. " + error.message);
  } finally {
    saveButton.disabled = false;
    find("#dismiss-task").disabled = false;
    find("#cancel-edit").disabled = false;
  }
});

function resetEditor() {
  pendingCreate = undefined;
  editingId = undefined;
  createForm.reset();
  find("#existing-files").textContent = "";
  lessonSelect.disabled = false;
  find("#cancel-edit").hidden = true;
  find("#create-heading").textContent = "Новое задание";
  createForm.querySelector("[type=submit]").textContent = "Создать задание";
  if (lessons.has(Number(query.get("lesson")))) lessonSelect.value = query.get("lesson");
}

find("#edit-homework").addEventListener("click", () => {
  const item = homework.get(selectedId);
  dialog.close();
  openEditor();
  editingId = item.id;
  find("#create-homework input[type=file]").value = "";
  find("#existing-files").textContent = item.files.length
    ? "Загружено: " + item.files.map(file => file.name).join(", ") + ". Новый набор заменит прежние файлы." : "";
  find("#create-heading").textContent = "Редактировать задание";
  createForm.querySelector("[type=submit]").textContent = "Сохранить изменения";
  find("#cancel-edit").hidden = false;
  lessonSelect.value = item.lesson_id;
  lessonSelect.disabled = true;
  createForm.elements.title.value = item.title;
  createForm.elements.description.value = item.description;
  const date = new Date(item.deadline);
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
  createForm.elements.deadline.value = local.toISOString().slice(0, 16);
  createForm.elements.title.focus();
  message("#homework-create-status", "");
  message("#homework-create-error", "");
});
find("#cancel-edit").addEventListener("click", () => editor.close());
find("#delete-homework").addEventListener("click", async () => {
  const id = selectedId;
  if (!confirm("Удалить задание? Это действие необратимо.")) return;
  try {
    await request("/homeworks/" + id, "DELETE");
    homework.delete(id);
    if (editingId === id) resetEditor();
    dialog.close();
    renderList();
  } catch (error) {
    message("#homework-detail-error", error.message);
  }
});

async function saveSubmission(form, method, success, decision) {
  if (savingDetail) return;
  const item = homework.get(selectedId);
  const button = form.querySelector("button[type=submit]");
  const close = find("#close-homework");
  savingDetail = true;
  button.disabled = true;
  close.disabled = true;
  message("#homework-detail-error", "");
  message("#homework-detail-status", "Сохраняем…");
  try {
    const data = Object.fromEntries(new FormData(form));
    data.files = await readFiles(form);
    if (!data.files.length && !(data.answer_text || data.teacher_comment || "").trim()) {
      throw new Error("Добавьте текст или файл.");
    }
    if (decision) Object.assign(data, { status: decision, submission_id: item.submission.id });
    await request(`/homeworks/${item.id}/submission`, method, data);
    homework.set(item.id, await request("/homeworks/" + item.id));
    form.reset();
    renderList();
    renderDetails();
    message("#homework-detail-status", success);
  } catch (error) {
    message("#homework-detail-status", "");
    message("#homework-detail-error", "Не удалось сохранить. " + error.message);
  } finally {
    savingDetail = false;
    button.disabled = false;
    close.disabled = false;
  }
  if (form.hidden) close.focus();
}

submitForm.addEventListener("submit", (event) => {
  event.preventDefault();
  saveSubmission(submitForm, "POST", "Решение отправлено.");
});
reviewForm.addEventListener("submit", (event) => {
  event.preventDefault();
  saveSubmission(reviewForm, "PATCH", "Проверка сохранена.", event.submitter?.value || "reviewed");
});
dialog.addEventListener("cancel", (event) => {
  if (savingDetail) event.preventDefault();
});
dialog.addEventListener("close", () => {
  list.querySelector(`[data-homework-id="${selectedId}"]`)?.focus();
});
find("#close-homework").addEventListener("click", () => dialog.close());
find("#retry-homework").addEventListener("click", loadHomework);
for (const [value, label] of Object.entries(statusLabels)) {
  find("#status-filter").append(new Option(label, value));
}
find("#student-filter").addEventListener("change", renderList);
find("#status-filter").addEventListener("change", renderList);
await loadLessons();
if (teacher && lessons.has(Number(query.get("lesson")))) openEditor();
await loadHomework();
const taskId = Number(query.get("task"));
if (homework.has(taskId)) openHomework(taskId);

function fileLinks(item, files, kind) {
  const links = document.createElement("div");
  links.className = "file-links";
  for (const file of files.filter(entry => entry.kind === kind)) {
    const link = document.createElement("a");
    link.href = `/homeworks/${item.id}/files/${file.id}`;
    link.download = file.name;
    link.textContent = "↓ Скачать";
    link.setAttribute("aria-label", "Скачать " + file.name);
    links.append(fileRow(file, link));
  }
  return links;
}

async function readFiles(form) {
  const files = Array.from(form.querySelector("input[type=file]").files);
  if (files.length > 5) throw new Error("Выберите до пяти файлов.");
  const result = [];
  for (const file of files) {
    if (!file.size || file.size > 10 * 1024 * 1024) throw new Error("Файл пустой или больше 10 МБ.");
    const data = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result.split(",")[1]);
      reader.onerror = () => reject(new Error("Не удалось прочитать файл."));
      reader.readAsDataURL(file);
    });
    result.push({ name: file.name, data });
  }
  return result;
}

function fileRow(file, download) {
  const row = document.createElement("div");
  row.className = "attachment";
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = file.name;
  button.title = "Открыть файл";
  button.onclick = () => previewFile(file, download?.href);
  row.append(button);
  if (download) row.append(download);
  return row;
}

const preview = find("#preview");
const content = find("#preview-body");
let resource;
let controller;

function releasePreview() {
  controller?.abort();
  content.replaceChildren();
  if (resource) URL.revokeObjectURL(resource);
  resource = undefined;
}

find("#preview-close").onclick = () => preview.close();
preview.onclose = releasePreview;

async function previewFile(file, url) {
  releasePreview();
  controller = new AbortController();
  const { signal } = controller;
  const save = find("#preview-save");
  save.hidden = true;
  find("#preview-name").textContent = file.name;
  content.textContent = "Загружаем файл…";
  preview.showModal();
  try {
    let source = file;
    if (url) {
      const response = await sessionFetch(url, { signal });
      if (!response.ok) throw new Error();
      source = await response.blob();
    }
    if (signal.aborted) return;
    const ext = file.name.split(".").pop().toLowerCase();
    const types = new Map([
      ["png", "image/png"], ["jpg", "image/jpeg"], ["jpeg", "image/jpeg"],
      ["webp", "image/webp"], ["pdf", "application/pdf"],
    ]);
    const type = types.get(ext);
    resource = URL.createObjectURL(source.slice(0, source.size, type || "application/octet-stream"));
    save.href = url || resource;
    save.download = file.name;
    save.hidden = false;
    if (type) {
      const view = document.createElement(ext === "pdf" ? "iframe" : "img");
      view.title = file.name;
      view.onerror = () => { content.textContent = "Не удалось показать файл."; };
      view.src = resource;
      content.replaceChildren(view);
    } else if (ext === "txt" || ext === "csv") {
      const pre = document.createElement("pre");
      const text = await source.slice(0, 100000).text();
      if (signal.aborted) return;
      pre.textContent = text + (source.size > 100000 ? "\n… Показано начало файла." : "");
      content.replaceChildren(pre);
    } else {
      content.textContent = "Для просмотра скачайте файл и откройте его в приложении.";
    }
  } catch {
    if (!signal.aborted) content.textContent = "Не удалось загрузить файл.";
  }
}

for (const input of document.querySelectorAll('.file-picker input')) {
  const selected = document.createElement("div");
  selected.className = "file-links";
  input.closest(".file-picker").after(selected);
  input.onchange = () => selected.replaceChildren(...Array.from(input.files, file => fileRow(file)));
  input.form.addEventListener("reset", () => selected.replaceChildren());
}

find("#share-task").onclick = async event => {
  const button = event.currentTarget;
  const id = selectedId;
  button.disabled = true;
  message("#homework-detail-error", "");
  message("#homework-detail-status", "Отправляем…");
  try {
    const {peer} = await request("/api/chats/homework/" + id, "POST");
    if (selectedId !== id) return;
    find("#shared-chat").href = "/chats?peer=" + peer;
    find("#shared-chat").hidden = false;
    message("#homework-detail-status", "Задание отправлено в чат.");
  } catch (error) {
    if (selectedId !== id) return;
    button.disabled = false;
    message("#homework-detail-status", "");
    message("#homework-detail-error", error.message);
  }
};
