import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client.js";
import { MOCK_SEARCH_TEMPLATES } from "../api/mockData.js";

const STATUSES = [
  { value: "", label: "Любой статус" },
  { value: "published", label: "Подача заявок" },
  { value: "commission_work", label: "Работа комиссии" },
  { value: "completed", label: "Завершена" },
  { value: "cancelled", label: "Отменена" },
  { value: "failed", label: "Несостоявшаяся" },
  { value: "unknown", label: "Статус не определён" },
];

// Значения — реальные строки TenderStatus/ProcedureType enum на бэкенде
// (app/models/enums.py), поэтому передаются как есть, без перевода значения.
const PROCEDURE_TYPES = [
  { value: "", label: "Любой способ" },
  { value: "электронный аукцион", label: "Электронный аукцион" },
  { value: "открытый конкурс", label: "Открытый конкурс" },
  { value: "запрос котировок", label: "Запрос котировок" },
  { value: "запрос предложений", label: "Запрос предложений" },
  { value: "единственный поставщик", label: "Единственный поставщик" },
  { value: "иное", label: "Иное" },
];


function procedureTypesForLaws(laws = []) {
  const selected = new Set(laws);
  if (selected.size > 0 && ![...selected].some((law) => ["44-ФЗ", "223-ФЗ", "615-ПП", "коммерческая", "малая закупка"].includes(law))) return [];
  if (selected.size === 1 && selected.has("44-ФЗ")) {
    return PROCEDURE_TYPES.filter((item) => !["запрос предложений", "иное"].includes(item.value));
  }
  return PROCEDURE_TYPES;
}

const EMPTY_FORM = {
  q: "",
  law: "",
  region: "",
  status: "",
  min_nmck: "",
  max_nmck: "",
  okpd2: "",
  procedure_type: "",
  customer: "",
  active_only: false,
  include_terms: "",
  exclude_terms: "",
  match_mode: "any",
  laws: ["44-ФЗ", "223-ФЗ", "615-ПП", "коммерческая", "малая закупка", "план-график", "торги по продаже"],
  procedure_types: [],
  regions: "",
  okpd2_codes: "",
  customer_inns: "",
  delivery_regions: "",
  submission_deadline_days: "",
  submission_deadline_from: "",
  submission_deadline_to: "",
  sme_only: "",
  bid_security: "any",
  contract_security: "any",
  independent_guarantee: "any",
  advance_percent_min: "",
  bid_security_percent_min: "",
  contract_security_percent_min: "",
  payment_terms_contains: "",
  payment_after_delivery_days_min: "",
  payment_after_delivery_days_max: "",
  payment_days_type: "any",
  participant_requirements_contains: "",
  experience_required: "any",
  license_required: "any",
  additional_participant_requirements: "any",
  advantages_contains: "",
  delivery_address_contains: "",
  security_form_contains: "",
  national_regime: [],
  national_regime_none: false,
  procurement_categories: [],
  sme_participation_modes: [],
  procurement_directions: [],
};

