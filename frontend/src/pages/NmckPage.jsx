import { useState } from "react";
import { api } from "../api/client.js";

export default function NmckPage() {
  const [lines, setLines] = useState([{ description: "", price: "", quantity: 1 }]);
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);

  const updateLine = (idx, field, value) => {
    setLines((prev) => prev.map((l, i) => (i === idx ? { ...l, [field]: value } : l)));
  };

  const addLine = () => setLines((prev) => [...prev, { description: "", price: "", quantity: 1 }]);
  const removeLine = (idx) => setLines((prev) => prev.filter((_, i) => i !== idx));

  const calculate = async () => {
    setError(null);
    const payload = {
      method: "market_analysis",
      lines: lines
        .filter((l) => l.price !== "")
        .map((l) => ({
          description: l.description || "—",
          price: Number(l.price),
          quantity: Number(l.quantity) || 1,
        })),
    };
    try {
      const res = await api.calculateNmck(payload);
      setResult(res);
    } catch (e) {
      setError("Бэкенд недоступен — запустите backend, чтобы выполнить расчёт.");
    }
  };

  return (
    <div className="page">
      <div className="page__header">
        <h1>Калькулятор НМЦК</h1>
      </div>
      <p className="page__description">
        Метод сопоставимых рыночных цен (ст. 22 44-ФЗ): среднее по ценам коммерческих предложений
        с отсечением выбросов — отличительная функция против Seldon.
      </p>

      <table className="nmck-table">
        <thead>
          <tr>
            <th>Позиция</th>
            <th>Цена, ₽</th>
            <th>Кол-во</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {lines.map((line, idx) => (
            <tr key={idx}>
              <td>
                <input
                  type="text"
                  value={line.description}
                  onChange={(e) => updateLine(idx, "description", e.target.value)}
                  placeholder="Наименование"
                />
              </td>
              <td>
                <input
                  type="number"
                  value={line.price}
                  onChange={(e) => updateLine(idx, "price", e.target.value)}
                  placeholder="0"
                />
              </td>
              <td>
                <input
                  type="number"
                  value={line.quantity}
                  onChange={(e) => updateLine(idx, "quantity", e.target.value)}
                />
              </td>
              <td>
                <button type="button" onClick={() => removeLine(idx)} className="nmck-table__remove">
                  ✕
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <div className="nmck-actions">
        <button type="button" onClick={addLine}>
          + Добавить позицию
        </button>
        <button type="button" className="btn-primary" onClick={calculate}>
          Рассчитать НМЦК
        </button>
      </div>

      {error && <div className="page__hint">{error}</div>}

      {result && (
        <div className="nmck-result">
          <div className="nmck-result__total">
            {new Intl.NumberFormat("ru-RU", { style: "currency", currency: "RUB" }).format(result.total)}
          </div>
          <div className="nmck-result__meta">
            Учтено позиций: {result.items_considered} · Метод: {result.method}
          </div>
        </div>
      )}
    </div>
  );
}
