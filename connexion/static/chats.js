import {request, user} from "./navigation.js";
const peer = document.querySelector("#peer");
const status = document.querySelector("#status");
const messages = document.querySelector("#messages");
const form = document.querySelector("#compose");
const input = document.querySelector("#body");
const {connections} = await (await request("/api/connections")).json();
peer.replaceChildren(...connections.map(c => new Option(c.name, c.id)));
form.hidden = !connections.length;
async function refresh() {
  const id = peer.value;
  if (!id) { status.textContent = "Пока нет собеседников."; return; }
  try {
    const response = await request("/api/chats/" + id);
    if (!response.ok) throw new Error();
    const rows = await response.json();
    if (peer.value !== id) return;
    messages.replaceChildren(...rows.map(row => {
      const item = document.createElement("li");
      const author = row.sender_id === user.id ? "Вы" : peer.selectedOptions[0].text;
      item.textContent = author + " · " + row.text;
      return item;
    }));
    status.textContent = rows.length ? "" : "Начните переписку.";
  } catch { status.textContent = "Не удалось загрузить сообщения."; }
}
peer.onchange = () => { messages.replaceChildren(); input.value = ""; refresh(); };
form.onsubmit = async event => {
  event.preventDefault();
  const button = form.querySelector("button");
  button.disabled = peer.disabled = true;
  try {
    const response = await request("/api/chats/" + peer.value, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({text:input.value})});
    if (!response.ok) throw new Error();
    input.value = "";
    await refresh();
  } catch { status.textContent = "Не удалось отправить сообщение."; }
  finally { button.disabled = peer.disabled = false; }
};
await refresh();
setInterval(() => { if (!document.hidden) refresh(); }, 5000);
