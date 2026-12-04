import StatusBadge from "./StatusBadge.jsx";

function formatMoney(value, currency = "RUB") {
  if (value === null || value === undefined) return "—";
  return new Intl.NumberFormat("ru-RU", {
    style: "currency",
    currency,
    maximumFractionDigits: 0,
  }).format(value);
}

// Фрагмент подсветки приходит из OpenSearch как текст вложения с <em>/</em>
// вокруг найденного слова. Текст вложения — произвольный пользовательский
// контент (PDF/docx могут буквально содержать "<script>..."), поэтому
// рендерить его как есть через dangerouslySetInnerHTML нельзя — сначала
// экранируем ВСЁ, потом возвращаем обратно только настоящие <em>/</em>,
// добавленные OpenSearch, а не любые теги, которые были в самом документе.
function escapeDocumentSnippet(raw) {
  const escaped = raw
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
  return escaped.replace(/&lt;em&gt;/g, "<em>").replace(/&lt;\/em&gt;/g, "</em>");
}

function formatDate(value) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("ru-RU", { dateStyle: "short", timeStyle: "short" }).format(
    new Date(value)
  );
}

export default function TenderTable({ tenders, onToggleFavorite, onAddToWorkboard, addedIds, documentSnippets, compareIds = new Set(), onToggleCompare }) {
  if (!tenders.length) {
    return <div className="empty-state">Тендеры не найдены — измените фильтры.</div>;
  }

  return (
    <table className="tender-table">
      <thead>
        <tr>
          <th></th>
          {onToggleCompare && <th>Выбрать</th>}
          <th>Номер / Закон</th>
          <th>Предмет закупки</th>
          <th>Заказчик</th>
          <th>НМЦК</th>
          <th>Регион</th>
          <th>Срок подачи</th>
          <th>Статус</th>
          {onAddToWorkboard && <th></th>}
        </tr>
      </thead>
      <tbody>
        {tenders.map((t) => (
          <tr key={t.id}>
            <td>
              <button
                className={"fav-btn" + (t.is_favorite ? " fav-btn--active" : "")}
                onClick={() => onToggleFavorite(t)}
                title="В избранное"
                type="button"
              >
                {t.is_favorite ? "★" : "☆"}
              </button>
            </td>
            {onToggleCompare && (
              <td>
                <input
                  type="checkbox"
                  aria-label={`Добавить закупку ${t.registry_number} к сравнению`}
                  checked={compareIds.has(t.id)}
                  onChange={() => onToggleCompare(t)}
                />
              </td>
            )}
            <td>
              <div className="tender-table__number">{t.registry_number}</div>
              <div className="tender-table__law">{t.law}</div>
            </td>
            <td className="tender-table__subject">
              {t.subject}
              {documentSnippets?.[t.id] && (
                <div
                  className="tender-table__doc-snippet"
                  title="Совпадение найдено в тексте приложенного документа, не в названии закупки"
                  dangerouslySetInnerHTML={{
                    __html: "📎 …" + escapeDocumentSnippet(documentSnippets[t.id]) + "…",
                  }}
                />
              )}
            </td>
            <td>
              <div>{t.customer?.name || "—"}</div>
              {t.customer?.reliability_rating != null && (
                <div className="tender-table__rating">
                  Рейтинг надёжности: {t.customer.reliability_rating.toFixed(1)}
                </div>
              )}
            </td>
            <td className="tender-table__money">{formatMoney(t.nmck, t.currency)}</td>
            <td>{t.region || "—"}</td>
            <td>{formatDate(t.submission_end_date)}</td>
            <td>
              <StatusBadge status={t.status} />
            </td>
            {onAddToWorkboard && (
              <td>
                <button
                  type="button"
                  className="workboard-btn"
                  disabled={addedIds?.has(t.id)}
                  onClick={() => onAddToWorkboard(t)}
                >
                  {addedIds?.has(t.id) ? "В работе" : "В работу"}
                </button>
              </td>
            )}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
