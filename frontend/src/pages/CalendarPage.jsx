import { useEffect, useMemo, useState } from "react";
import { api, ApiError } from "../api/client.js";
import { formatDateTime } from "../utils/format.js";

// Календарь — отдельная страница верхним пунктом сайдбара (по просьбе
// пользователя). Ничего нового не считает и не хранит: даты — это дубликат
// уже существующих полей тендера (submission_end_date — подача заявок,
// procedure_date — дата проведения процедуры/аукциона), просто разложенных
// по дням месяца вместо списка. Источник правды — "Мои тендеры"
// (/saved-tenders), а не весь реестр: календарь нужен для тех закупок,
// которые пользователь уже ведёт, а не для всех тендеров в системе.

const WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];
const MONTH_NAMES = [
  "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
  "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
];

function dateKey(d) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function buildMonthGrid(year, month) {
  const first = new Date(year, month, 1);
  // Понедельник = начало недели: JS getDay() даёт 0=вс..6=сб, переводим в 0=пн..6=вс
  const firstWeekday = (first.getDay() + 6) % 7;
  const daysInMonth = new Date(year, month + 1, 0).getDate();

  const cells = [];
  for (let i = 0; i < firstWeekday; i++) cells.push(null);
  for (let day = 1; day <= daysInMonth; day++) cells.push(new Date(year, month, day));
  while (cells.length % 7 !== 0) cells.push(null);
  return cells;
}

export default function CalendarPage() {
  const today = new Date();
  const [cursor, setCursor] = useState({ year: today.getFullYear(), month: today.getMonth() });
  const [savedTenders, setSavedTenders] = useState([]);
  const [error, setError] = useState(null);
  const [selectedKey, setSelectedKey] = useState(dateKey(today));

  useEffect(() => {
    api
      .listSavedTenders()
      .then(setSavedTenders)
      .catch((err) => setError(err instanceof ApiError ? err.message : "Не удалось загрузить тендеры"));
  }, []);

  // Для каждой сохранённой закупки — все даты, которые хотим видеть в
  // календаре, с подписью, что это за дата (подача, аукцион/рассмотрение).
  const eventsByDay = useMemo(() => {
    const map = new Map();
    const add = (iso, label, item) => {
      if (!iso) return;
      const d = new Date(iso);
      if (Number.isNaN(d.getTime())) return;
      const key = dateKey(d);
      if (!map.has(key)) map.set(key, []);
      map.get(key).push({ label, item, iso });
    };
    for (const saved of savedTenders) {
      const t = saved.tender;
      if (!t) continue;
      add(t.submission_end_date, "Подача заявок", saved);
      add(t.procedure_date, "Аукцион / рассмотрение", saved);
    }
    return map;
  }, [savedTenders]);

  const cells = useMemo(() => buildMonthGrid(cursor.year, cursor.month), [cursor]);
  const todayKey = dateKey(today);
  const selectedEvents = eventsByDay.get(selectedKey) || [];

  const goMonth = (delta) => {
    setCursor((prev) => {
      const m = prev.month + delta;
      const year = prev.year + Math.floor(m / 12);
      const month = ((m % 12) + 12) % 12;
      return { year, month };
    });
  };

  return (
    <div className="page">
      <div className="page__header">
        <h1>Календарь</h1>
      </div>
      <p className="page__description">
        Даты из закупок на рабочей доске: подача заявок, аукцион/рассмотрение. Ничего отдельно не
        заводится — это те же даты, что и в карточке закупки.
      </p>
      {error && <div className="page__hint">{error}</div>}

      <div className="calendar">
        <div className="calendar__nav">
          <button type="button" className="btn-secondary" onClick={() => goMonth(-1)}>
            ← Пред.
          </button>
          <div className="calendar__title">
            {MONTH_NAMES[cursor.month]} {cursor.year}
          </div>
          <button type="button" className="btn-secondary" onClick={() => goMonth(1)}>
            След. →
          </button>
        </div>

        <div className="calendar__grid">
          {WEEKDAYS.map((w) => (
            <div key={w} className="calendar__weekday">
              {w}
            </div>
          ))}
          {cells.map((d, idx) => {
            if (!d) return <div key={idx} className="calendar__cell calendar__cell--empty" />;
            const key = dateKey(d);
            const dayEvents = eventsByDay.get(key) || [];
            return (
              <button
                type="button"
                key={idx}
                className={
                  "calendar__cell" +
                  (key === todayKey ? " calendar__cell--today" : "") +
                  (key === selectedKey ? " calendar__cell--selected" : "")
                }
                onClick={() => setSelectedKey(key)}
              >
                <span className="calendar__cell-day">{d.getDate()}</span>
                {dayEvents.length > 0 && <span className="calendar__cell-dot">{dayEvents.length}</span>}
              </button>
            );
          })}
        </div>
      </div>

      <div className="settings-card">
        <h2 className="settings-card__title">
          События: {new Intl.DateTimeFormat("ru-RU", { dateStyle: "long" }).format(new Date(selectedKey))}
        </h2>
        {selectedEvents.length === 0 ? (
          <p className="settings-card__hint">На эту дату событий нет.</p>
        ) : (
          <ul className="calendar__events">
            {selectedEvents.map((ev, i) => (
              <li key={i} className="calendar__event">
                <span className="calendar__event-label">{ev.label}</span>
                <span className="calendar__event-title">{ev.item.tender.title}</span>
                <span className="calendar__event-time">{formatDateTime(ev.iso)}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
