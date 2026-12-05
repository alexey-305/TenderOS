const LAWS = [
  { value: "", label: "Все законы" },
  { value: "44-ФЗ", label: "44-ФЗ" },
  { value: "223-ФЗ", label: "223-ФЗ" },
];

import { useEffect, useState } from "react";
import { api } from "../api/client.js";

export default function FilterBar({ filters, onChange, view, onViewChange }) {
  const [okpd2Suggestions, setOkpd2Suggestions] = useState([]);
  useEffect(() => {
    const query = (filters.okpd2 || "").trim();
    if (query.length < 2) { setOkpd2Suggestions([]); return undefined; }
    let cancelled = false;
    const timer = setTimeout(() => {
      api.searchOkpd2Codes({ q: query, limit: 12 })
        .then((result) => { if (!cancelled) setOkpd2Suggestions(result.items || []); })
        .catch(() => { if (!cancelled) setOkpd2Suggestions([]); });
    }, 250);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [filters.okpd2]);
  const set = (key) => (e) => onChange({ ...filters, [key]: e.target.value });

  const setActiveOnly = (e) => {
    const next = { ...filters };
    if (e.target.checked) {
      next.active_only = true;
    } else {
      delete next.active_only;
    }
    onChange(next);
  };

  return (
    <div className="filter-bar">
      <input
        className="filter-bar__search"
        type="text"
        placeholder="Поиск по закупке и тексту документов…"
        value={filters.q || ""}
        onChange={set("q")}
      />

      <select className="filter-bar__select" value={filters.law || ""} onChange={set("law")}>
        {LAWS.map((l) => (
          <option key={l.value} value={l.value}>
            {l.label}
          </option>
        ))}
      </select>

      <input
        className="filter-bar__input"
        type="text"
        placeholder="Регион"
        value={filters.region || ""}
        onChange={set("region")}
      />

      <input
        className="filter-bar__input"
        type="text"
        placeholder="ОКПД2: код или наименование"
        title="Поиск по полному классификатору ОКПД2: начните вводить код или наименование"
        list="tenderos-okpd2-suggestions"
        value={filters.okpd2 || ""}
        onChange={set("okpd2")}
      />
      <datalist id="tenderos-okpd2-suggestions">
        {okpd2Suggestions.map((item) => (
          <option key={item.code} value={item.code} label={item.name} />
        ))}
      </datalist>

      <input
        className="filter-bar__input filter-bar__input--narrow"
        type="number"
        placeholder="НМЦК от"
        value={filters.min_nmck || ""}
        onChange={set("min_nmck")}
      />
      <input
        className="filter-bar__input filter-bar__input--narrow"
        type="number"
        placeholder="НМЦК до"
        value={filters.max_nmck || ""}
        onChange={set("max_nmck")}
      />

      <label className="filter-bar__checkbox">
        <input
          type="checkbox"
          checked={Boolean(filters.active_only)}
          onChange={setActiveOnly}
        />
        Только активные
      </label>

      <div className="filter-bar__view-toggle">
        <button
          className={"view-toggle__btn" + (view === "table" ? " view-toggle__btn--active" : "")}
          onClick={() => onViewChange("table")}
          type="button"
        >
          Таблица
        </button>
        <button
          className={"view-toggle__btn" + (view === "kanban" ? " view-toggle__btn--active" : "")}
          onClick={() => onViewChange("kanban")}
          type="button"
        >
          Канбан
        </button>
      </div>
    </div>
  );
}
