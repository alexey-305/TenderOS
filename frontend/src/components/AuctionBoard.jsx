/**
 * Вкладка «Аукцион» — не статус, который выставляет пользователь, а честно
 * вычисленный на бэкенде этап (см. app/services/workboard.py:compute_stage):
 * карточка попадает сюда сама, когда реальный срок подачи заявок
 * (Tender.submission_end_date) уже прошёл, а пользователь ещё не отметил
 * исход (победа/проигрыш/отказ). Поэтому здесь нет колонок и drag&drop —
 * только список и явные кнопки перехода в следующий этап.
 */
import LabelChips from "./LabelChips.jsx";

function formatMoney(value, currency = "RUB") {
  if (value === null || value === undefined) return "—";
  return new Intl.NumberFormat("ru-RU", { style: "currency", currency, maximumFractionDigits: 0 }).format(value);
}

function formatDate(value) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("ru-RU", { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
}

export default function AuctionBoard({ items, onStatusChange, onHide, onLabelsChange }) {
  if (items.length === 0) {
    return (
      <div className="empty-state">
        Здесь появятся закупки, у которых прошёл срок подачи заявок, но вы ещё не отметили итог.
      </div>
    );
  }

  return (
    <div className="auction-board">
      {items.map((item) => (
        <div key={item.id} className="auction-board__card">
          <div className="auction-board__main">
            <div className="kanban__card-law">{item.tender.law}</div>
            <div className="kanban__card-subject">{item.tender.subject}</div>
            <div className="kanban__card-customer">{item.tender.customer?.name || "—"}</div>
            <div className="auction-board__meta">
              <span className="kanban__card-money">{formatMoney(item.tender.nmck, item.tender.currency)}</span>
              <span className="auction-board__deadline">
                Подача заявок закончилась: {formatDate(item.tender.submission_end_date)}
              </span>
            </div>
            <LabelChips labels={item.labels} onChange={(labels) => onLabelsChange(item.id, labels)} />
          </div>
          <div className="auction-board__actions">
            <button type="button" className="btn-outcome btn-outcome--won" onClick={() => onStatusChange(item.id, "won")}>
              Победа
            </button>
            <button type="button" className="btn-outcome btn-outcome--lost" onClick={() => onStatusChange(item.id, "lost")}>
              Проигрыш
            </button>
            <button
              type="button"
              className="btn-outcome btn-outcome--declined"
              onClick={() => onStatusChange(item.id, "declined")}
            >
              Отказ
            </button>
            <button type="button" className="kanban__card-hide" onClick={() => onHide(item.id)}>
              Убрать с доски
            </button>
          </div>
        </div>
      ))}
    </div>
  );
}
