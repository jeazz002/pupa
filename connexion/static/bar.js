const workspaceHeader = document.querySelector(".site-header");
workspaceHeader.innerHTML = `<div class="header-content">
        <a class="brand" href="/" aria-label="connexion — в кабинет">
          <svg width="27" height="27" viewBox="0 0 28 28" aria-hidden="true">
            <path d="M21 6a10 10 0 1 0 0 16" fill="none" stroke="currentColor"
              stroke-width="2.8" stroke-linecap="round"/>
          </svg>
          <span>connexion<span class="brand-dot">.</span></span>
        </a>
<nav aria-label="Разделы">
  <a href="/">Кабинет</a><a href="/chats">Чаты</a><a href="/schedule">Расписание</a>
  <a href="/homework">Домашние задания</a>
</nav></div>`;
for (const link of workspaceHeader.querySelectorAll("a")) {
  if (link.pathname === location.pathname) link.setAttribute("aria-current", "page");
}



// Safari и Firefox без поддержки настраиваемого select.
if (!CSS.supports("appearance: base-select") && "showPopover" in HTMLElement.prototype) {
  for (const field of document.querySelectorAll("select")) {
    const menu = document.createElement("div");
    menu.className = "choice-menu";
    menu.popover = "auto";
    menu.setAttribute("role", "group");
    menu.setAttribute("aria-label", field.getAttribute("aria-label") || field.labels[0]?.textContent.trim() || "Выбор");
    document.body.append(menu);

    function close() {
      menu.hidePopover();
      field.focus();
    }

    function open() {
      if (field.disabled || !field.options.length) return;
      const buttons = Array.from(field.options, option => {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = option.label;
        button.disabled = option.disabled;
        button.setAttribute("aria-pressed", String(option.selected));
        button.onclick = () => {
          close();
          if (field.selectedIndex === option.index) return;
          field.selectedIndex = option.index;
          field.dispatchEvent(new Event("input", { bubbles: true }));
          field.dispatchEvent(new Event("change", { bubbles: true }));
        };
        return button;
      });
      menu.replaceChildren(...buttons);
      field.closest("dialog")?.append(menu);
      const rect = field.getBoundingClientRect();
      const width = Math.min(innerWidth - 24, Math.max(rect.width, 200));
      menu.style.width = width + "px";
      menu.style.left = Math.max(12, Math.min(rect.left, innerWidth - width - 12)) + "px";
      menu.showPopover();
      const height = menu.offsetHeight;
      menu.style.top = (rect.bottom + height + 12 > innerHeight
        ? Math.max(6, rect.top - height - 6) : rect.bottom + 6) + "px";
      (buttons[field.selectedIndex] || buttons[0]).focus({ preventScroll: true });
    }

    field.addEventListener("mousedown", event => {
      if (event.button === 0) event.preventDefault();
    });
    field.addEventListener("click", event => {
      event.preventDefault();
      open();
    });
    field.addEventListener("keydown", event => {
      if (["Enter", " ", "ArrowDown", "ArrowUp"].includes(event.key)) {
        event.preventDefault();
        open();
      }
    });
    menu.onkeydown = event => {
      if (event.key === "Escape") return close();
      const options = [...menu.querySelectorAll("button:enabled")];
      const index = options.indexOf(document.activeElement);
      const next = { ArrowDown: index + 1, ArrowUp: index - 1, Home: 0, End: options.length - 1 };
      if (Object.hasOwn(next, event.key)) {
        event.preventDefault();
        options[next[event.key]]?.focus();
      }
    };
    menu.addEventListener("focusout", event => {
      if (!menu.contains(event.relatedTarget)) menu.hidePopover();
    });
    window.addEventListener("resize", () => menu.hidePopover());
  }
}
