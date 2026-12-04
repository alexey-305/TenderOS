import LabelChips from "./LabelChips.jsx";

export const STATUS_LABELS = {
  new: "Новая",
  review: "Рассматривается",
  analysis: "Анализ",
  approval: "Согласование",
  preparing_bid: "Подготовка заявки",
  submitted: "Подана",
  won: "Победа",
  lost: "Проигрыш",
  declined: "Отказ",
};

const HEADER_CLASS = {
  new: "new",
  submitted: "submitted",
  won: "won",
};

function headerClassFor(status) {
  if (HEADER_CLASS[status]) return HEADER_CLASS[status];
  if (status === "lost" || status === "declined") return "lost";
  return "in_progress";
}

function formatMoney(value, currency = "RUB") {
  if (value === null || value === undefined) return "—";
  return new Intl.NumberFormat("ru-RU", { style: "currency", currency, maximumFractionDigits: 0 }).format(value);
}

// statuses — какие колонки (подмножество WorkboardStatus) рисовать в этом
// канбане; разные вкладки верхнего уровня (Подача заявок / Подписание
// контракта) показывают разные подмножества статусов на одном и том же
// компоненте, см. WorkboardPage.jsx.
export default function WorkboardColumn({ items, statuses, onStatusChange, onHide, onLabelsChange }) {
  const byStatus = Object.fromEntries(statuses.map((c) => [c, []]));
  for (const item of items) {
    if (byStatus[item.status]) byStatus[item.status].push(item);
  }

  const handleDrop = (e, status) => {
    e.preventDefault();
    const id = e.dataTransfer.getData("text/saved-tender-id");
    if (id) onStatusChange(id, status);
  };

  return (
    <div className="kanban">
      {statuses.map((status) => (
        <div
          key={status}
          className="kanban__column"
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => handleDrop(e, status)}
        >
          <div className={`kanban__column-header kanban__column-header--${headerClassFor(status)}`}>
            {STATUS_LABELS[status]}
            <span className="kanban__count">{byStatus[status]?.length || 0}</span>
          </div>

          <div className="kanban__cards">
            {(byStatus[status] || []).map((item) => (
              <div
                key={item.id}
                className="kanban__card"
                draggable
                onDragStart={(e) => e.dataTransfer.setData("text/saved-tender-id", item.id)}
              >
                <div className="kanban__card-law">{item.tender.law}</div>
                <div className="kanban__card-subject">{item.tender.subject}</div>
                <div className="kanban__card-customer">{item.tender.customer?.name || "—"}</div>
                <div className="kanban__card-money">{formatMoney(item.tender.nmck, item.tender.currency)}</div>
                <LabelChips labels={item.labels} onChange={(labels) => onLabelsChange(item.id, labels)} />
                <button type="button" className="kanban__card-hide" onClick={() => onHide(item.id)}>
                  Убрать с доски
                </button>
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
