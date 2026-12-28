import {request, user} from "./navigation.js?v=2";

const get = id => document.getElementById(id);
const panel = document.querySelector(".messenger");
const historyBox = get("history");
const input = get("body");
const picker = get("attachment");
const pending = get("pending-file");
const send = get("compose").querySelector("button");
const clock = new Intl.DateTimeFormat("ru", {hour:"2-digit", minute:"2-digit"});
const date = new Intl.DateTimeFormat("ru", {day:"numeric", month:"long", year:"numeric"});
let contacts = [];
let current;
let generation = 0;
let polling = false;

function node(tag, value, className) {
  const element = document.createElement(tag);
  element.textContent = value;
  if (className) element.className = className;
  return element;
}

async function api(url, options) {
  const response = await request(url, {signal: AbortSignal.timeout(12000), ...options});
  if (!response.ok) throw new Error();
  return response.json();
}

function identity(person, container, preview) {
  const avatar = node("span", Array.from(person.name)[0].toUpperCase(), "avatar");
  avatar.dataset.tone = person.id % 3;
  avatar.setAttribute("aria-hidden", "true");
  const info = node("span", "", "identity");
  const last = person.last;
  if (preview && last) {
    const when = new Date(last.created_at);
    info.append(node("time", date.format(when) === date.format(new Date())
      ? clock.format(when) : when.toLocaleDateString("ru", {day:"2-digit", month:"2-digit"})));
  }
  info.append(node("strong", person.name));
  const role = person.role === "tutor" ? "Репетитор" : "Ученик";
  info.append(node("small", preview && last
    ? (last.sender_id === user.id ? "Вы: " : "") + last.text.split("\n/homework?task=")[0] : role));
  container.replaceChildren(avatar, info);
}

function list() {
  const term = get("search").value.trim().toLowerCase();
  const matches = contacts.filter(p => p.name.toLowerCase().includes(term));
  matches.sort((a,b) => (b.last?.id || 0) - (a.last?.id || 0));
  get("contacts").replaceChildren(...matches.map(person => {
    const button = node("button", "");
    identity(person, button, true);
    if (person === current) button.setAttribute("aria-current", "true");
    button.onclick = () => select(person);
    return button;
  }));
  if (!matches.length) get("contacts").textContent = term ? "Никого не нашли" : "Пока нет собеседников";
}

function bottom() {
  historyBox.scrollTop = historyBox.scrollHeight;
  get("latest").hidden = true;
}

function render(person, jump = false, previousId = Infinity) {
  const nearEnd = historyBox.scrollHeight - historyBox.clientHeight - historyBox.scrollTop < 65;
  const fragment = document.createDocumentFragment();
  let day;
  for (const row of person.rows) {
    const when = new Date(row.created_at);
    const label = date.format(when);
    if (day !== label) {
      day = label;
      fragment.append(node("div", day === date.format(new Date()) ? "Сегодня" : day, "day"));
    }
    const mine = row.sender_id === user.id;
    const bubble = node("div", row.text, mine ? "bubble mine" : "bubble");
    if (row.id > previousId) bubble.classList.add("new");
    const task = /^ДЗ · ([\s\S]+)\n([^\n]+)\n\/homework\?task=(\d+)$/.exec(row.text);
    if (task && Number.isFinite(Date.parse(task[2]))) {
      const link = node("a", "", "task-link");
      link.href = "/homework?task=" + task[3];
      link.append(node("small", "Домашнее задание"), node("strong", task[1]),
        node("span", "До " + new Date(task[2]).toLocaleString("ru", {dateStyle:"medium", timeStyle:"short"})),
        node("span", "Открыть задание →"));
      bubble.replaceChildren(link);
    }
    bubble.setAttribute("aria-label", mine ? "Вы" : person.name);
    if (row.filename) {
      const file = node("a", "↓ " + row.filename, "chat-file");
      file.href = "/api/chats/" + person.id + "/files/" + row.id;
      file.download = row.filename;
      if (row.text === "Файл · " + row.filename) bubble.replaceChildren();
      bubble.append(file);
    }
    const stamp = node("time", clock.format(when));
    if (mine && !row.seen) {
      const dot = node("span", "", "receipt");
      dot.dataset.id = row.id;
      dot.title = "Не прочитано";
      dot.setAttribute("role", "img");
      dot.setAttribute("aria-label", dot.title);
      bubble.append(dot);
    } else if (!row.seen) {
      bubble.dataset.unread = row.id;
    }
    bubble.append(stamp);
    fragment.append(bubble);
  }
  if (!person.rows.length) {
    const empty = node("div", "", "empty");
    identity(person, empty, false);
    empty.append(node("p", "Напишите первое сообщение"));
    fragment.append(empty);
  }
  get("messages").replaceChildren(fragment);
  get("older").hidden = !person.more;
  if (jump || nearEnd) bottom();
  else get("latest").hidden = false;
}

