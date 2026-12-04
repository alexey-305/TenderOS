import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client.js";
import { useAuth } from "../auth/AuthContext.jsx";
import { STATUS_LABELS } from "../components/WorkboardColumn.jsx";
import { STATUS_ORDER } from "../constants/workboard.js";

const ROLE_LABELS = { owner: "Владелец", admin: "Администратор", member: "Сотрудник" };

const TAB_OPTIONS = [
  { code: "applications", label: "Подача заявок", hint: "Закупки, которые ещё можно/нужно подавать: анализ, согласование, подготовка заявки, подана." },
  { code: "auction", label: "Аукцион", hint: "Закупки со статусом «Подана» переходят сюда сразу после отметки о подаче заявки." },
  { code: "contract", label: "Подписание контракта", hint: "Закупки с отмеченным итогом: победа, проигрыш, отказ." },
];

const DEFAULT_STATUS_COLORS = {
  analysis: "#8b5cf6",
  approval: "#f59e0b",
  preparing_bid: "#f97316",
  submitted: "#06b6d4",
  won: "#22c55e",
  lost: "#ef4444",
  declined: "#64748b",
};

export default function SettingsPage() {
  const { me, refresh } = useAuth();
  const [selected, setSelected] = useState(
    new Set(me?.account?.enabled_workboard_tabs || ["applications", "auction", "contract"])
  );
  const [selectedStatuses, setSelectedStatuses] = useState(
    new Set(me?.account?.enabled_quick_statuses || STATUS_ORDER)
  );
  const [colors, setColors] = useState({ ...DEFAULT_STATUS_COLORS, ...(me?.account?.status_colors || {}) });
  const [notificationsEnabled, setNotificationsEnabled] = useState(me?.account?.notifications_enabled ?? true);
  const [notificationTime, setNotificationTime] = useState(me?.account?.notification_time || "09:00");
  const [notificationFrequencyDays, setNotificationFrequencyDays] = useState(
    me?.account?.notification_frequency_days ?? 1
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [saved, setSaved] = useState(false);

  const toggle = (code) => {
    setSaved(false);
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(code)) next.delete(code);
      else next.add(code);
      return next;
    });
  };

  const toggleStatus = (code) => {
    setSaved(false);
    setSelectedStatuses((prev) => {
      const next = new Set(prev);
      if (next.has(code)) next.delete(code);
      else next.add(code);
      return next;
    });
  };

  const setColor = (code, value) => {
    setSaved(false);
    setColors((prev) => ({ ...prev, [code]: value }));
  };

  const handleSave = async () => {
    if (selected.size === 0) {
      setError("Нужно оставить включённой хотя бы одну вкладку");
      return;
    }
    if (selectedStatuses.size === 0) {
      setError("Нужно оставить включённым хотя бы один статус");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      // Сохраняем в фиксированном порядке TAB_OPTIONS/STATUS_ORDER, а не в
      // порядке кликов — так вкладки и статусы всегда идут в одном и том же
      // порядке и на доске, и в выпадающем списке.
      const orderedTabs = TAB_OPTIONS.map((t) => t.code).filter((c) => selected.has(c));
      const orderedStatuses = STATUS_ORDER.filter((c) => selectedStatuses.has(c));
      await api.updateAccountSettings({
        enabled_workboard_tabs: orderedTabs,
        enabled_quick_statuses: orderedStatuses,
        status_colors: colors,
        notifications_enabled: notificationsEnabled,
        notification_time: notificationTime,
        notification_frequency_days: Number(notificationFrequencyDays),
      });
      await refresh();
      setSaved(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Не удалось сохранить настройки");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="page">
      <div className="page__header">
        <h1>Настройки</h1>
      </div>
      <p className="page__description">
        Настройки на весь аккаунт — применяются ко всем сотрудникам компании.
      </p>

      <div className="settings-card">
        <h2 className="settings-card__title">Вкладки рабочей доски</h2>
        {TAB_OPTIONS.map((tab) => (
          <label key={tab.code} className="settings-checkbox">
            <input type="checkbox" checked={selected.has(tab.code)} onChange={() => toggle(tab.code)} />
            <div>
              <div className="settings-checkbox__label">{tab.label}</div>
              <div className="settings-checkbox__hint">{tab.hint}</div>
            </div>
          </label>
        ))}
      </div>

      <div className="settings-card">
        <h2 className="settings-card__title">Статусы раздела «Мои тендеры»</h2>
        <p className="settings-card__hint">
          Выбор определяет, какие статусные колонки отображаются на рабочей доске и какие варианты
          доступны в карточке закупки. Скрытие колонки не удаляет закупки и не меняет присвоенные им статусы.
          Цвет используется для подсветки закупки в списке.
        </p>
        {STATUS_ORDER.map((code) => (
          <div key={code} className="settings-status-row">
            <label className="settings-checkbox settings-status-row__checkbox">
              <input type="checkbox" checked={selectedStatuses.has(code)} onChange={() => toggleStatus(code)} />
              <div className="settings-checkbox__label">{STATUS_LABELS[code]}</div>
            </label>
            <input
              type="color"
              value={colors[code] || "#94a3b8"}
              onChange={(e) => setColor(code, e.target.value)}
              title="Цвет подсветки строки"
            />
          </div>
        ))}
      </div>

      <div className="settings-card">
        <h2 className="settings-card__title">Email-уведомления</h2>
        <p className="settings-card__hint">
          Дайджест по закупкам, которые требуют внимания: подготовка заявки (пока статус не «Подана»),
          приближающийся аукцион (пока статус «Подана» и дата процедуры ещё не наступила) и срок
          подписания контракта (после публикации итогового протокола для закупок со статусом «Победа»).
        </p>
        <label className="settings-checkbox">
          <input
            type="checkbox"
            checked={notificationsEnabled}
            onChange={(e) => {
              setSaved(false);
              setNotificationsEnabled(e.target.checked);
            }}
          />
          <div className="settings-checkbox__label">Присылать email-уведомления</div>
        </label>
        <div className="settings-status-row">
          <label className="settings-checkbox__label" htmlFor="notification-time">
            Время отправки (МСК)
          </label>
          <input
            id="notification-time"
            type="time"
            value={notificationTime}
            disabled={!notificationsEnabled}
            onChange={(e) => {
              setSaved(false);
              setNotificationTime(e.target.value);
            }}
          />
        </div>
        <div className="settings-status-row">
          <label className="settings-checkbox__label" htmlFor="notification-frequency">
            Периодичность, дней
          </label>
          <input
            id="notification-frequency"
            type="number"
            min={1}
            max={30}
            value={notificationFrequencyDays}
            disabled={!notificationsEnabled}
            onChange={(e) => {
              setSaved(false);
              setNotificationFrequencyDays(e.target.value);
            }}
            style={{ width: 70 }}
          />
        </div>
      </div>

      {error && <div className="page__hint">{error}</div>}
      {saved && !error && <div className="settings-card__saved">Сохранено</div>}

      <button type="button" className="btn-primary" onClick={handleSave} disabled={saving}>
        {saving ? "Сохраняем…" : "Сохранить"}
      </button>

      <MembersSection canManage={me?.role === "owner" || me?.role === "admin"} />
    </div>
  );
}

// Регистрация новых пользователей прямо админом (почта + пароль), без письма-
// приглашения — такого флоу в проекте пока нет (см. комментарий в schemas.py
// у CreateMemberRequest), а человеку нужно попасть в систему сразу.
function MembersSection({ canManage }) {
  const [members, setMembers] = useState([]);
  const [loadError, setLoadError] = useState(null);
  const [form, setForm] = useState({ email: "", password: "", full_name: "", role: "member" });
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState(null);
  const [createdOk, setCreatedOk] = useState(false);

  const loadMembers = () => {
    api
      .listMembers()
      .then(setMembers)
      .catch((err) => setLoadError(err instanceof ApiError ? err.message : "Не удалось загрузить список пользователей"));
  };

  useEffect(() => {
    loadMembers();
  }, []);

  const handleCreate = async (e) => {
    e.preventDefault();
    setCreating(true);
    setCreateError(null);
    setCreatedOk(false);
    try {
      await api.createMember({
        email: form.email,
        password: form.password,
        full_name: form.full_name || null,
        role: form.role,
      });
      setForm({ email: "", password: "", full_name: "", role: "member" });
      setCreatedOk(true);
      loadMembers();
    } catch (err) {
      setCreateError(err instanceof ApiError ? err.message : "Не удалось создать пользователя");
    } finally {
      setCreating(false);
    }
  };

  return (
    <div className="settings-card">
      <h2 className="settings-card__title">Пользователи</h2>
      {loadError && <div className="page__hint">{loadError}</div>}

      <table className="members-table">
        <thead>
          <tr>
            <th>Email</th>
            <th>Имя</th>
            <th>Роль</th>
          </tr>
        </thead>
        <tbody>
          {members.map((m) => (
            <tr key={m.id}>
              <td>{m.user.email}</td>
              <td>{m.user.full_name || "—"}</td>
              <td>{ROLE_LABELS[m.role] || m.role}</td>
            </tr>
          ))}
        </tbody>
      </table>

      {canManage ? (
        <form className="members-form" onSubmit={handleCreate}>
          <p className="settings-card__hint">
            Добавить нового сотрудника напрямую — указываете почту и пароль, сотрудник сразу может войти.
          </p>
          <div className="members-form__row">
            <input
              type="email"
              placeholder="Email"
              required
              value={form.email}
              onChange={(e) => setForm((f) => ({ ...f, email: e.target.value }))}
            />
            <input
              type="text"
              placeholder="Имя (необязательно)"
              value={form.full_name}
              onChange={(e) => setForm((f) => ({ ...f, full_name: e.target.value }))}
            />
          </div>
          <div className="members-form__row">
            <input
              type="password"
              placeholder="Пароль"
              required
              value={form.password}
              onChange={(e) => setForm((f) => ({ ...f, password: e.target.value }))}
            />
            <select value={form.role} onChange={(e) => setForm((f) => ({ ...f, role: e.target.value }))}>
              <option value="member">Сотрудник</option>
              <option value="admin">Администратор</option>
            </select>
          </div>
          {createError && <div className="page__hint">{createError}</div>}
          {createdOk && !createError && <div className="settings-card__saved">Пользователь создан</div>}
          <button type="submit" className="btn-primary" disabled={creating}>
            {creating ? "Создаём…" : "Добавить пользователя"}
          </button>
        </form>
      ) : (
        <p className="settings-card__hint">Добавлять пользователей могут только владелец или администратор аккаунта.</p>
      )}
    </div>
  );
}
