import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client.js";
import { MOCK_TENDERS } from "../api/mockData.js";
import FilterBar from "../components/FilterBar.jsx";
import TenderTable from "../components/TenderTable.jsx";
import KanbanBoard from "../components/KanbanBoard.jsx";

const EXPORT_OPTIONS = [
  ["registry_number", "Номер закупки"],
  ["law", "Закон"],
  ["subject", "Предмет закупки"],
  ["description", "Описание закупки"],
  ["procurement_category", "Категория предмета"],
  ["customer_name", "Заказчик"],
  ["customer_inn", "ИНН заказчика"],
  ["region", "Регион заказчика"],
  ["delivery_region", "Регион поставки"],
  ["delivery_address", "Место поставки"],
  ["nmck", "НМЦК"],
  ["currency", "Валюта"],
  ["procedure_type", "Способ закупки"],
  ["status", "Статус"],
  ["submission_start_date", "Начало подачи"],
  ["submission_end_date", "Срок подачи"],
  ["procedure_date", "Дата процедуры"],
  ["results_date", "Дата итогов"],
  ["platform", "Электронная площадка"],
  ["platform_url", "Сайт электронной площадки"],
  ["source_url", "Ссылка на закупку"],
  ["documents", "Ссылки на документы"],
  ["bid_security_amount", "Обеспечение заявки"],
  ["contract_security_amount", "Обеспечение контракта"],
  ["bid_security_percent", "Обеспечение заявки, %"],
  ["contract_security_percent", "Обеспечение контракта, %"],
  ["independent_guarantee_required", "Независимая гарантия"],
  ["bid_security_form", "Форма обеспечения заявки"],
  ["contract_security_form", "Форма обеспечения контракта"],
  ["advance_percent", "Аванс, %"],
  ["sme_only", "Только для СМП"],
  ["national_regime", "Национальный режим"],
  ["national_regime_basis", "Основание национального режима"],
  ["okpd2", "ОКПД2"],
  ["participant_requirements", "Требования к участникам"],
  ["experience_required", "Требуется опыт"],
  ["license_required", "Требуется лицензия / допуск"],
  ["additional_participant_requirements", "Дополнительные требования к участнику"],
  ["advantages", "Преимущества"],
  ["payment_terms", "Условия оплаты"],
  ["payment_after_delivery_days", "Срок оплаты после поставки, дней"],
  ["sme_participation_mode", "Условия участия СМП"],
  ["procurement_direction", "Направление закупки"],
  ["winner", "Победитель"],
  ["final_price", "Цена контракта"],
  ["participants_count", "Количество участников"],
  ["lots_count", "Количество лотов"],
];

