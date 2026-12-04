import { useEffect, useState } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext.jsx";
import { api } from "../api/client.js";

// Календарь — самым верхним пунктом (по просьбе пользователя). Настройки
// вынесены из этого списка и закреплены отдельно внизу, у подвала с
// аккаунтом — см. render ниже (.sidebar__pinned).
const NAV_ITEMS = [
  { to: "/calendar", label: "Календарь", icon: "📅" },
  { to: "/", label: "Поиск тендеров", icon: "🔍" },
  { to: "/workboard", label: "Мои тендеры", icon: "📋" },
  { to: "/search-templates", label: "Сохранённые ключи", icon: "🔑", expandable: true },
  { to: "/favorites", label: "Избранное", icon: "⭐" },
  { to: "/nmck", label: "Калькулятор НМЦК", icon: "🧮" },
  { to: "/analytics", label: "Аналитика", icon: "📊" },
  { to: "/notifications", label: "Уведомления", icon: "🔔" },
];

export default function Sidebar() {
  const { me, logout } = useAuth();
  const [templates, setTemplates] = useState([]);
  const [unreadNotifications, setUnreadNotifications] = useState(0);
  const location = useLocation();
  const navigate = useNavigate();

  // Сохранённые ключи живут прямо здесь, под "Сохранённые ключи" — раньше
  // дублировались ещё и отдельным столбцом внутри рабочего пространства
  // (WorkspacePage), пользователь попросил убрать дублирование: один список,
  // один источник правды. Клик по ключу ведёт на "/" с этим ключом активным
  // (WorkspacePage читает ?template=&label= из URL).
  useEffect(() => {
    api.listSearchTemplates().then(setTemplates).catch(() => setTemplates([]));
  }, [location.pathname]);

  useEffect(() => {
    const loadUnread = () => api.getUnreadNotificationCount()
      .then((result) => setUnreadNotifications(result.count || 0))
      .catch(() => setUnreadNotifications(0));
    loadUnread();
    window.addEventListener("notifications:updated", loadUnread);
    return () => window.removeEventListener("notifications:updated", loadUnread);
  }, [location.pathname]);

  const activeTemplateId = new URLSearchParams(location.search).get("template");

  const initial = (me?.user?.full_name || me?.user?.email || "?").trim().charAt(0).toUpperCase();

  return (
    <aside className="sidebar">
      <div className="sidebar__logo">
        <span className="sidebar__logo-mark">Т</span>
        <span className="sidebar__logo-text">TenderOS</span>
      </div>

      <nav className="sidebar__nav">
        {NAV_ITEMS.map((item) => (
          <div key={item.to}>
            <NavLink
              to={item.to}
              className={({ isActive }) =>
                "sidebar__link" + (isActive ? " sidebar__link--active" : "")
              }
              end={item.to === "/"}
            >
              <span className="sidebar__icon">{item.icon}</span>
              <span>{item.label}</span>
              {item.to === "/notifications" && unreadNotifications > 0 && (
                <span className="sidebar__notification-count">{unreadNotifications > 99 ? "99+" : unreadNotifications}</span>
              )}
            </NavLink>

            {item.expandable && templates.length > 0 && (
              <div className="sidebar__sublist">
                {templates.map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    className={
                      "sidebar__sublink" +
                      (activeTemplateId === t.id && location.pathname === "/" ? " sidebar__sublink--active" : "")
                    }
                    title={t.name}
                    onClick={() =>
                      navigate(`/?template=${t.id}&label=${encodeURIComponent(t.name)}`)
                    }
                  >
                    {t.name}
                  </button>
                ))}
              </div>
            )}
          </div>
        ))}
      </nav>

      <div className="sidebar__pinned">
        <NavLink
          to="/settings"
          className={({ isActive }) =>
            "sidebar__link" + (isActive ? " sidebar__link--active" : "")
          }
        >
          <span className="sidebar__icon">⚙️</span>
          <span>Настройки</span>
        </NavLink>
      </div>

      <div className="sidebar__footer">
        <div className="sidebar__account">{me?.account?.name}</div>
        <div className="sidebar__user">
          <span className="sidebar__user-avatar">{initial}</span>
          <span className="sidebar__user-name">{me?.user?.full_name || me?.user?.email}</span>
          <button className="sidebar__logout" onClick={logout} title="Выйти" type="button">
            ⏻
          </button>
        </div>
      </div>
    </aside>
  );
}
