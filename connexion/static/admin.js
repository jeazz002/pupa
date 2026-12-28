(async () => {
  const box = document.querySelector('#summary');
  try {
    const response = await fetch('/api/admin/summary');
    if (!response.ok) throw new Error();
    const {accounts, verified} = await response.json();
    box.textContent = 'Аккаунтов: ' + accounts + '. Подтверждённых: ' + verified + '.';
  } catch { box.textContent = 'Сводка недоступна.'; }
})();
