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
  <a href="/">Кабинет</a><a href="/chats">Чаты</a><a href="/schedule">Расписание</a>
  <a href="/homework">Домашние задания</a>
</nav></div>`;
for (const link of header.querySelectorAll("a")) {
  if (link.pathname === location.pathname) link.setAttribute("aria-current", "page");
}


const me = await (await fetch("/api/auth/me")).json();
if (!me.user?.email_verified) {
  location.replace("/");
  throw new Error("Требуется вход");
}
export const user = me.user;
export const teacher = user.role === "tutor";
document.body.classList.toggle("student", !teacher);
export const visibleLessons = rows => rows;
export async function request(path, options = {}) {
  const headers = new Headers(options.headers);
  headers.set("X-App-Request", "1");
  headers.set("X-CSRF-Token", me.csrf);
  const response = await fetch(path, {...options, headers});
  if (response.status === 401) location.replace("/");
  return response;
}
