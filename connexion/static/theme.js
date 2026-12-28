(() => {
  const key = "connexion.theme";
  const root = document.documentElement;
  const buttons = [];
  function apply(light) {
    root.classList.toggle("light", light);
    const meta = document.querySelector("meta[name=theme-color]");
    if (meta) meta.content = light ? "#f5f6f9" : "#000000";
    const label = light ? "Включить тёмную тему" : "Включить светлую тему";
    for (const button of buttons) {
      button.title = label;
      button.setAttribute("aria-label", label);
    }
  }

  // Read before the first paint, including on the sign-in screen.
  try { apply(localStorage.getItem(key) === "light"); } catch {}
  window.addEventListener("storage", event => {
    if (event.key === key || event.key === null) apply(event.newValue === "light");
  });
  document.addEventListener("DOMContentLoaded", () => {
    for (const header of document.querySelectorAll(".topbar, .site-header nav")) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "theme-toggle";
      button.innerHTML = `<svg width="20" height="20" viewBox="0 0 24 24" fill="none"
        stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true">
        <g class="sun"><circle cx="12" cy="12" r="4"/>
          <path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/></g>
        <path class="moon" d="M20.5 14A9 9 0 0 1 10 3.5 9 9 0 1 0 20.5 14Z"/>
      </svg>`;
      button.onclick = () => {
        apply(!root.classList.contains("light"));
        try { localStorage.setItem(key, root.classList.contains("light") ? "light" : "dark"); } catch {}
      };
      buttons.push(button);
      header.append(button);
    }
    apply(root.classList.contains("light"));
  });
})();
