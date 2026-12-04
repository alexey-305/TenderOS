import { STATUS_LABELS } from "./StatusBadge.jsx";

// Статус процедуры закупки (published/commission_work/...) приходит с площадки/ЕИС —
// это не рабочий пайплайн аккаунта, поэтому вид только для группировки результатов
// поиска, без drag&drop. Для рабочего пайплайна (своя доска) см. WorkboardColumn.jsx.
const COLUMNS = ["published", "commission_work", "completed", "failed", "cancelled"];

function formatMoney(value, currency = "RUB") {
  if (value === null || value === undefined) return "—";
  return new Intl.NumberFormat("ru-RU", {
    style: "currency",
    currency,
    maximumFractionDigits: 0,
  }).format(value);
}

export default function KanbanBoard({ tenders }) {
  const byStatus = Object.fromEntries(COLUMNS.map((c) => [c, []]));
  for (const t of tenders) {
    (byStatus[t.status] || (byStatus[t.status] = [])).push(t);
  }

  return (
    <div className="kanban">
      {COLUMNS.map((status) => (
        <div key={status} className="kanban__column">
          <div className={`kanban__column-header kanban__column-header--${status}`}>
            {STATUS_LABELS[status]}
            <span className="kanban__count">{byStatus[status]?.length || 0}</span>
          </div>

          <div className="kanban__cards">
            {(byStatus[status] || []).map((t) => (
              <div key={t.id} className="kanban__card">
                <div className="kanban__card-law">{t.law}</div>
                <div className="kanban__card-subject">{t.subject}</div>
                <div className="kanban__card-customer">{t.customer?.name || "—"}</div>
                <div className="kanban__card-money">{formatMoney(t.nmck, t.currency)}</div>
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
