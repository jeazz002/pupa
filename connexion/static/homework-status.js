export const statusLabels = {
  pending: "К выполнению",
  submitted: "На проверке",
  reviewed: "Проверено",
  overdue: "Просрочено",
  returned: "На доработке",
};

export const deadlineFormat = new Intl.DateTimeFormat("ru-RU", {
  dateStyle: "short", timeStyle: "short",
});
