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
