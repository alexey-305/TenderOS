// Статус самой процедуры закупки (Tender.status на бэкенде, enum TenderStatus) —
// не путать с рабочим статусом аккаунта на доске (SavedTender.status, WorkboardStatus,
// см. components/WorkboardColumn.jsx).
const STATUS_LABELS = {
  published: "Подача заявок",
  commission_work: "Работа комиссии",
  completed: "Завершена",
  cancelled: "Отменена",
  failed: "Несостоявшаяся",
  unknown: "Статус не определён",
};

const STATUS_CLASSES = {
  published: "badge badge--blue",
  commission_work: "badge badge--amber",
  completed: "badge badge--green",
  cancelled: "badge badge--gray",
  failed: "badge badge--red",
  unknown: "badge badge--gray",
};

export default function StatusBadge({ status }) {
  return (
    <span className={STATUS_CLASSES[status] || "badge badge--gray"}>
      {STATUS_LABELS[status] || status}
    </span>
  );
}

export { STATUS_LABELS };
