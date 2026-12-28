const contacts = document.getElementById("contacts");

function failed() {
  const retry = document.createElement("button");
  retry.textContent = "Повторить загрузку";
  retry.onclick = () => location.reload();
  contacts.replaceChildren("Не удалось открыть чаты.", retry);
}

const timeout = setTimeout(failed, 15000);
try {
  const chats = await import("./chats.js?v=6");
  await chats.start();
} catch (error) {
  console.error("Ошибка запуска чатов", error);
  failed();
} finally {
  clearTimeout(timeout);
}
