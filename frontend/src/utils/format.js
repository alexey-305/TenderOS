// Общие форматтеры для денег/дат — раньше formatMoney/formatDate были
// продублированы в AuctionBoard.jsx и WorkboardColumn.jsx; новые компоненты
// рабочего пространства (левая/средняя/правая колонки) используют эти же
// функции, вынесенные сюда, чтобы не плодить третью-четвёртую копию.

export function formatMoney(value, currency = "RUB") {
  if (value === null || value === undefined) return "—";
  return new Intl.NumberFormat("ru-RU", { style: "currency", currency, maximumFractionDigits: 0 }).format(value);
}

const PROCUREMENT_TIME_ZONE = "Europe/Moscow";

function moscowDayNumber(value) {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: PROCUREMENT_TIME_ZONE,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date(value));
  const values = Object.fromEntries(parts.map((part) => [part.type, part.value]));
  return Math.floor(Date.UTC(Number(values.year), Number(values.month) - 1, Number(values.day)) / 86400000);
}

export function formatDate(value) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("ru-RU", {
    dateStyle: "medium",
    timeZone: PROCUREMENT_TIME_ZONE,
  }).format(new Date(value));
}

export function formatDateTime(value) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("ru-RU", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: PROCUREMENT_TIME_ZONE,
  }).format(new Date(value));
}

// Сколько дней осталось до дедлайна — используется и в карточке списка (как
// в Тендерплане), и в детальной панели. Отрицательное значение — срок уже
// прошёл (честно, не маскируется под "0 дней").
export function daysLeft(deadlineIso, hasTime = true) {
  if (!deadlineIso) return null;
  const deadlineMs = new Date(deadlineIso).getTime();
  if (Number.isNaN(deadlineMs)) return null;
  if (hasTime && deadlineMs <= Date.now()) return -1;

  const dayDifference = moscowDayNumber(deadlineIso) - moscowDayNumber(Date.now());
  return dayDifference < 0 ? -1 : dayDifference;
}

export function daysLeftLabel(deadlineIso, hasTime = true) {
  const days = daysLeft(deadlineIso, hasTime);
  if (days === null) return null;
  if (days < 0) return "срок истёк";
  if (days === 0) return "сегодня последний день";
  return `осталось ${days} дн.`;
}
