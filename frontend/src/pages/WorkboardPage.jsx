import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client.js";
import { useAuth } from "../auth/AuthContext.jsx";
import WorkboardColumn from "../components/WorkboardColumn.jsx";
import { STATUS_ORDER } from "../constants/workboard.js";

export default function WorkboardPage() {
  const { me } = useAuth();
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  // Пустой массив — осознанный выбор пользователя «не показывать ни
  // одного статуса», а не отсутствие настройки. Fallback нужен только для
  // старых/неполных ответов API, где поле ещё не передано.
  const configuredStatuses = me?.account?.enabled_quick_statuses;
  const enabledStatuses = Array.isArray(configuredStatuses)
    ? configuredStatuses
    : STATUS_ORDER;

  const load = () => {
    setLoading(true);
    api
      .listSavedTenders()
      .then((res) => {
        setItems(res);
        setError(null);
      })
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) return;
        setError("Не удалось загрузить рабочую доску — бэкенд недоступен");
      })
      .finally(() => setLoading(false));
  };

  useEffect(() => { load(); }, []);

  const changeStatus = async (savedTenderId, status) => {
    setItems((prev) => prev.map((item) => item.id === savedTenderId ? { ...item, status } : item));
    try {
      await api.updateSavedTender(savedTenderId, { status });
    } catch {
      load();
      return;
    }
    load();
  };

  const hide = async (savedTenderId) => {
    setItems((prev) => prev.filter((item) => item.id !== savedTenderId));
    try {
      await api.updateSavedTender(savedTenderId, { is_hidden: true });
    } catch {
      load();
    }
  };

  const changeLabels = async (savedTenderId, labels) => {
    setItems((prev) => prev.map((item) => item.id === savedTenderId ? { ...item, labels } : item));
    try {
      await api.updateSavedTender(savedTenderId, { labels });
    } catch {
      load();
    }
  };

  return (
    <div className="page">
      <div className="page__header">
        <h1>Мои тендеры</h1>
      </div>
      <p className="page__description">
        Рабочая доска с пользовательскими статусами. Этапы «Подача заявок», «Аукцион» и
        «Подписание контракта» отображаются отдельно на главном экране. Какие статусы показывать
        здесь и какие варианты доступны в карточках, настраивается в <Link to="/settings">настройках</Link>.
      </p>

      {error && <div className="page__hint">{error}</div>}
      {loading ? (
        <div className="empty-state">Загрузка…</div>
      ) : items.length === 0 ? (
        <div className="empty-state">
          Рабочая доска пуста — добавьте закупку в работу со страницы поиска.
        </div>
      ) : enabledStatuses.length === 0 ? (
        <div className="empty-state">
          Все статусы скрыты — включите хотя бы один в <Link to="/settings">настройках</Link>.
        </div>
      ) : (
        <WorkboardColumn
          items={items}
          statuses={enabledStatuses}
          onStatusChange={changeStatus}
          onHide={hide}
          onLabelsChange={changeLabels}
        />
      )}
    </div>
  );
}
