import { useEffect, useState } from "react";
import { api, ApiError } from "../../api/client.js";
import { formatMoney, formatDate, formatDateTime, daysLeftLabel } from "../../utils/format.js";

// Средняя колонка — список закупок, подходящих под activeKey (встроенный
// "Все тендеры"/"Избранное" или сохранённый шаблон слева). Ширина задаётся
// в CSS (workspace__list) как 1.5x левой колонки, см. styles.css.
export default function TenderListColumn({
  activeKey,
  customerFilter,
  onClearCustomerFilter,
  selectedId,
  onSelectTender,
  refreshToken,
  savedByTenderId,
  statusColors,
  onDocumentMatchesChange,
  onProfileRelevanceChange,
}) {
  const [data, setData] = useState({ items: [], total: 0 });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [q, setQ] = useState("");
  const [activeOnly, setActiveOnly] = useState(false);
  const [selectedIds, setSelectedIds] = useState([]);
  const [showCompare, setShowCompare] = useState(false);
  const [showExport, setShowExport] = useState(false);
  const [exportBusy, setExportBusy] = useState(false);
  const [exportError, setExportError] = useState(null);
  const [exportColumns, setExportColumns] = useState([
    "registry_number", "law", "subject", "customer_name", "customer_inn",
    "nmck", "submission_start_date", "submission_end_date", "procedure_type", "region",
    "experience_required", "license_required", "additional_participant_requirements",
  ]);
  const selectedTenders = data.items.filter((item) => selectedIds.includes(item.id));

  useEffect(() => {
    setSelectedIds([]);
    onDocumentMatchesChange?.({});
    onProfileRelevanceChange?.({});
    setShowCompare(false);
    setShowExport(false);
  }, [activeKey]);

  useEffect(() => {
    if (!activeKey) return;
    let cancelled = false;
    setLoading(true);
    setError(null);

    const request =
      activeKey.type === "template"
        ? api.runSearchTemplate(activeKey.id)
        : api.listTenders({
            page_size: 100,
            is_favorite: activeKey.id === "favorites" ? true : undefined,
            q: q || undefined,
            active_only: activeOnly || undefined,
            customer: customerFilter || undefined,
          });

    request
      .then((res) => {
        if (!cancelled) {
          setData(res);
          onDocumentMatchesChange?.(res.document_matches || {});
          onProfileRelevanceChange?.(res.relevance || {});
        }
      })
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) return;
        if (!cancelled) setError("Не удалось загрузить список — бэкенд недоступен");
      })
      .finally(() => !cancelled && setLoading(false));

    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeKey, q, activeOnly, customerFilter, refreshToken]);

  return (
    <div className="workspace-list">
      <div className="workspace-list__header">
        <h2>{activeKey?.label || "Тендеры"}</h2>
        <span className="workspace-list__total">{data.total} найдено</span>
        {customerFilter && (
          <button type="button" className="workspace-list__clear-filter" onClick={onClearCustomerFilter}>
            Сбросить заказчика
          </button>
        )}
      </div>
      <div className="workspace-list__tools">
        <span>{selectedIds.length ? `Выбрано: ${selectedIds.length}` : "Выберите закупки для действий"}</span>
        <button type="button" disabled={selectedTenders.length < 2 || selectedTenders.length > 5} onClick={() => setShowCompare(true)}>
          Сравнить
        </button>
        <button type="button" disabled={!data.items.length} onClick={() => { setExportError(null); setShowExport(true); }}>
          Экспорт Excel
        </button>
      </div>

      {activeKey?.type === "builtin" && (
        <>
          <input
            className="workspace-list__search"
            type="text"
            placeholder="Поиск по закупке и тексту документов…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          <label className="workspace-list__active-only">
            <input
              type="checkbox"
              checked={activeOnly}
              onChange={(e) => setActiveOnly(e.target.checked)}
            />
            Только активные
          </label>
        </>
      )}

      {q && data.search_engine === "postgres" && (
        <div className="page__hint">
          Используется резервный поиск PostgreSQL: он ищет по текстовым полям и обработанным документам,
          но не выполняет морфологическое ранжирование OpenSearch.
        </div>
      )}
      {data.search_limit_reached && (
        <div className="page__hint">
          Найдено более 10 000 совпадений. Уточните запрос или фильтры: поиск ограничен первыми 10 000 результатами.
        </div>
      )}
      {error && <div className="page__hint">{error}</div>}

      {loading ? (
        <div className="empty-state">Загрузка…</div>
      ) : data.items.length === 0 ? (
        <div className="empty-state">Ничего не найдено по этому ключу.</div>
      ) : (
        <div className="workspace-list__items">
          {data.items.map((tender) => {
            // Цвет статуса (настраивается на странице "Настройки") подсвечивает
            // строку тендера слева — виден прямо в списке, без открытия карточки.
            const saved = savedByTenderId?.get(tender.id);
            const color = saved ? statusColors?.[saved.status] : null;
            return (
              <div className="workspace-list__card-wrap" key={tender.id}>
                <label className="workspace-list__select" title="Выбрать закупку">
                  <input
                    type="checkbox"
                    checked={selectedIds.includes(tender.id)}
                    onChange={(event) => setSelectedIds((prev) =>
                      event.target.checked
                        ? [...prev, tender.id]
                        : prev.filter((id) => id !== tender.id)
                    )}
                  />
                </label>
                <button
                  type="button"
                  className={
                    "workspace-list__card" + (selectedId === tender.id ? " workspace-list__card--active" : "")
                  }
                  style={color ? { borderLeft: `4px solid ${color}` } : undefined}
                  onClick={() => onSelectTender(tender.id)}
                >
                <div className="workspace-list__card-top">
                  <span className="workspace-list__card-law">{tender.law}</span>
                  <span className="workspace-list__card-registry">№ {tender.registry_number}</span>
                  {tender.procedure_type && <span className="workspace-list__card-method">{tender.procedure_type}</span>}
                  {tender.is_favorite && <span title="Избранное">⭐</span>}
                </div>
                <div className="workspace-list__card-subject">{tender.subject}</div>
                {data.relevance?.[tender.id] && (
                  <div className="workspace-list__relevance" title={(data.relevance[tender.id].reasons || []).join(" · ")}>
                    Соответствие профилю: <strong>{data.relevance[tender.id].score}%</strong>
                  </div>
                )}
                {(data.document_matches?.[tender.id] || []).slice(0, 2).map((match) => (
                  <div className="workspace-list__document-match" key={match.document_id}>
                    <span className="workspace-list__document-match-title">
                      Совпадение: {match.file_name}{match.page_number ? ` · стр. ${match.page_number}` : ""}
                    </span>
                    <span className="workspace-list__document-match-snippet">{highlightSnippet(match.snippet, match.matched_term)}</span>
                  </div>
                ))}
                <div className="workspace-list__card-customer">{tender.customer?.name || "—"}</div>
                <div className="workspace-list__card-meta">
                  <span>{tender.region || "Регион не указан"}</span>
                  <span>
                    Заявка: {tender.bid_security_required === false
                      ? "не требуется"
                      : tender.bid_security_amount != null
                        ? formatMoney(tender.bid_security_amount, tender.currency)
                        : tender.bid_security_percent != null
                          ? `${tender.bid_security_percent}%`
                          : tender.bid_security_required === true ? "требуется" : "не указано"}
                  </span>
                  <span>
                    Контракт: {tender.contract_security_required === false
                      ? "не требуется"
                      : tender.contract_security_amount != null
                        ? formatMoney(tender.contract_security_amount, tender.currency)
                        : tender.contract_security_percent != null
                          ? `${tender.contract_security_percent}%`
                          : tender.contract_security_required === true ? "требуется" : "не указано"}
                  </span>
                  {tender.sme_only === true && <span>Только СМП</span>}
                  {tender.advance_percent != null && <span>Аванс: {tender.advance_percent}%</span>}
                  {tender.national_regime?.length > 0 && <span>Нац. режим: {tender.national_regime.join(", ")}</span>}
                  {tender.independent_guarantee_required === true && <span>Независимая гарантия</span>}
                </div>
                <div className="workspace-list__card-bottom">
                  <span className="workspace-list__card-money">
                    {formatMoney(tender.nmck, tender.currency)}
                  </span>
                  {daysLeftLabel(tender.submission_end_date, tender.submission_end_date_has_time) && (
                    <span className="workspace-list__card-deadline">
                      {daysLeftLabel(tender.submission_end_date, tender.submission_end_date_has_time)}
                    </span>
                  )}
                </div>
                </button>
              </div>
            );
          })}
        </div>
      )}
      {showCompare && selectedTenders.length >= 2 && selectedTenders.length <= 5 && (
        <TenderCompareModal tenders={selectedTenders} onClose={() => setShowCompare(false)} />
      )}
      {showExport && (
        <TenderExportModal
          count={selectedTenders.length || data.items.length}
          columns={exportColumns}
          setColumns={setExportColumns}
          busy={exportBusy}
          error={exportError}
          onClose={() => setShowExport(false)}
          onExport={async () => {
            const rows = selectedTenders.length ? selectedTenders : data.items;
            setExportBusy(true);
            setExportError(null);
            try {
              await api.downloadTenders(rows.map((item) => item.id), exportColumns);
              setShowExport(false);
            } catch (err) {
              setExportError(err instanceof ApiError ? err.message : "Не удалось сформировать Excel");
            } finally {
              setExportBusy(false);
            }
          }}
        />
      )}
    </div>
  );
}