// Реальный баг (2026-12-03, правки пользователя "больше полей для фильтра в
// шаблоне"): раньше форма сохраняла ключевую фразу под filters.phrase, а
// app/services/search_monitoring.py::apply_search_template_filters читает
// filters["q"] — в точности тот же набор ключей, что принимает GET
// /api/tenders. Из-за расхождения имени ключа фраза НИ РАЗУ не применялась
// как фильтр — ни в фоновом мониторинге, ни в "прогнать ключ". Теперь форма
// использует "q", как и основной поиск, плюс добавлены поля, которые бэкенд
// уже умел принимать, но форма их не показывала (статус, НМЦК от/до,
// "только активные"), и новые — ОКПД2 (префикс группы), способ определения
// поставщика и заказчик (ИНН или часть названия) — следующий этап той же
// доработки, после того как выяснилось, что для них вообще не было фильтров
// ни в GET /api/tenders, ни в apply_search_template_filters.
function buildFilters(form) {
  const filters = {};
  const includeTerms = form.include_terms.split("\n").map((x) => x.trim()).filter(Boolean);
  const excludeTerms = form.exclude_terms.split("\n").map((x) => x.trim()).filter(Boolean);
  if (form.q.trim()) filters.q = form.q.trim();
  if (includeTerms.length) filters.include_terms = includeTerms;
  if (excludeTerms.length) filters.exclude_terms = excludeTerms;
  if (form.match_mode) filters.match_mode = form.match_mode;
  const lines = (value) => value.split("\n").map((x) => x.trim()).filter(Boolean);
  if (form.laws.length) filters.laws = form.laws;
  if (form.procedure_types.length) filters.procedure_types = form.procedure_types;
  if (lines(form.regions).length) filters.regions = lines(form.regions);
  if (lines(form.okpd2_codes).length) filters.okpd2_codes = lines(form.okpd2_codes);
  if (lines(form.customer_inns).length) filters.customer_inns = lines(form.customer_inns);
  if (lines(form.delivery_regions).length) filters.delivery_regions = lines(form.delivery_regions);
  if (form.submission_deadline_days !== "") filters.submission_deadline_days = Number(form.submission_deadline_days);
  if (form.sme_only !== "") filters.sme_only = form.sme_only === "true";
  if (form.bid_security !== "any") filters.bid_security = form.bid_security;
  if (form.contract_security !== "any") filters.contract_security = form.contract_security;
  if (form.independent_guarantee !== "any") filters.independent_guarantee = form.independent_guarantee;
  if (form.advance_percent_min !== "") filters.advance_percent_min = Number(form.advance_percent_min);
  if (form.bid_security_percent_min !== "") filters.bid_security_percent_min = Number(form.bid_security_percent_min);
  if (form.contract_security_percent_min !== "") filters.contract_security_percent_min = Number(form.contract_security_percent_min);
  if (form.payment_terms_contains.trim()) filters.payment_terms_contains = form.payment_terms_contains.trim();
  if (form.payment_after_delivery_days_min !== "") filters.payment_after_delivery_days_min = Number(form.payment_after_delivery_days_min);
  if (form.payment_after_delivery_days_max !== "") filters.payment_after_delivery_days_max = Number(form.payment_after_delivery_days_max);
  if (form.payment_days_type !== "any") filters.payment_days_type = form.payment_days_type;
  if (form.participant_requirements_contains.trim()) filters.participant_requirements_contains = form.participant_requirements_contains.trim();
  if (form.experience_required !== "any") filters.experience_required = form.experience_required === "yes";
  if (form.license_required !== "any") filters.license_required = form.license_required === "yes";
  if (form.additional_participant_requirements !== "any") filters.additional_participant_requirements = form.additional_participant_requirements === "yes";
  if (form.advantages_contains.trim()) filters.advantages_contains = form.advantages_contains.trim();
  if (form.delivery_address_contains.trim()) filters.delivery_address_contains = form.delivery_address_contains.trim();
  if (form.security_form_contains.trim()) filters.security_form_contains = form.security_form_contains.trim();
  if (form.submission_deadline_from) filters.submission_deadline_from = form.submission_deadline_from;
  if (form.submission_deadline_to) filters.submission_deadline_to = form.submission_deadline_to;
  if (form.national_regime.length) filters.national_regime = form.national_regime;
  if (form.national_regime_none) filters.national_regime_none = true;
  if (form.sme_participation_modes.length) filters.sme_participation_modes = form.sme_participation_modes;
  if (form.procurement_directions.length) filters.procurement_directions = form.procurement_directions;
  if (form.procurement_categories.length) filters.procurement_categories = form.procurement_categories;
  if (form.law) filters.law = form.law;
  if (form.region.trim()) filters.region = form.region.trim();
  if (form.status) filters.status = form.status;
  if (form.min_nmck !== "") filters.min_nmck = Number(form.min_nmck);
  if (form.max_nmck !== "") filters.max_nmck = Number(form.max_nmck);
  if (form.okpd2.trim()) filters.okpd2 = form.okpd2.trim();
  if (form.procedure_type) filters.procedure_type = form.procedure_type;
  if (form.customer.trim()) filters.customer = form.customer.trim();
  if (form.active_only) filters.active_only = true;
  return filters;
}

