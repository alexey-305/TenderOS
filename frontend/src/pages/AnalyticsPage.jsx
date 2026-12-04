import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client.js";
import { formatMoney } from "../utils/format.js";

const STATUS_LABELS = {
  analysis: "Анализ",
  approval: "Согласование",
  preparing_bid: "Подготовка заявки",
  submitted: "Заявка подана",
  won: "Выиграна",
  lost: "Проиграна",
  declined: "Отказались",
  new: "Новая",
  review: "Рассмотрение",
};

export default function AnalyticsPage() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [competitorData, setCompetitorData] = useState(null);
  const [competitorPrefix, setCompetitorPrefix] = useState("");
  const [competitorLoading, setCompetitorLoading] = useState(true);
  const [competitorError, setCompetitorError] = useState(null);
  const [customerDetail, setCustomerDetail] = useState(null);
  const [customerLoading, setCustomerLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    api.getAnalytics()
      .then((result) => { if (!cancelled) setData(result); })
      .catch((err) => { if (!cancelled) setError(err instanceof ApiError ? err.message : "Не удалось загрузить аналитику"); })
      .finally(() => { if (!cancelled) setLoading(false); });
    api.getCompetitorAnalytics()
      .then((result) => { if (!cancelled) setCompetitorData(result); })
      .catch((err) => { if (!cancelled) setCompetitorError(err instanceof ApiError ? err.message : "Не удалось загрузить конкурентов"); })
      .finally(() => { if (!cancelled) setCompetitorLoading(false); });
    return () => { cancelled = true; };
  }, []);

  if (loading) return <div className="page"><div className="empty-state">Загрузка аналитики…</div></div>;
  if (error) return <div className="page"><div className="page__hint">{error}</div></div>;
  if (!data) return null;

  const overview = data.overview;
  const maxCustomer = Math.max(1, ...data.top_customers.map((row) => row.nmck_total));
  const loadCompetitors = async () => {
    setCompetitorLoading(true);
    setCompetitorError(null);
    try {
      setCompetitorData(await api.getCompetitorAnalytics(competitorPrefix.trim()));
    } catch (err) {
      setCompetitorError(err instanceof ApiError ? err.message : "Не удалось загрузить конкурентов");
    } finally {
      setCompetitorLoading(false);
    }
  };

  const loadCustomer = async (customer) => {
    if (!customer?.id) return;
    setCustomerLoading(true);
    try {
      setCustomerDetail(await api.getCustomerAnalytics(customer.id));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Не удалось загрузить аналитику заказчика");
    } finally {
      setCustomerLoading(false);
    }
  };

  const amountLabel = (rows) => rows.length
    ? rows.map((row) => formatMoney(row.total, row.currency)).join(" · ")
    : "—";
  return (
    <div className="page analytics-page">
      <div className="page__header">
        <div>
          <h1>Аналитика</h1>
          <p className="page__hint">{data.scope}</p>
        </div>
        <button type="button" onClick={() => {
          setLoading(true);
          Promise.all([api.getAnalytics(), api.getCompetitorAnalytics(competitorPrefix.trim())])
            .then(([overviewResult, competitorResult]) => { setData(overviewResult); setCompetitorData(competitorResult); })
            .catch((err) => setError(err.message))
            .finally(() => setLoading(false));
        }}>
          Обновить
        </button>
      </div>

      <div className="analytics-kpis">
        <div className="analytics-kpi"><span>Закупок в работе</span><strong>{overview.tenders_count}</strong></div>
        <div className="analytics-kpi"><span>Суммарная НМЦК</span><strong>{amountLabel(overview.nmck_by_currency)}</strong></div>
        <div className="analytics-kpi"><span>Цена заключённых контрактов</span><strong>{amountLabel(overview.final_price_by_currency)}</strong></div>
        <div className="analytics-kpi"><span>Отмечено как выигранные</span><strong>{overview.marked_won_count}</strong></div>
      </div>

      <div className="analytics-grid">
        <section className="analytics-card">
          <h2>Воронка закупок</h2>
          {data.status_breakdown.length ? data.status_breakdown.map((row) => (
            <div className="analytics-status-row" key={row.status}>
              <span>{STATUS_LABELS[row.status] || row.status}</span>
              <strong>{row.count}</strong>
              <div className="analytics-bar"><i style={{ width: `${Math.max(3, row.count / Math.max(1, overview.tenders_count) * 100)}%` }} /></div>
            </div>
          )) : <p className="page__hint">Пока нет закупок на рабочей доске.</p>}
        </section>

        <section className="analytics-card">
          <h2>Основные заказчики</h2>
          {data.top_customers.length ? (
            <div className="analytics-table-wrap">
              <table className="analytics-table">
                <thead><tr><th>Заказчик</th><th>Закупок</th><th>Сумма НМЦК</th></tr></thead>
                <tbody>{data.top_customers.map((row) => (
                  <tr key={row.inn || row.name}>
                    <td>
                      <strong>{row.name}</strong><small>ИНН {row.inn || "не указан"}</small>
                      <button type="button" className="analytics-link" onClick={() => loadCustomer(row)}>История заказчика</button>
                    </td>
                    <td>{row.tenders_count}</td>
                    <td>
                      <div>{formatMoney(row.nmck_total, row.currency)}</div>
                      <div className="analytics-bar"><i style={{ width: `${row.nmck_total / maxCustomer * 100}%` }} /></div>
                    </td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          ) : <p className="page__hint">Данные о заказчиках появятся после добавления закупок в «Мои тендеры».</p>}
        </section>
      </div>

      <div className="analytics-grid">
        <section className="analytics-card">
          <h2>Структура закупок</h2>
          <h3>По категориям</h3>
          {(data.procurement_category_breakdown || []).map((row) => (
            <div className="analytics-status-row" key={row.category}>
              <span>{{ goods: "Товары", work: "Работы", service: "Услуги", unknown: "Не определено" }[row.category] || row.category}</span>
              <strong>{row.count}</strong>
            </div>
          ))}
          <h3>По направлениям</h3>
          {(data.procurement_direction_breakdown || []).map((row) => (
            <div className="analytics-status-row" key={row.direction}>
              <span>{{ equipment: "Оборудование", materials: "Материалы", construction: "Строительно-монтажные работы", services: "Услуги", unknown: "Не определено" }[row.direction] || row.direction}</span>
              <strong>{row.count}</strong>
            </div>
          ))}
        </section>

        <section className="analytics-card">
          <h2>Конкуренты по участию в ваших закупках</h2>
          <p className="page__hint">Можно ограничить выборку родительским или полным кодом ОКПД2. Статистика рассчитывается по участникам, раскрытым в протоколах.</p>
          <div className="analytics-filter">
            <input
              value={competitorPrefix}
              onChange={(event) => setCompetitorPrefix(event.target.value)}
              placeholder="Префикс ОКПД2, например 28.13"
            />
            <button type="button" onClick={loadCompetitors} disabled={competitorLoading}>
              {competitorLoading ? "Загрузка…" : "Применить"}
            </button>
          </div>
          {competitorError && <p className="page__hint">{competitorError}</p>}
          {competitorLoading ? <p className="page__hint">Загрузка статистики конкурентов…</p>
            : competitorData?.competitors?.length ? (
              <div className="analytics-table-wrap">
                <table className="analytics-table">
                  <thead><tr><th>Организация</th><th>Участий</th><th>Побед</th><th>Проигрышей</th><th>Средняя цена</th><th>Среднее снижение</th></tr></thead>
                  <tbody>{competitorData.competitors.map((row) => (
                    <tr key={row.inn || row.name}>
                      <td><strong>{row.name}</strong><small>ИНН {row.inn || "не указан"}</small></td>
                      <td>{row.participations}</td>
                      <td>{row.wins}</td>
                      <td>{row.losses}</td>
                      <td>{row.average_bid == null ? "—" : formatMoney(row.average_bid, row.currency)}</td>
                      <td>{row.average_reduction_percent == null ? "—" : `${row.average_reduction_percent.toFixed(1)}%`}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            ) : <p className="page__hint">Нет раскрытых данных о конкурентах по выбранному ОКПД2.</p>}
        </section>
      </div>

      {customerLoading && <section className="analytics-card"><p>Загрузка истории заказчика…</p></section>}
      {customerDetail && (
        <section className="analytics-card">
          <div className="analytics-customer-header">
            <div>
              <h2>{customerDetail.customer.name}</h2>
              <p className="page__hint">ИНН {customerDetail.customer.inn || "не указан"} · {customerDetail.customer.region || "Регион не указан"}</p>
            </div>
            <button type="button" onClick={() => setCustomerDetail(null)}>Закрыть</button>
          </div>
          <div className="analytics-kpis">
            <div className="analytics-kpi"><span>Всего закупок</span><strong>{customerDetail.summary.tenders_count}</strong></div>
            <div className="analytics-kpi"><span>Среднее снижение</span><strong>{customerDetail.summary.average_reduction_percent == null ? "—" : `${customerDetail.summary.average_reduction_percent.toFixed(1)}%`}</strong></div>
            <div className="analytics-kpi"><span>Несостоявшихся</span><strong>{customerDetail.summary.failed_count}</strong></div>
          </div>
          <h3>История закупок по годам</h3>
          {customerDetail.history_by_year?.length ? (
            <div className="analytics-table-wrap">
              <table className="analytics-table">
                <thead><tr><th>Год</th><th>Закупок</th><th>Сумма НМЦК</th></tr></thead>
                <tbody>{customerDetail.history_by_year.map((row) => (
                  <tr key={`${row.year}-${row.currency}`}><td>{row.year}</td><td>{row.tenders_count}</td><td>{formatMoney(row.nmck_total, row.currency)}</td></tr>
                ))}</tbody>
              </table>
            </div>
          ) : <p className="page__hint">В датах процедур нет данных для построения истории по годам.</p>}
          <h3>Что заказчик закупает чаще всего</h3>
          {customerDetail.top_procurements?.length ? (
            <div className="analytics-table-wrap">
              <table className="analytics-table">
                <thead><tr><th>Предмет позиции</th><th>ОКПД2</th><th>Закупок</th></tr></thead>
                <tbody>{customerDetail.top_procurements.map((row, index) => (
                  <tr key={`${row.okpd2 || "no-code"}-${index}`}>
                    <td>{row.subject}</td><td>{row.okpd2 || "—"}</td><td>{row.tenders_count}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          ) : <p className="page__hint">В загруженных лотах заказчика пока нет достаточных данных о товарных позициях.</p>}
          <h3>Чаще всего выигрывают</h3>
          {customerDetail.top_winners.length ? customerDetail.top_winners.map((winner) => (
            <div className="analytics-status-row" key={winner.id}>
              <span>{winner.name} · ИНН {winner.inn || "не указан"}</span><strong>{winner.wins}</strong>
            </div>
          )) : <p className="page__hint">Данные о победителях в протоколах не раскрыты.</p>}
        </section>
      )}
    </div>
  );
}