function highlightSnippet(snippet, matchedTerm) {
  if (!snippet || !matchedTerm) return snippet;
  const index = snippet.toLocaleLowerCase("ru-RU").indexOf(matchedTerm.toLocaleLowerCase("ru-RU"));
  if (index < 0) return snippet;
  return (
    <>
      {snippet.slice(0, index)}
      <mark>{snippet.slice(index, index + matchedTerm.length)}</mark>
      {snippet.slice(index + matchedTerm.length)}
    </>
  );
}

const COMPARE_FIELDS = [
  ["Предмет закупки", (t) => t.subject || t.title],
  ["Закон", (t) => t.law],
  ["Номер извещения", (t) => t.registry_number],
  ["Заказчик", (t) => t.customer?.name],
  ["ИНН заказчика", (t) => t.customer?.inn],
  ["Регион заказчика", (t) => t.region],
  ["Регион поставки", (t) => t.delivery_region],
  ["НМЦК", (t) => t.nmck == null ? null : formatMoney(t.nmck, t.currency)],
  ["Способ закупки", (t) => t.procedure_type],
  ["Окончание подачи заявок", (t) => t.submission_end_date ? (t.submission_end_date_has_time ? formatDateTime(t.submission_end_date) : formatDate(t.submission_end_date)) : null],
  ["Обеспечение заявки", (t) => t.bid_security_required == null ? "Неизвестно" : t.bid_security_required ? "Есть" : "Нет"],
  ["Сумма обеспечения заявки", (t) => t.bid_security_amount == null ? null : formatMoney(t.bid_security_amount, t.currency)],
  ["Обеспечение заявки, %", (t) => t.bid_security_percent == null ? null : `${t.bid_security_percent}%`],
  ["Обеспечение контракта", (t) => t.contract_security_required == null ? "Неизвестно" : t.contract_security_required ? "Есть" : "Нет"],
  ["Независимая гарантия", (t) => t.independent_guarantee_required == null ? "Неизвестно" : t.independent_guarantee_required ? "Требуется" : "Не требуется"],
  ["Форма обеспечения заявки", (t) => t.bid_security_form],
  ["Форма обеспечения контракта", (t) => t.contract_security_form],
  ["Сумма обеспечения контракта", (t) => t.contract_security_amount == null ? null : formatMoney(t.contract_security_amount, t.currency)],
  ["Обеспечение контракта, %", (t) => t.contract_security_percent == null ? null : `${t.contract_security_percent}%`],
  ["Аванс, %", (t) => t.advance_percent == null ? null : `${t.advance_percent}%`],
  ["Только для СМП", (t) => t.sme_only == null ? "Неизвестно" : t.sme_only ? "Да" : "Нет"],
  ["Национальный режим", (t) => (t.national_regime || []).join(", ")],
  ["ОКПД2", (t) => t.okpd2],
  ["Место поставки", (t) => t.delivery_address],
  ["Требования к участникам", (t) => t.participant_requirements],
  ["Условия оплаты", (t) => t.payment_terms],
  ["Площадка", (t) => t.platform?.name],
  ["Количество лотов", (t) => t.lots?.length ?? 0],
];