function resize() {
  input.rows = 1;
  input.rows = Math.min(6, Math.max(1, Math.ceil((input.scrollHeight - 20) / 22)));
  pending.hidden = !current?.file;
  pending.querySelector("span").textContent = current?.file?.name || "";
  send.disabled = (!input.value.trim() && !current?.file) || Boolean(current?.sending);
}

function select(person) {
  generation++;
  current = person;
  panel.classList.add("open");
  const profile = get("person");
  profile.href = "/static/profile.html?id=" + person.id;
  identity(person, profile, false);
  get("compose").hidden = false;
  input.value = person.draft;
  resize();
  list();
  get("status").textContent = person.error || "";
  get("older").hidden = get("latest").hidden = true;
  if (person.rows) render(person, true);
  else get("messages").textContent = "Загрузка…";
  refresh();
}

async function refresh() {
  const person = current;
  const token = ++generation;
  try {
    const rows = await api("/api/chats/" + person.id);
    if (token !== generation) return;
    get("status").textContent = person.error || "";
    const previous = person.rows;
    if (previous && previous.at(-1)?.id === rows.at(-1)?.id) {
      const seen = new Set(rows.filter(row => row.seen).map(row => row.id));
      for (const row of previous) if (seen.has(row.id)) row.seen = true;
      for (const dot of historyBox.querySelectorAll(".receipt")) {
        if (seen.has(Number(dot.dataset.id))) dot.remove();
      }
      return;
    }
    const first = rows[0]?.id;
    const prefix = previous?.filter(row => row.id < first) || [];
    if (previous?.length && first > previous.at(-1).id && rows.length === 100) {
      person.rows = rows;
      person.more = true;
    } else {
      person.rows = prefix.concat(rows);
      if (!prefix.length) person.more = rows.length === 100;
    }
    person.last = rows.at(-1);
    list();
    render(person, !previous || person.jump, previous?.at(-1)?.id ?? (previous ? 0 : Infinity));
    person.jump = false;
  } catch {
    if (token === generation) get("status").textContent = "Нет связи. Повторяем загрузку…";
  }
}

get("older").onclick = async () => {
  const person = current;
  const first = person.rows[0].id;
  get("older").disabled = true;
  try {
    const rows = await api("/api/chats/" + person.id + "?before=" + first);
    if (person !== current || person.rows[0].id !== first) return;
    const height = historyBox.scrollHeight;
    const top = historyBox.scrollTop;
    person.rows.unshift(...rows);
    person.more = rows.length === 100;
    render(person);
    historyBox.scrollTop = top + historyBox.scrollHeight - height;
    get("latest").hidden = true;
  } catch {
    if (current === person) get("status").textContent = "Не удалось загрузить историю.";
  } finally {
    get("older").disabled = false;
  }
};

input.oninput = () => {
  current.draft = input.value;
  current.error = "";
  get("status").textContent = "";
  resize();
};
input.onkeydown = event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    if (!send.disabled) get("compose").requestSubmit();
  }
};
get("compose").onsubmit = async event => {
  event.preventDefault();
  const person = current;
  const text = input.value;
  const file = person.file;
  if (person.sending || (!text.trim() && !file)) return;
  person.sending = true;
  send.disabled = true;
  input.focus();
  try {
    const payload = {text};
    if (file) {
      const data = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result.split(",")[1]);
        reader.onerror = reject;
        reader.readAsDataURL(file);
      });
      payload.file = {name:file.name, data};
    }
    await api("/api/chats/" + person.id, {
      method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(payload), signal:AbortSignal.timeout(60000),
    });
    if (person.file === file) person.file = null;
    if (person.draft === text) person.draft = "";
    person.error = "";
    if (person === current) {
      input.value = person.draft;
      person.jump = true;
      await refresh();
    }
  } catch {
    person.error = "Отправка не подтверждена. Проверьте переписку перед повтором.";
    if (person === current) get("status").textContent = person.error;
  } finally {
    person.sending = false;
    if (current === person) resize();
  }
};