function describeFilters(filters) {
  if (!filters) return "";
  const parts = [];
  parts.push(filters.laws?.length ? filters.laws.join(", ") : filters.law || "Любой закон");
  if (filters.region) parts.push(filters.region);
  if (filters.status) parts.push(STATUSES.find((s) => s.value === filters.status)?.label || filters.status);
  if (filters.min_nmck != null) parts.push(`от ${filters.min_nmck.toLocaleString("ru-RU")} ₽`);
  if (filters.max_nmck != null) parts.push(`до ${filters.max_nmck.toLocaleString("ru-RU")} ₽`);
  if (filters.okpd2) parts.push(`ОКПД2 ${filters.okpd2}*`);
  if (filters.procedure_type) {
    parts.push(PROCEDURE_TYPES.find((p) => p.value === filters.procedure_type)?.label || filters.procedure_type);
  }
  if (filters.customer) parts.push(`заказчик: ${filters.customer}`);
  if (filters.procedure_types?.length) parts.push(filters.procedure_types.join(", "));
  if (filters.customer_inns?.length) parts.push(`ИНН: ${filters.customer_inns.join(", ")}`);
  if (filters.delivery_regions?.length) parts.push(`поставка: ${filters.delivery_regions.join(", ")}`);
  if (filters.advance_percent_min != null) parts.push(`аванс от ${filters.advance_percent_min}%`);
  if (filters.bid_security_percent_min != null) parts.push(`обеспечение заявки от ${filters.bid_security_percent_min}%`);
  if (filters.contract_security_percent_min != null) parts.push(`обеспечение контракта от ${filters.contract_security_percent_min}%`);
  if (filters.payment_terms_contains) parts.push(`оплата: ${filters.payment_terms_contains}`);
  if (filters.payment_after_delivery_days_min != null) parts.push(`оплата после поставки от ${filters.payment_after_delivery_days_min} дн.`);
  if (filters.payment_after_delivery_days_max != null) parts.push(`оплата после поставки до ${filters.payment_after_delivery_days_max} дн.`);
  if (filters.payment_days_type === "working") parts.push("срок оплаты в рабочих днях");
  if (filters.payment_days_type === "calendar") parts.push("срок оплаты в календарных днях");
  if (filters.participant_requirements_contains) parts.push(`требования: ${filters.participant_requirements_contains}`);
  if (filters.experience_required === true) parts.push("требуется опыт");
  if (filters.experience_required === false) parts.push("опыт не требуется");
  if (filters.license_required === true) parts.push("требуется лицензия/допуск");
  if (filters.license_required === false) parts.push("лицензия/допуск не требуются");
  if (filters.additional_participant_requirements === true) parts.push("есть дополнительные требования к участнику");
  if (filters.additional_participant_requirements === false) parts.push("дополнительные требования не установлены");
  if (filters.advantages_contains) parts.push(`преимущества: ${filters.advantages_contains}`);
  if (filters.delivery_address_contains) parts.push(`место поставки: ${filters.delivery_address_contains}`);
  if (filters.security_form_contains) parts.push(`форма обеспечения: ${filters.security_form_contains}`);
  if (filters.national_regime?.length) parts.push(`национальный режим: ${filters.national_regime.join(", ")}`);
  if (filters.national_regime_none) parts.push("без национальных ограничений");
  if (filters.sme_participation_modes?.length) parts.push(`условия СМП: ${filters.sme_participation_modes.join(", ")}`);
  if (filters.procurement_directions?.length) parts.push(`направление: ${filters.procurement_directions.join(", ")}`);
  if (filters.procurement_categories?.length) parts.push(`категория: ${filters.procurement_categories.map((x) => ({ goods: "товар", work: "работа", service: "услуга" }[x] || x)).join(", ")}`);
  if (filters.submission_deadline_days != null) parts.push(`срок подачи: ${filters.submission_deadline_days} дн.`);
  if (filters.independent_guarantee) parts.push(`независимая гарантия: ${filters.independent_guarantee}`);
  if (filters.active_only) parts.push("только активные");
  return parts.join(" · ");
}

