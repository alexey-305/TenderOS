import { useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { api, ApiError } from "../api/client.js";
import { useAuth } from "../auth/AuthContext.jsx";
import WorkspaceStageTabs from "../components/workspace/WorkspaceStageTabs.jsx";
import TenderListColumn from "../components/workspace/TenderListColumn.jsx";
import TenderDetailPanel from "../components/workspace/TenderDetailPanel.jsx";

// Рабочее пространство на 2 колонки (список закупок | карточка на 50vw).
// Третья, "левая" колонка из первой версии (шаблоны/ключи/избранное) убрана
// по просьбе пользователя — сохранённые ключи теперь живут в основном
// сайдбаре (Sidebar.jsx, пункт "Сохранённые ключи"), чтобы не дублировать
// навигацию. "Все тендеры" — обычное состояние по умолчанию, "Избранное" —
// у него уже есть собственный полноценный пункт сайдбара (/favorites).
export default function WorkspacePage() {
  const { me } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [customerFilter, setCustomerFilter] = useState("");
  const [activeKey, setActiveKey] = useState({ type: "builtin", id: "all", label: "Все тендеры" });
  const [selectedTenderId, setSelectedTenderId] = useState(null);
  const [savedTenders, setSavedTenders] = useState([]);
  const [savedError, setSavedError] = useState(null);
  const [documentMatches, setDocumentMatches] = useState({});
  const [profileRelevance, setProfileRelevance] = useState({});

  // Клик по сохранённому ключу в сайдбаре ведёт на "/?template=<id>&label=…"
  useEffect(() => {
    const params = new URLSearchParams(location.search);
    const templateId = params.get("template");
    if (templateId) {
      setCustomerFilter("");
      setActiveKey({ type: "template", id: templateId, label: params.get("label") || "Ключ" });
      setSelectedTenderId(null);
    } else if (params.get("customer")) {
      const customer = params.get("customer");
      setCustomerFilter(customer);
      setActiveKey({ type: "builtin", id: "customer", label: `Закупки заказчика: ${customer}` });
      setSelectedTenderId(null);
    } else if (customerFilter) {
      setCustomerFilter("");
      setActiveKey({ type: "builtin", id: "all", label: "Все тендеры" });
    }
  }, [location.search]);

  // "/?tender=<id>" — прямая ссылка на карточку конкретной закупки (нужна для
  // email-дайджеста уведомлений, п.3 правок: "ссылка для перехода
  // непосредственно к соответствующей закупке в TenderOS"). TenderDetailPanel
  // грузит данные по tenderId напрямую через api.getTender(), поэтому ссылка
  // работает независимо от того, есть ли закупка в текущем отфильтрованном
  // списке слева.
  useEffect(() => {
    const params = new URLSearchParams(location.search);
    const tenderId = params.get("tender");
    if (tenderId) {
      setSelectedTenderId(tenderId);
    }
  }, [location.search]);

  const loadSaved = () => {
    api
      .listSavedTenders()
      .then((res) => {
        setSavedTenders(res);
        setSavedError(null);
      })
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) return;
        setSavedError("Рабочая доска недоступна — бэкенд не отвечает");
      });
  };

  useEffect(loadSaved, []);

  const savedByTenderId = useMemo(() => {
    const map = new Map();
    for (const s of savedTenders) map.set(s.tender.id, s);
    return map;
  }, [savedTenders]);

  const enabledWorkboardTabs = me?.account?.enabled_workboard_tabs || ["applications", "auction", "contract"];
  const enabledQuickStatuses = me?.account?.enabled_quick_statuses || [];
  const statusColors = me?.account?.status_colors || {};

  const changeStatus = async (savedTenderId, status) => {
    setSavedTenders((prev) => prev.map((i) => (i.id === savedTenderId ? { ...i, status } : i)));
    try {
      await api.updateSavedTender(savedTenderId, { status });
    } finally {
      loadSaved();
    }
  };

  // Выпадающий список статуса в шапке карточки (вместо звёздочки) работает
  // и для ещё не добавленных на доску тендеров: выбор статуса сам добавляет
  // тендер на доску с этим статусом — отдельная кнопка "В работу" больше не
  // нужна как самостоятельный шаг.
  const quickSetStatus = async (tenderId, status) => {
    const existing = savedByTenderId.get(tenderId);
    if (existing) {
      await changeStatus(existing.id, status);
      return;
    }
    const created = await api.addSavedTender(tenderId);
    await api.updateSavedTender(created.id, { status });
    loadSaved();
  };

  const changeLabels = async (savedTenderId, labels) => {
    setSavedTenders((prev) => prev.map((i) => (i.id === savedTenderId ? { ...i, labels } : i)));
    try {
      await api.updateSavedTender(savedTenderId, { labels });
    } catch {
      loadSaved();
    }
  };

  const removeFromWorkboard = async (savedTenderId) => {
    setSavedTenders((prev) => prev.filter((i) => i.id !== savedTenderId));
    try {
      await api.updateSavedTender(savedTenderId, { is_hidden: true });
    } catch {
      loadSaved();
    }
  };

  return (
    <div className="workspace">
      {savedError && <div className="page__hint">{savedError}</div>}
      <WorkspaceStageTabs savedTenders={savedTenders} enabledCodes={enabledWorkboardTabs} />
      <div className="workspace__grid">
        <TenderListColumn
          activeKey={activeKey}
          customerFilter={customerFilter}
          onClearCustomerFilter={() => navigate("/", { replace: true })}
          selectedId={selectedTenderId}
          onSelectTender={setSelectedTenderId}
          savedByTenderId={savedByTenderId}
          statusColors={statusColors}
          onDocumentMatchesChange={setDocumentMatches}
          onProfileRelevanceChange={setProfileRelevance}
        />
        <TenderDetailPanel
          tenderId={selectedTenderId}
          documentMatches={documentMatches[selectedTenderId] || []}
          relevance={profileRelevance[selectedTenderId] || null}
          savedTender={selectedTenderId ? savedByTenderId.get(selectedTenderId) : null}
          enabledQuickStatuses={enabledQuickStatuses}
          statusColors={statusColors}
          onQuickStatusChange={quickSetStatus}
          onLabelsChange={changeLabels}
          onRemove={removeFromWorkboard}
        />
      </div>
    </div>
  );
}
