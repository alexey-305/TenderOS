import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "../api/client.js";

export default function NotificationsPage() {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();

  const load = () => api.listNotifications().then(setItems).catch((err) => {
    setError(err instanceof ApiError ? err.message : "Не удалось загрузить уведомления");
  });

  useEffect(() => {
    let cancelled = false;
    api.listNotifications()
      .then((rows) => { if (!cancelled) setItems(rows); })
      .catch((err) => { if (!cancelled) setError(err instanceof ApiError ? err.message : "Не удалось загрузить уведомления"); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);

  const markRead = async (item) => {
    if (!item.is_read) {
      await api.markNotificationRead(item.id);
      setItems((prev) => prev.map((row) => row.id === item.id ? { ...row, is_read: true } : row));
      window.dispatchEvent(new CustomEvent("notifications:updated"));
    }
    if (item.related_tender_id) navigate(`/?tender=${item.related_tender_id}`);
  };

  const markAllRead = async () => {
    setBusy(true);
    try {
      await api.markAllNotificationsRead();
      setItems((prev) => prev.map((row) => ({ ...row, is_read: true })));
      window.dispatchEvent(new CustomEvent("notifications:updated"));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Не удалось отметить уведомления");
    } finally {
      setBusy(false);
    }
  };

  if (loading) return <div className="page"><div className="empty-state">Загрузка уведомлений…</div></div>;

  const unread = items.filter((item) => !item.is_read).length;
  return (
    <div className="page notifications-page">
      <div className="page__header">
        <div>
          <h1>Уведомления</h1>
          <p className="page__hint">Новые закупки по сохранённым ключам и изменения в отслеживаемых закупках.</p>
        </div>
        <button type="button" disabled={!unread || busy} onClick={markAllRead}>
          {busy ? "Обновление…" : "Отметить все прочитанными"}
        </button>
      </div>
      {error && <div className="page__hint">{error}</div>}
      {!items.length ? (
        <div className="empty-state">Уведомлений пока нет.</div>
      ) : (
        <div className="notifications-list">
          {items.map((item) => (
            <button
              type="button"
              className={"notification-card" + (item.is_read ? "" : " notification-card--unread")}
              key={item.id}
              onClick={() => markRead(item)}
            >
              <span className="notification-card__status">{item.is_read ? "Прочитано" : "Новое"}</span>
              <strong>{item.title}</strong>
              {item.body && <span className="notification-card__body">{item.body}</span>}
              <time>{new Date(item.created_at).toLocaleString("ru-RU")}</time>
              {item.related_tender_id && <span className="notification-card__link">Открыть закупку →</span>}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