export default function SearchTemplatesPage() {
  const [templates, setTemplates] = useState([]);
  const [usingMock, setUsingMock] = useState(false);
  const [form, setForm] = useState(EMPTY_FORM);
  const [error, setError] = useState(null);
  const [editingId, setEditingId] = useState(null);
  const [dictionaries, setDictionaries] = useState({ regions: [], okpd2: [] });

  const load = () => {
    api
      .listSearchTemplates()
      .then((res) => {
        setTemplates(res);
        setUsingMock(false);
      })
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) throw err; // уйдём на /login через AuthContext
        setTemplates(MOCK_SEARCH_TEMPLATES);
        setUsingMock(true);
      });
  };

  useEffect(load, []);
  useEffect(() => {
    const allowed = new Set(procedureTypesForLaws(form.laws).map((item) => item.value));
    setForm((previous) => {
      const nextTypes = previous.procedure_types.filter((value) => allowed.has(value));
      return nextTypes.length === previous.procedure_types.length
        ? previous
        : { ...previous, procedure_types: nextTypes };
    });
  }, [form.laws]);
  useEffect(() => {
    api.getSearchDictionaries().then(setDictionaries).catch(() => {});
  }, []);

  const addLine = (key, value) => {
    setForm((prev) => {
      const current = prev[key].split("\n").map((item) => item.trim()).filter(Boolean);
      if (current.includes(value)) return prev;
      return { ...prev, [key]: [...current, value].join("\n") };
    });
  };

  const set = (key) => (e) => {
    const value = e.target.type === "checkbox" ? e.target.checked : e.target.value;
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError(null);
    const firstTerm = form.q.trim() || form.include_terms.split("\n").map((x) => x.trim()).find(Boolean);
    const filters = buildFilters(form);
    if (!Object.keys(filters).length) {
      setError("Добавьте хотя бы одно условие поиска");
      return;
    }
    // Профиль может состоять только из структурированных условий — текстовый
    // запрос не обязателен. Если ключевых слов нет, используем краткое
    // описание фильтров в качестве названия профиля.
    const profileName = firstTerm || describeFilters(filters).slice(0, 80) || "Фильтр закупок";
    const payload = { name: profileName, filters };

    if (usingMock) {
      setTemplates((prev) => [
        {
          id: String(Date.now()),
          name: payload.name,
          filters: payload.filters,
          is_monitoring_active: true,
          last_run_at: null,
          last_found_count: 0,
          created_at: new Date().toISOString(),
        },
        ...prev,
      ]);
    } else {
      try {
        if (editingId) {
          await api.updateSearchTemplate(editingId, payload);
        } else {
          await api.createSearchTemplate(payload);
        }
        setEditingId(null);
        load();
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Не удалось сохранить шаблон");
        return;
      }
    }
    setForm(EMPTY_FORM);
    setEditingId(null);
  };

  const handleEdit = (template) => {
    const filters = template.filters || {};
    setEditingId(template.id);
    setForm({
      ...EMPTY_FORM,
      q: filters.q || filters.phrase || "",
      include_terms: (filters.include_terms || filters.keywords || []).join("\n"),
      exclude_terms: (filters.exclude_terms || filters.excluded_terms || []).join("\n"),
      match_mode: filters.match_mode || "any",
      law: filters.law || "",
      region: filters.region || "",
      laws: filters.laws || (filters.law ? [filters.law] : ["44-ФЗ", "223-ФЗ", "615-ПП", "коммерческая", "малая закупка", "план-график", "торги по продаже"]),
      procedure_types: filters.procedure_types || (filters.procedure_type ? [filters.procedure_type] : []),
      regions: (filters.regions || (filters.region ? [filters.region] : [])).join("\n"),
      okpd2_codes: (filters.okpd2_codes || (filters.okpd2 ? [filters.okpd2] : [])).join("\n"),
      customer_inns: (filters.customer_inns || []).join("\n"),
      delivery_regions: (filters.delivery_regions || []).join("\n"),
      submission_deadline_days: filters.submission_deadline_days ?? "",
      submission_deadline_from: filters.submission_deadline_from || "",
      submission_deadline_to: filters.submission_deadline_to || "",
      sme_only: filters.sme_only == null ? "" : String(filters.sme_only),
      bid_security: filters.bid_security || "any",
      contract_security: filters.contract_security || "any",
      independent_guarantee: filters.independent_guarantee || "any",
      advance_percent_min: filters.advance_percent_min ?? "",
      bid_security_percent_min: filters.bid_security_percent_min ?? "",
      contract_security_percent_min: filters.contract_security_percent_min ?? "",
      payment_terms_contains: filters.payment_terms_contains || "",
      payment_after_delivery_days_min: filters.payment_after_delivery_days_min ?? "",
      payment_after_delivery_days_max: filters.payment_after_delivery_days_max ?? "",
      payment_days_type: filters.payment_days_type || "any",
      participant_requirements_contains: filters.participant_requirements_contains || "",
      experience_required: filters.experience_required === true ? "yes" : filters.experience_required === false ? "no" : "any",
      license_required: filters.license_required === true ? "yes" : filters.license_required === false ? "no" : "any",
      additional_participant_requirements: filters.additional_participant_requirements === true ? "yes" : filters.additional_participant_requirements === false ? "no" : "any",
      advantages_contains: filters.advantages_contains || "",
      delivery_address_contains: filters.delivery_address_contains || "",
      security_form_contains: filters.security_form_contains || "",
      national_regime: filters.national_regime || [],
      national_regime_none: Boolean(filters.national_regime_none),
      procurement_categories: filters.procurement_categories || [],
      sme_participation_modes: filters.sme_participation_modes || [],
      procurement_directions: filters.procurement_directions || [],
      status: filters.status || "",
      min_nmck: filters.min_nmck ?? "",
      max_nmck: filters.max_nmck ?? "",
      okpd2: filters.okpd2 || "",
      procedure_type: filters.procedure_type || "",
      customer: filters.customer || "",
      active_only: Boolean(filters.active_only),
    });
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const handleDelete = async (id) => {
    if (usingMock) {
      setTemplates((prev) => prev.filter((t) => t.id !== id));
    } else {
      await api.deleteSearchTemplate(id);
      load();
    }
  };

  return (
    <div className="page">
      <div className="page__header">
        <h1>Сохранённые ключи</h1>
        {usingMock && (
          <span className="page__hint">Бэкенд недоступен — показаны тестовые данные</span>
        )}
      </div>
      <p className="page__description">
        Мониторинг по условиям поиска: новые тендеры, подходящие под все заданные ниже
        условия, появляются в уведомлениях автоматически (планировщик проверяет шаблоны
        каждые 15 минут). Чем больше полей заполнено — тем точнее совпадения.
      </p>

      <form className="saved-key-form saved-key-form--grid" onSubmit={handleSubmit}>
        <input
          type="text"
          placeholder="Основная фраза (совместимость со старыми ключами)"
          value={form.q}
          onChange={set("q")}
        />
        <textarea
          placeholder={"Ключевые слова и фразы — по одному на строку\nнапример: насос\nнасосное оборудование\nмодель ABC-100"}
          value={form.include_terms}
          onChange={set("include_terms")}
          rows={3}
        />
        <textarea
          placeholder={"Исключающие слова — по одному на строку\nнапример: аренда\nб/у"}
          value={form.exclude_terms}
          onChange={set("exclude_terms")}
          rows={2}
        />
        <select value={form.match_mode} onChange={set("match_mode")}>
          <option value="any">Совпадает любое ключевое слово</option>
          <option value="all">Совпадают все ключевые слова</option>
          <option value="phrase">Точная фраза</option>
        </select>
        <div className="saved-key-form__field">
          <span>Тип закупки / закон</span>
          {["44-ФЗ", "223-ФЗ", "615-ПП", "коммерческая", "малая закупка", "план-график", "торги по продаже"].map((law) => (
            <label key={law} className="saved-key-form__checkbox">
              <input
                type="checkbox"
                checked={form.laws.includes(law)}
                onChange={(e) => setForm((prev) => ({
                  ...prev,
                  laws: e.target.checked ? [...prev.laws, law] : prev.laws.filter((v) => v !== law),
                }))}
              />
              {{ "план-график": "План-график", "торги по продаже": "Торги по продаже" }[law] || law}
            </label>
          ))}
        </div>
        <div className="saved-key-form__field">
          <span>Регионы заказчика — по одному на строку</span>
          <textarea placeholder="Введите или выберите регион из подсказок" value={form.regions} onChange={set("regions")} rows={2} />
          <small>Подсказки берутся из регионов уже загруженных закупок.</small>
          <div className="saved-key-form__suggestions">
            {dictionaries.regions.slice(0, 20).map((region) => (
              <button type="button" key={region} onClick={() => addLine("regions", region)}>{region}</button>
            ))}
          </div>
        </div>
        <select value={form.status} onChange={set("status")}>
          {STATUSES.map((s) => (
            <option key={s.value} value={s.value}>
              {s.label}
            </option>
          ))}
        </select>
        <input type="number" placeholder="НМЦК от" value={form.min_nmck} onChange={set("min_nmck")} />
        <input type="number" placeholder="НМЦК до" value={form.max_nmck} onChange={set("max_nmck")} />
        <div className="saved-key-form__field">
          <span>ОКПД2 — код или префикс группы</span>
          <textarea placeholder="Коды по одному на строку" value={form.okpd2_codes} onChange={set("okpd2_codes")} rows={2} />
          <small>Справочные подсказки из позиций загруженных закупок; доступен и ручной ввод.</small>
          <div className="saved-key-form__suggestions">
            {dictionaries.okpd2.slice(0, 24).map((item) => (
              <button type="button" key={item.code} title={item.example || item.code} onClick={() => addLine("okpd2_codes", item.code)}>{item.code}</button>
            ))}
          </div>
        </div>
        <textarea placeholder={"ИНН заказчиков — по одному на строку"} value={form.customer_inns} onChange={set("customer_inns")} rows={2} />
        <div className="saved-key-form__field">
          <span>Регионы поставки — по одному на строку</span>
          <textarea placeholder="Введите или выберите регион из подсказок" value={form.delivery_regions} onChange={set("delivery_regions")} rows={2} />
          <div className="saved-key-form__suggestions">
            {dictionaries.regions.slice(0, 20).map((region) => (
              <button type="button" key={region} onClick={() => addLine("delivery_regions", region)}>{region}</button>
            ))}
          </div>
        </div>
        <div className="saved-key-form__field">
          <span>Способ закупки</span>
          {procedureTypesForLaws(form.laws).filter((p) => p.value).map((p) => (
            <label key={p.value} className="saved-key-form__checkbox">
              <input
                type="checkbox"
                checked={form.procedure_types.includes(p.value)}
                onChange={(e) => setForm((prev) => ({
                  ...prev,
                  procedure_types: e.target.checked
                    ? [...prev.procedure_types, p.value]
                    : prev.procedure_types.filter((value) => value !== p.value),
                }))}
              />
              {p.label}
            </label>
          ))}
        </div>
        <input
          type="text"
          placeholder="Заказчик — ИНН или часть названия"
          value={form.customer}
          onChange={set("customer")}
        />
        <div className="saved-key-form__field">
          <span>Произвольный срок окончания подачи</span>
          <input type="date" value={form.submission_deadline_from} onChange={set("submission_deadline_from")} />
          <input type="date" value={form.submission_deadline_to} onChange={set("submission_deadline_to")} />
        </div>
        <select value={form.submission_deadline_days} onChange={set("submission_deadline_days")}>
          <option value="">Любой срок подачи</option>
          <option value="0">Сегодня</option>
          <option value="1">Завтра</option>
          <option value="3">В течение 3 дней</option>
          <option value="7">В течение 7 дней</option>
          <option value="14">В течение 14 дней</option>
        </select>
        <select value={form.sme_only} onChange={set("sme_only")}>
          <option value="">СМП — не учитывать</option>
          <option value="true">Только для СМП</option>
          <option value="false">Не только для СМП</option>
        </select>
        <select value={form.bid_security} onChange={set("bid_security")}>
          <option value="any">Обеспечение заявки — не учитывать</option>
          <option value="has">Обеспечение заявки — есть</option>
          <option value="none">Обеспечение заявки — нет</option>
        </select>
        <select value={form.contract_security} onChange={set("contract_security")}>
          <option value="any">Обеспечение контракта — не учитывать</option>
          <option value="has">Обеспечение контракта — есть</option>
          <option value="none">Обеспечение контракта — нет</option>
        </select>
        <select value={form.independent_guarantee} onChange={set("independent_guarantee")}>
          <option value="any">Независимая гарантия — не учитывать</option>
          <option value="has">Независимая гарантия — требуется</option>
          <option value="none">Независимая гарантия — не требуется</option>
        </select>
        <input type="number" min="0" max="100" step="0.1" placeholder="Обеспечение заявки от (%)" value={form.bid_security_percent_min} onChange={set("bid_security_percent_min")} />
        <input type="number" min="0" max="100" step="0.1" placeholder="Обеспечение контракта от (%)" value={form.contract_security_percent_min} onChange={set("contract_security_percent_min")} />
        <div className="saved-key-form__field">
          <span>Условия участия субъектов МСП</span>
          {[
            ["exclusive", "Только для СМП"],
            ["required_involvement", "Требуется привлечение СМП"],
            ["unrestricted", "Не ограничено участием только СМП"],
          ].map(([value, label]) => (
            <label key={value} className="saved-key-form__checkbox">
              <input
                type="checkbox"
                checked={form.sme_participation_modes.includes(value)}
                onChange={(e) => setForm((prev) => ({
                  ...prev,
                  sme_participation_modes: e.target.checked
                    ? [...prev.sme_participation_modes, value]
                    : prev.sme_participation_modes.filter((item) => item !== value),
                }))}
              />
              {label}
            </label>
          ))}
        </div>
        <div className="saved-key-form__field">
          <span>Направление закупки</span>
          {[
            ["equipment", "Поставка оборудования"],
            ["materials", "Поставка материалов"],
            ["construction", "Строительно-монтажные работы"],
            ["services", "Оказание услуг"],
          ].map(([value, label]) => (
            <label key={value} className="saved-key-form__checkbox">
              <input
                type="checkbox"
                checked={form.procurement_directions.includes(value)}
                onChange={(e) => setForm((prev) => ({
                  ...prev,
                  procurement_directions: e.target.checked
                    ? [...prev.procurement_directions, value]
                    : prev.procurement_directions.filter((item) => item !== value),
                }))}
              />
              {label}
            </label>
          ))}
        </div>
        <label className="saved-key-form__field">
          <span>Категория предмета закупки</span>
          <select
            multiple
            value={form.procurement_categories}
            onChange={(e) => setForm((prev) => ({
              ...prev,
              procurement_categories: Array.from(e.target.selectedOptions, (option) => option.value),
            }))}
          >
            <option value="goods">Товар</option>
            <option value="work">Работа</option>
            <option value="service">Услуга</option>
          </select>
          <small>Выбирайте несколько категорий с Ctrl/Command. Неопределённые по тексту позиции не считаются совпадением.</small>
        </label>
        <div className="saved-key-form__field">
          <span>Срок оплаты после поставки, дней</span>
          <input type="number" min="0" max="3650" placeholder="От" value={form.payment_after_delivery_days_min} onChange={set("payment_after_delivery_days_min")} />
          <input type="number" min="0" max="3650" placeholder="До" value={form.payment_after_delivery_days_max} onChange={set("payment_after_delivery_days_max")} />
          <select value={form.payment_days_type} onChange={set("payment_days_type")}>
            <option value="any">Тип дней — не учитывать</option>
            <option value="working">Рабочие дни</option>
            <option value="calendar">Календарные дни</option>
          </select>
        </div>
        <input type="text" placeholder="Условия оплаты содержат…" value={form.payment_terms_contains} onChange={set("payment_terms_contains")} />
        <input type="text" placeholder="Требования к участникам содержат…" value={form.participant_requirements_contains} onChange={set("participant_requirements_contains")} />
        <div className="saved-key-form__field">
          <span>Специальные требования к участнику</span>
          <select value={form.experience_required} onChange={set("experience_required")}>
            <option value="any">Опыт исполнения аналогичных договоров — не учитывать</option>
            <option value="yes">Требуется подтверждённый опыт</option>
            <option value="no">Опыт не требуется (подтверждено)</option>
          </select>
          <select value={form.license_required} onChange={set("license_required")}>
            <option value="any">Лицензии / допуски СРО — не учитывать</option>
            <option value="yes">Требуются лицензии или допуски</option>
            <option value="no">Лицензия/допуск не требуются (подтверждено)</option>
          </select>
          <select value={form.additional_participant_requirements} onChange={set("additional_participant_requirements")}>
            <option value="any">Дополнительные требования — не учитывать</option>
            <option value="yes">Есть дополнительные требования</option>
            <option value="no">Дополнительные требования не установлены</option>
          </select>
          <small>Учитываются только требования, подтверждённые в структурированных данных или AI-анализе. Неопределённые сведения не считаются совпадением.</small>
        </div>
        <input type="text" placeholder="Преимущества содержат…" value={form.advantages_contains} onChange={set("advantages_contains")} />
        <input type="text" placeholder="Место поставки содержит…" value={form.delivery_address_contains} onChange={set("delivery_address_contains")} />
        <input type="text" placeholder="Форма обеспечения содержит…" value={form.security_form_contains} onChange={set("security_form_contains")} />
        <label className="saved-key-form__field">
          <span>Аванс от (%)</span>
          <input type="number" min="0" max="100" step="0.1" placeholder="Минимальный аванс" value={form.advance_percent_min} onChange={set("advance_percent_min")} />
          <small>Закупки с отсутствующими сведениями об авансе не считаются закупками с нулевым авансом.</small>
        </label>
        <small>При фильтрах обеспечения отсутствие сведений в источнике означает «неизвестно» и не попадает в варианты «Есть» или «Нет».</small>
        <div className="saved-key-form__field">
          <span>Национальный режим</span>
          {[
            ["prohibition", "Запрет"],
            ["restriction", "Ограничение"],
            ["preference", "Преимущество"],
            ["exception", "Исключение"],
          ].map(([value, label]) => (
            <label key={value} className="saved-key-form__checkbox">
              <input
                type="checkbox"
                checked={form.national_regime.includes(value)}
                onChange={(e) => setForm((prev) => ({
                  ...prev,
                  national_regime_none: false,
                  national_regime: e.target.checked
                    ? [...prev.national_regime, value]
                    : prev.national_regime.filter((item) => item !== value),
                }))}
              />
              {label}
            </label>
          ))}
          <label className="saved-key-form__checkbox">
            <input
              type="checkbox"
              checked={form.national_regime_none}
              onChange={(e) => setForm((prev) => ({
                ...prev,
                national_regime_none: e.target.checked,
                national_regime: e.target.checked ? [] : prev.national_regime,
              }))}
            />
            Без национальных ограничений (только если это подтверждено)
          </label>
        </div>
        <label className="saved-key-form__checkbox">
          <input type="checkbox" checked={form.active_only} onChange={set("active_only")} />
          Только активные
        </label>
        <button type="submit">{editingId ? "Сохранить изменения" : "Добавить ключ"}</button>
        {editingId && <button type="button" onClick={() => { setEditingId(null); setForm(EMPTY_FORM); }}>Отменить редактирование</button>}
      </form>

      {error && <div className="page__hint">{error}</div>}

      <div className="saved-keys-list">
        {templates.map((t) => (
          <div key={t.id} className="saved-key-card">
            <div>
              <div className="saved-key-card__phrase">{t.name}</div>
              <div className="saved-key-card__meta">
                {describeFilters(t.filters)}
                {" · "}
                {t.is_monitoring_active ? "мониторинг активен" : "приостановлен"}
              </div>
            </div>
            <div className="saved-key-card__actions">
              {!usingMock && (
                <button type="button" onClick={() => handleEdit(t)}>Изменить</button>
              )}
              {!usingMock && (
                <button
                  type="button"
                  onClick={async () => {
                    await api.updateSearchTemplate(t.id, { is_monitoring_active: !t.is_monitoring_active });
                    load();
                  }}
                >
                  {t.is_monitoring_active ? "Приостановить" : "Возобновить"}
                </button>
              )}
              <button className="saved-key-card__delete" onClick={() => handleDelete(t.id)} type="button">
                Удалить
              </button>
            </div>
          </div>
        ))}
        {!templates.length && <div className="empty-state">Пока нет сохранённых ключей.</div>}
      </div>
    </div>
  );
}
