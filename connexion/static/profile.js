const id = new URLSearchParams(location.search).get("id");
const statusLine = document.querySelector(".person-profile p");

async function loadProfile() {
  const response = await fetch("/api/connections", { cache: "no-store" });
  if (response.status === 401) {
    location.replace("/");
    return;
  }
  if (!response.ok) throw new Error("Ошибка загрузки");
  const { connections } = await response.json();
  const person = connections.find(item => String(item.id) === id);
  if (!person) {
    statusLine.textContent = "Профиль недоступен.";
    return;
  }
  document.title = person.name + " · connexion";
  document.querySelector(".person-profile h1").textContent = person.name;
  const avatar = document.querySelector(".person-profile .connection-avatar");
  avatar.textContent = Array.from(person.name)[0]?.toUpperCase() || "";
  avatar.hidden = false;
  statusLine.textContent = person.role === "tutor" ? "Репетитор" : "Ученик";
}

loadProfile().catch(() => {
  statusLine.textContent = "Не удалось загрузить профиль. Обновите страницу.";
});