export default function TendersPage({ forceView, favoritesOnly = false }) {
  const [filters, setFilters] = useState({});
  const [view, setView] = useState(forceView || "table");
  const [data, setData] = useState({ items: [], total: 0 });
  const [loading, setLoading] = useState(true);
  const [usingMock, setUsingMock] = useState(false);
  const [addedIds, setAddedIds] = useState(new Set());
  const [workboardError, setWorkboardError] = useState(null);
  const [compareIds, setCompareIds] = useState(new Set());
  const [showCompare, setShowCompare] = useState(false);
  const [exportColumns, setExportColumns] = useState(EXPORT_OPTIONS.map(([key]) => key));
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState(null);

  useEffect(() => {
    setCompareIds(new Set());
    setShowCompare(false);
  }, [filters]);

  // TendersPage используется на нескольких маршрутах (/, /kanban, /favorites) —
  // React переиспользует один и тот же инстанс компонента, поэтому вид
  // нужно синхронизировать с пропом при каждой смене маршрута.
  useEffect(() => {
    if (forceView) setView(forceView);
  }, [forceView]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    api
      .listTenders(filters)
      .then((res) => {
        if (!cancelled) {
          setData(res);
          setUsingMock(false);
        }
      })
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) {
          // Токен истёк/недействителен — AuthContext уже получил событие
          // auth:unauthorized и уведёт на /login, здесь просто не мешаем этому мок-данными.
          if (!cancelled) setLoading(false);
          return;
        }
        // backend недоступен (сеть/500) — показываем тестовые данные, чтобы видеть интерфейс
        if (!cancelled) {
          setData(MOCK_TENDERS);
          setUsingMock(true);
        }
      })
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [filters]);

  const toggleFavorite = async (tender) => {
    const next = { ...tender, is_favorite: !tender.is_favorite };
    setData((d) => ({ ...d, items: d.items.map((t) => (t.id === tender.id ? next : t)) }));
    if (!usingMock) {
      try {
        await api.updateTender(tender.id, { is_favorite: next.is_favorite });
      } catch {
        // откат при ошибке API
        setData((d) => ({ ...d, items: d.items.map((t) => (t.id === tender.id ? tender : t)) }));
      }
    }
  };

  const changeStatus = async (tenderId, status) => {
    setData((d) => ({
      ...d,
      items: d.items.map((t) => (t.id === tenderId ? { ...t, status } : t)),
    }));
    if (!usingMock) {
      try {
        await api.updateTender(tenderId, { status });
      } catch {
        // игнорируем — пользователь может повторить действие
      }
    }
  };

  const addToWorkboard = async (tender) => {
    if (usingMock) {
      setWorkboardError("Бэкенд недоступен — показаны тестовые данные, добавление в работу недоступно");
      return;
    }
    try {
      await api.addSavedTender(tender.id);
      setAddedIds((prev) => new Set(prev).add(tender.id));
      setWorkboardError(null);
    } catch (err) {
      setWorkboardError(err instanceof ApiError ? err.message : "Не удалось добавить тендер в работу");
    }
  };

  const items = favoritesOnly ? data.items.filter((t) => t.is_favorite) : data.items;
  const compareItems = items.filter((t) => compareIds.has(t.id));

  const toggleExportColumn = (key) => {
    setExportColumns((previous) => previous.includes(key)
      ? previous.filter((item) => item !== key)
      : [...previous, key]);
  };

  const exportIds = async (ids) => {
    if (usingMock) {
      setExportError("Экспорт недоступен в режиме тестовых данных");
      return;
    }
    if (!ids.length) {
      setExportError("Нет закупок для экспорта");
      return;
    }
    if (ids.length > 10000) {
      setExportError("За один экспорт можно выгрузить не более 10 000 закупок. Уточните фильтры поиска.");
      return;
    }
    if (!exportColumns.length) {
      setExportError("Выберите хотя бы один столбец для экспорта");
      return;
    }
    setExporting(true);
    setExportError(null);
    try {
      await api.downloadTenders(ids, exportColumns);
    } catch (err) {
      setExportError(err instanceof ApiError ? err.message : "Не удалось сформировать Excel-файл");
    } finally {
      setExporting(false);
    }
  };

  const exportAllResults = async () => {
    if (usingMock) {
      setExportError("Экспорт недоступен в режиме тестовых данных");
      return;
    }
    if (!exportColumns.length) {
      setExportError("Выберите хотя бы один столбец для экспорта");
      return;
    }
    setExporting(true);
    setExportError(null);
    try {
      const exportFilters = favoritesOnly ? { ...filters, is_favorite: true } : filters;
      await api.downloadTendersBySearch(exportFilters, exportColumns);
    } catch (err) {
      setExportError(err instanceof ApiError ? err.message : "Не удалось выгрузить полную поисковую выборку");
    } finally {
      setExporting(false);
    }
  };

  const toggleCompare = (tender) => {
    setCompareIds((previous) => {
      const next = new Set(previous);
      if (next.has(tender.id)) {
        next.delete(tender.id);
      } else if (next.size < 4) {
        next.add(tender.id);
      }
      return next;
    });
  };

  return (
    <div className="page">
      <div className="page__header">
        <h1>{favoritesOnly ? "Избранное" : "Поиск тендеров"}</h1>
        {usingMock && (
          <span className="page__hint">Бэкенд недоступен — показаны тестовые данные</span>
        )}
      </div>

      {!favoritesOnly && (
        <FilterBar filters={filters} onChange={setFilters} view={view} onViewChange={setView} />
      )}

      {filters.q && !usingMock && data.search_engine === "postgres" && (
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

      {workboardError && <div className="page__hint">{workboardError}</div>}

      {compareIds.size > 0 && (
        <div className="compare-toolbar">
          <span>Выбрано для сравнения: {compareIds.size} из 4</span>
          <button type="button" className="btn-primary" onClick={() => setShowCompare(true)} disabled={compareItems.length < 2}>
            Сравнить закупки
          </button>
          <button type="button" className="btn-secondary" onClick={() => { setCompareIds(new Set()); setShowCompare(false); }}>
            Очистить выбор
          </button>
          <button type="button" className="btn-secondary" onClick={() => exportIds(compareItems.map((t) => t.id))} disabled={exporting || !compareItems.length}>
            {exporting ? "Формируем…" : "Экспорт выбранных"}
          </button>
          {compareItems.length < compareIds.size && <span className="page__hint">Часть выбранных закупок больше не отображается в текущей выборке.</span>}
        </div>
      )}

      <div className="export-toolbar">
        <button type="button" className="btn-secondary" onClick={exportAllResults} disabled={exporting}>
          {exporting ? "Формируем Excel…" : "Экспорт всех результатов"}
        </button>
        <details className="export-columns">
          <summary>Столбцы Excel ({exportColumns.length})</summary>
          <div className="export-columns__list">
            {EXPORT_OPTIONS.map(([key, label]) => (
              <label key={key}>
                <input type="checkbox" checked={exportColumns.includes(key)} onChange={() => toggleExportColumn(key)} />
                {label}
              </label>
            ))}
          </div>
        </details>
        {exportError && <span className="page__hint">{exportError}</span>}
      </div>

      {showCompare && compareItems.length >= 2 && (
        <TenderCompareTable tenders={compareItems} onClose={() => setShowCompare(false)} />
      )}

      {loading ? (
        <div className="empty-state">Загрузка…</div>
      ) : view === "table" || favoritesOnly ? (
        <TenderTable
          tenders={items}
          onToggleFavorite={toggleFavorite}
          onAddToWorkboard={addToWorkboard}
          addedIds={addedIds}
          documentSnippets={data.document_snippets}
          compareIds={compareIds}
          onToggleCompare={toggleCompare}
        />
      ) : (
        <KanbanBoard tenders={items} onStatusChange={changeStatus} />
      )}
    </div>
  );
}



function formatCompareMoney(value, currency = "RUB") {
  if (value == null) return "—";
  return new Intl.NumberFormat("ru-RU", {
    style: "currency",
    currency,
    maximumFractionDigits: 0,
  }).format(value);
}

function formatCompareDate(value, hasTime = true) {
  if (!value) return "—";
  return new Intl.DateTimeFormat(
    "ru-RU",
    hasTime ? { dateStyle: "medium", timeStyle: "short" } : { dateStyle: "medium" },
  ).format(new Date(value));
}

function TenderCompareTable({ tenders, onClose }) {
  const rows = [
    ["Заказчик", (t) => t.customer?.name || "—"],
    ["ИНН заказчика", (t) => t.customer?.inn || "—"],
    ["Предмет закупки", (t) => t.subject || t.title || "—"],
    ["Категория предмета", (t) => ({ goods: "Товар", work: "Работа", service: "Услуга" })[t.procurement_category] || "Не определено"],
    ["НМЦК", (t) => formatCompareMoney(t.nmck, t.currency)],
    ["Регион заказчика", (t) => t.region || "—"],
    ["Способ закупки", (t) => t.procedure_type || "—"],
    ["Срок подачи заявок", (t) => formatCompareDate(t.submission_end_date, t.submission_end_date_has_time)],
    ["Дата процедуры", (t) => formatCompareDate(t.procedure_date, t.procedure_date_has_time)],
    ["Дата подведения итогов", (t) => formatCompareDate(t.results_date, t.results_date_has_time)],
    ["Регион поставки", (t) => t.delivery_region || "—"],
    ["Лоты и товарные позиции", (t) => (
      t.lots?.length ? (
        <div className="compare-lot-summary">
          {t.lots.map((lot) => (
            <div className="compare-lot-summary__lot" key={lot.id || lot.lot_number}>
              <strong>Лот {lot.lot_number}: {lot.subject}</strong>
              <span>НМЦК: {formatCompareMoney(lot.nmck, t.currency)}</span>
              <span>ОКПД2: {lot.okpd2 || "не указан"}</span>
              {lot.items?.map((item, index) => (
                <span key={item.guid || index}>
                  {item.name || "Позиция"} · ОКПД2 {item.okpd2 || "—"} ·
                  {item.quantity ?? "количество не указано"} {item.unit || ""}
                  {item.national_regime && Object.values(item.national_regime).some(Boolean)
                    ? ` · нацрежим: ${Object.entries(item.national_regime).filter(([, value]) => value).map(([key]) => key).join(", ")}`
                    : ""}
                </span>
              ))}
            </div>
          ))}
        </div>
      ) : "Структурированные лоты не представлены"
    )],
    ["Обеспечение заявки", (t) => t.bid_security_required == null ? "Не определено" : t.bid_security_required ? [t.bid_security_amount != null ? formatCompareMoney(t.bid_security_amount, t.currency) : null, t.bid_security_percent != null ? `${t.bid_security_percent}%` : null, t.bid_security_form].filter(Boolean).join(" · ") || "Требуется" : "Не требуется"],
    ["Обеспечение контракта", (t) => t.contract_security_required == null ? "Не определено" : t.contract_security_required ? [t.contract_security_amount != null ? formatCompareMoney(t.contract_security_amount, t.currency) : null, t.contract_security_percent != null ? `${t.contract_security_percent}%` : null, t.contract_security_form].filter(Boolean).join(" · ") || "Требуется" : "Не требуется"],
    ["Независимая гарантия", (t) => t.independent_guarantee_required == null ? "Не определено" : t.independent_guarantee_required ? "Требуется" : "Не требуется"],
    ["Национальный режим", (t) => t.national_regime_known == null ? "Не определено" : (t.national_regime || []).length ? t.national_regime.join(", ") : "Не установлен"],
    ["Основание национального режима", (t) => t.national_regime_basis || "—"],
    ["Аванс", (t) => t.advance_percent == null ? "Не определён" : `${t.advance_percent}%`],
    ["Условия оплаты", (t) => t.payment_terms || "Не определены"],
    ["Срок оплаты после поставки", (t) => t.payment_after_delivery_days == null ? "Не определён" : `${t.payment_after_delivery_days} дней`],
    ["Условия участия СМП", (t) => ({ exclusive: "Только для СМП", required_involvement: "Требуется привлечение СМП", unrestricted: "Не ограничено участием только СМП" })[t.sme_participation_mode] || "Не определено"],
    ["Направление закупки", (t) => ({ equipment: "Поставка оборудования", materials: "Поставка материалов", construction: "Строительно-монтажные работы", services: "Оказание услуг" })[t.procurement_direction] || "Не определено"],
    ["Требования к участникам", (t) => t.participant_requirements || "Не определены"],
    ["Место поставки / исполнения", (t) => t.delivery_address || "—"],
    ["Основные характеристики объекта", (t) => t.description || t.subject || "—"],
    ["Ссылка на извещение", (t) => t.source_url || "—"],
  ];

  return (
    <section className="compare-panel">
      <div className="compare-panel__header">
        <h2>Сравнение закупок</h2>
        <button type="button" className="btn-secondary" onClick={onClose}>Закрыть сравнение</button>
      </div>
      <div className="compare-panel__scroll">
        <table className="compare-table">
          <thead>
            <tr>
              <th>Параметр</th>
              {tenders.map((t) => (
                <th key={t.id}>
                  <strong>{t.registry_number}</strong>
                  <span>{LAW_LABELS[t.law] || t.law}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map(([label, getter]) => (
              <tr key={label}>
                <th scope="row">{label}</th>
                {tenders.map((t) => (
                  <td key={t.id}>{getter(t)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