get("latest").onclick = bottom;
historyBox.onscroll = () => {
  if (historyBox.scrollHeight - historyBox.scrollTop - historyBox.clientHeight < 60) get("latest").hidden = true;
};
get("back").onclick = () => {
  panel.classList.remove("open");
  get("search").focus();
};
get("search").oninput = list;

async function sync() {
  if (polling || document.hidden) return;
  polling = true;
  try {
    const recent = await api("/api/chats/recent");
    const latest = new Map(recent.map(row => [row.peer, row]));
    let changed = false;
    for (const person of contacts) {
      const row = latest.get(person.id);
      if (row && (!person.last || row.id > person.last.id)) {
        person.last = row;
        changed = true;
      }
    }
    if (changed) list();
  } catch {
    get("status").textContent = "Не удалось обновить список чатов.";
  } finally {
    polling = false;
  }
  checkVisible();
  if (current && (current.rows?.some(row => row.sender_id === user.id && !row.seen) || !current.rows || current.last?.id !== current.rows.at(-1)?.id || get("status").textContent)) await refresh();
}

const observer = new IntersectionObserver(() => checkVisible(), {root:historyBox});
new MutationObserver(() => {
  observer.disconnect();
  historyBox.querySelectorAll("[data-unread]").forEach(el => observer.observe(el));
}).observe(get("messages"), {childList:true});
window.addEventListener("focus", checkVisible);

async function checkVisible() {
  if (!current || document.hidden || !document.hasFocus()) return;
  const person = current;
  const box = historyBox.getBoundingClientRect();
  const items = [...historyBox.querySelectorAll("[data-unread]")].filter(el => {
    const rect = el.getBoundingClientRect();
    return rect.width && rect.bottom > box.top && rect.top < box.bottom;
  });
  if (!items.length || person.marking) return;
  person.marking = true;
  const ids = items.map(el => Number(el.dataset.unread));
  try {
    await api("/api/chats/" + person.id + "/seen", {
      method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(ids),
    });
    for (const el of items) delete el.dataset.unread;
    for (const row of person.rows) if (ids.includes(row.id)) row.seen = true;
  } catch {
    // Следующее обновление повторит отметку видимых сообщений.
  } finally {
    person.marking = false;
  }
}

picker.onchange = () => {
  const file = picker.files[0];
  picker.value = "";
  if (!file) return;
  if (!file.size || file.size > 10 * 1024 * 1024 ||
      !/\.(png|jpe?g|webp|pdf|docx?|pptx|xlsx|txt|csv)$/i.test(file.name)) {
    current.error = "Выберите изображение или документ до 10 МБ.";
  } else {
    current.file = file;
    current.error = "";
  }
  get("status").textContent = current.error;
  resize();
};
get("compose").querySelector("label").onkeydown = event => {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    picker.click();
  }
};
pending.querySelector("button").onclick = () => {
  current.file = null;
  resize();
};

export async function start() {
  const {connections} = await api("/api/connections");
  contacts = connections.map(person => ({...person, draft:""}));
  list();
  if (contacts.length) {
    const initial = sync();
    await Promise.race([initial, new Promise(resolve => setTimeout(resolve, 1200))]);
    select(contacts.find(p => p.id === Number(new URLSearchParams(location.search).get("peer"))) ||
      contacts.slice().sort((a,b) => (b.last?.id || 0) - (a.last?.id || 0))[0]);
    if (matchMedia("(max-width:740px)").matches && contacts.length > 1) panel.classList.remove("open");
    setInterval(sync, 3500);
    document.addEventListener("visibilitychange", sync);
  } else {
    get("messages").append(node("p", "Собеседники появятся после подключения в кабинете.", "empty"));
  }
}
