const header = document.querySelector(".site-header");
header.innerHTML = `<div class="header-content">
        <div class="brand">
          <svg width="27" height="27" viewBox="0 0 28 28" aria-hidden="true">
            <path d="M21 6a10 10 0 1 0 0 16" fill="none" stroke="currentColor"
              stroke-width="2.8" stroke-linecap="round"/>
          </svg>
          <span>connexion<span class="brand-dot">.</span></span>
        </div>
<nav aria-label="Разделы">
  <a href="/schedule">Расписание</a>
  <a href="/homework">Домашние задания</a>
</nav></div>`;
for (const link of header.querySelectorAll("a")) {
  if (link.pathname === location.pathname) link.setAttribute("aria-current", "page");
}

const menu = document.createElement("details");
menu.className = "demo";
menu.innerHTML = `<summary></summary><div>
  <strong>Демонстрационный режим</strong>
  <p class="muted">Только интерфейс, без проверки прав.</p>
  <label>Роль<select id="demo-role"><option value="teacher">Репетитор</option><option value="student">Ученик</option></select></label>
  <label>Демо-ученик<select id="demo-name"></select></label>
</div>`;
header.querySelector(".header-content").append(menu);
const role = menu.querySelector("#demo-role");
const student = menu.querySelector("#demo-name");
export const teacher = sessionStorage.getItem("demo-role") !== "student";
role.value = teacher ? "teacher" : "student";
document.body.classList.toggle("student", !teacher);
function updateLabel() {
  menu.querySelector("summary").textContent = "Демо · " + (teacher ? "Репетитор" : student.value || "Ученик");
}
updateLabel();
export function visibleLessons(rows) {
  const names = [...new Set(rows.map(row => row.student_name))].sort();
  student.replaceChildren(...names.map(name => new Option(name, name)));
  student.disabled = !names.length;
  const saved = sessionStorage.getItem("demo-name");
  if (names.includes(saved)) student.value = saved;
  updateLabel();
  return teacher ? rows : rows.filter(row => row.student_name === student.value);
}
menu.addEventListener("change", () => {
  sessionStorage.setItem("demo-role", role.value);
  if (student.value) sessionStorage.setItem("demo-name", student.value);
  location.replace(location.pathname);
});
document.addEventListener("click", event => {
  if (!menu.contains(event.target)) menu.open = false;
});
window.addEventListener("pageshow", event => {
  if (event.persisted) location.reload();
});
