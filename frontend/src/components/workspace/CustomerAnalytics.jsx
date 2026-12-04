import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../../api/client.js";

export default function CustomerAnalytics({ customerId }) {
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!customerId) return;
    let active = true;
    api.getCustomerAnalytics(customerId)
      .then((result) => { if (active) { setData(result); setError(""); } })
      .catch(() => { if (active) setError("Не удалось загрузить аналитику заказчика"); });
    return () => { active = false; };
  }, [customerId]);

  if (!customerId) return null;
  return (
    <div className="customer-analytics">
      <h4>Аналитика заказчика</h4>
      {error && <p className="customer-analytics__error">{error}</p>}
      {!data && !error && <p className="customer-analytics__muted">Загрузка…</p>}
      {data && (
        <>
          <div className="customer-analytics__metrics">
            <div><strong>{data.summary.tenders_count}</strong><span>Закупок</span></div>
            <div><strong>{data.summary.average_reduction_percent == null ? "—" : data.summary.average_reduction_percent.toFixed(1) + "%"}</strong><span>Среднее снижение</span></div>
            <div><strong>{data.summary.failed_count}</strong><span>Несостоявшихся</span></div>
          </div>
          <button
            type="button"
            className="customer-analytics__open-list"
            onClick={() => navigate(`/?customer=${encodeURIComponent(data.customer.inn || data.customer.name)}`)}
          >
            Все закупки этого заказчика
          </button>
          {data.history_by_year?.length > 0 && (
            <div className="customer-analytics__history">
              <strong>История по годам</strong>
              {data.history_by_year.map((row) => (
                <div key={`${row.year}-${row.currency}`}>
                  <span>{row.year} · {row.tenders_count} закупок</span>
                  <span>{Number(row.nmck_total).toLocaleString("ru-RU")} {row.currency}</span>
                </div>
              ))}
            </div>
          )}
          {data.top_procurements?.length > 0 && (
            <div className="customer-analytics__winners">
              <strong>Чаще всего закупает</strong>
              {data.top_procurements.slice(0, 5).map((item, index) => (
                <div key={`${item.okpd2 || "no-code"}-${index}`}>
                  <span>{item.subject}</span>
                  <span>{item.tenders_count} закупок · ОКПД2 {item.okpd2 || "—"}</span>
                </div>
              ))}
            </div>
          )}
          <div className="customer-analytics__totals">
            {data.summary.nmck_by_currency.map((item) => (
              <span key={item.currency}>Объём НМЦК: {Number(item.total).toLocaleString("ru-RU")} {item.currency}</span>
            ))}
          </div>
          <div className="customer-analytics__winners">
            <strong>Основные победители</strong>
            {data.top_winners.length ? data.top_winners.slice(0, 5).map((winner) => (
              <div key={winner.id + "-" + winner.currency}>
                <span>{winner.name} · ИНН {winner.inn}</span>
                <span>{winner.wins} побед · {Number(winner.won_sum).toLocaleString("ru-RU")} {winner.currency}</span>
              </div>
            )) : <p className="customer-analytics__muted">Нет подтверждённых сведений о победителях</p>}
          </div>
        </>
      )}
    </div>
  );
}