function TenderCompareModal({ tenders, onClose }) {
  const values = COMPARE_FIELDS.map(([label, getter]) => ({
    label,
    values: tenders.map((tender) => getter(tender)),
  }));
  return (
    <div className="workspace-modal__backdrop" role="presentation" onClick={onClose}>
      <section className="workspace-modal workspace-compare" role="dialog" aria-modal="true" aria-label="Сравнение закупок" onClick={(event) => event.stopPropagation()}>
        <div className="workspace-modal__header">
          <h3>Сравнение закупок</h3>
          <button type="button" onClick={onClose}>Закрыть</button>
        </div>
        <p className="workspace-modal__hint">Различающиеся значения выделены. «Неизвестно» означает, что источник не предоставил сведения.</p>
        <div className="workspace-compare__scroll">
          <table className="workspace-compare__table">
            <thead>
              <tr>
                <th>Параметр</th>
                {tenders.map((tender) => <th key={tender.id}>{tender.registry_number}</th>)}
              </tr>
            </thead>
            <tbody>
              {values.map((row) => {
                const normalized = row.values.map((value) => value == null || value === "" ? "—" : String(value).trim().toLowerCase());
                const different = new Set(normalized).size > 1;
                return (
                  <tr key={row.label}>
                    <th>{row.label}</th>
                    {row.values.map((value, index) => (
                      <td className={different ? "workspace-compare__different" : ""} key={tenders[index].id}>
                        {value == null || value === "" ? "—" : value}
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

const EXPORT_FIELDS = [
  ["registry_number", "Номер закупки"],
  ["law", "Закон"],
  ["subject", "Предмет закупки"],
  ["customer_name", "Заказчик"],
  ["customer_inn", "ИНН заказчика"],
  ["region", "Регион заказчика"],
  ["delivery_region", "Регион поставки"],
  ["delivery_address", "Место поставки"],
  ["nmck", "НМЦК"],
  ["currency", "Валюта"],
  ["procedure_type", "Способ закупки"],
  ["status", "Статус закупки"],
  ["submission_end_date", "Окончание подачи заявок"],
  ["procedure_date", "Дата процедуры"],
  ["results_date", "Дата подведения итогов"],
  ["platform", "Электронная площадка"],
  ["source_url", "Ссылка на закупку"],
  ["bid_security_amount", "Обеспечение заявки"],
  ["bid_security_percent", "Обеспечение заявки, %"],
  ["contract_security_amount", "Обеспечение контракта"],
  ["contract_security_percent", "Обеспечение контракта, %"],
  ["independent_guarantee_required", "Независимая гарантия"],
  ["bid_security_form", "Форма обеспечения заявки"],
  ["contract_security_form", "Форма обеспечения контракта"],
  ["advance_percent", "Аванс, %"],
  ["sme_only", "Только для СМП"],
  ["national_regime", "Национальный режим"],
  ["okpd2", "ОКПД2"],
  ["participant_requirements", "Требования к участникам"],
  ["advantages", "Преимущества"],
  ["payment_terms", "Условия оплаты"],
  ["winner", "Победитель"],
  ["final_price", "Цена контракта"],
  ["participants_count", "Количество участников"],
  ["lots_count", "Количество лотов"],
];

function TenderExportModal({ count, columns, setColumns, busy, error, onClose, onExport }) {
  return (
    <div className="workspace-modal__backdrop" role="presentation" onClick={onClose}>
      <section className="workspace-modal workspace-export" role="dialog" aria-modal="true" aria-label="Экспорт Excel" onClick={(event) => event.stopPropagation()}>
        <div className="workspace-modal__header">
          <h3>Экспорт в Excel</h3>
          <button type="button" onClick={onClose}>Закрыть</button>
        </div>
        <p className="workspace-modal__hint">
          Будет экспортировано закупок: {count}. Если ничего не выбрано, экспортируется текущий список на экране.
        </p>
        <div className="workspace-export__actions">
          <button type="button" onClick={() => setColumns(EXPORT_FIELDS.map(([key]) => key))}>Выбрать все столбцы</button>
          <button type="button" onClick={() => setColumns(["registry_number", "subject", "customer_name", "nmck"])}>Основные столбцы</button>
        </div>
        <div className="workspace-export__fields">
          {EXPORT_FIELDS.map(([key, label]) => (
            <label key={key}>
              <input
                type="checkbox"
                checked={columns.includes(key)}
                onChange={(event) => setColumns((prev) => event.target.checked ? [...prev, key] : prev.filter((value) => value !== key))}
              />
              {label}
            </label>
          ))}
        </div>
        {error && <div className="ai-analysis__error">{error}</div>}
        <div className="workspace-modal__footer">
          <button type="button" onClick={onExport} disabled={busy || !columns.length}>{busy ? "Формирование…" : "Скачать Excel"}</button>
        </div>
      </section>
    </div>
  );
}
