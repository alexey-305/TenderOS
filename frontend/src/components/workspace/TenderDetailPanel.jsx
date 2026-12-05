import { useEffect, useState } from "react";
import { api, ApiError } from "../../api/client.js";
import { STATUS_LABELS } from "../WorkboardColumn.jsx";
import LabelChips from "../LabelChips.jsx";
import { formatMoney, formatDate, formatDateTime, daysLeftLabel } from "../../utils/format.js";
import CustomerAnalytics from "./CustomerAnalytics.jsx";

const CONDITION_EVIDENCE_LABELS = {
  advance_percent: "Размер аванса",
  advance_condition: "Условия авансирования",
  payment_terms: "Условия оплаты",
  payment_after_delivery_days: "Срок оплаты после поставки",
  payment_days_type: "Тип срока оплаты",
  experience_required: "Требование об опыте",
  license_required: "Требование о лицензии или допуске",
  additional_participant_requirements: "Дополнительные требования к участнику",
  participant_requirements: "Требования к участникам",
  sme_only: "Ограничение по СМП",
  sme_participation_mode: "Режим участия СМП",
};

// Правая колонка — ровно половина ширины экрана (workspace__detail в
// styles.css), карточка закупки, вдохновлённая Тендерпланом, но не копия
// 1:1 — порядок блоков построен по значимости информации сверху вниз, и
// (по просьбе пользователя — промт на основе DeepSeek) зависит от того,
// 44-ФЗ закупка или нет: тип берём из уже надёжного поля `tender.law`
// (реальный enum TenderLaw из источника — EIS честно его парсит), а не
// по числу цифр в номере извещения, как предлагал исходный промт — это
// менее надёжная эвристика при уже существующем точном поле.
//
// Порядок блоков:
//  44-ФЗ: ключевые факты → заказчик/место поставки → лоты → обеспечение →
//         график дат → описание → требования → ПРЕИМУЩЕСТВА (только 44-ФЗ,
//         ч. 3 ст. 30 44-ФЗ — у 223-ФЗ/коммерческих закупок такой льготы
//         нет) → итоги → документы.
//  223-ФЗ / коммерческая: ключевые факты → график дат (для не-44 закупок
//         даты подачи/рассмотрения/итогов важнее самого объекта закупки,
//         так в исходном промте) → заказчик/место поставки → лоты →
//         обеспечение (если есть) → описание → требования → итоги →
//         документы. Блока "Преимущества" нет вообще.
//
// Чего здесь сознательно НЕТ (из полей промта): "Контакты: ФИО", отдельные
// "Место/дата рассмотрения заявок", "протоколы/журнал событий",
// "warnings[]" по битым суммам/датам. В нашей базе таких полей нет — EIS-
// коннектор парсит только то, что реально приходит в XML извещения
// (app/connectors/eis.py: ИНН/КПП/наименование/адрес организации, даты
// подачи и самой процедуры, но не дату/место рассмотрения заявок отдельно,
// не ФИО контактного лица, не протоколы комиссии построчно). Промт
// описывает отдельный пайплайн разбора PDF-извещений через ИИ — это не
// то же самое, что уже работающий EIS-коннектор, и было бы отдельной,
// гораздо более крупной задачей; показывать здесь выдуманные значения
// значило бы нарушить главный принцип проекта "никаких фейков".

// Иконка перед заголовком блока — чисто для читаемости/навигации по длинной
// карточке (тот же стиль, что эмодзи-иконки в сайдбаре), значения не несёт.
const SECTION_ICONS = {
  "Заказчик": "🏢",
  "Контакты": "☎️",
  "Лоты / позиции": "📦",
  "Полный график дат": "🗓️",
  "Описание закупки": "📝",
  "Требования к участникам": "✅",
  "Преимущества и льготы": "🎖️",
  "Итоги определения поставщика": "🏆",
  "Протокол": "📋",
  "Документы": "📎",
  "История изменений": "🕘",
  "Метки": "🏷️",
};

// Производственные календари РФ на 2026–2027 годы (пятидневная неделя):
// Постановления Правительства РФ от 24.09.2025 № 1466 и от 17.09.2026 № 1187.
// Для последующих лет применяются выходные и федеральные праздники; календарь
// специальных переносов необходимо обновлять после ежегодного постановления.
const RU_NON_WORKING_2026 = new Set([
  "2026-01-01","2026-01-02","2026-01-03","2026-01-04","2026-01-05",
  "2026-01-06","2026-01-07","2026-01-08","2026-01-09","2026-01-10","2026-01-11",
  "2026-02-21","2026-02-22","2026-02-23",
  "2026-03-07","2026-03-08","2026-03-09",
  "2026-05-01","2026-05-02","2026-05-03","2026-05-09","2026-05-10","2026-05-11",
  "2026-06-12","2026-06-13","2026-06-14","2026-11-04","2026-12-31",
]);
const RU_NON_WORKING_2027 = new Set([
  "2027-01-01","2027-01-02","2027-01-03","2027-01-04","2027-01-05",
  "2027-01-06","2027-01-07","2027-01-08","2027-01-09","2027-01-10",
  "2027-02-21","2027-02-22","2027-02-23",
  "2027-03-06","2027-03-07","2027-03-08",
  "2027-05-01","2027-05-02","2027-05-03","2027-05-08","2027-05-09","2027-05-10",
  "2027-06-12","2027-06-13","2027-06-14",
  "2027-11-04","2027-11-05","2027-11-06","2027-11-07","2027-12-31",
]);
const RU_WORKING_WEEKEND_2027 = new Set(["2027-02-20"]);

function moscowDateParts(value) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Europe/Moscow", year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts(new Date(value));
  return Object.fromEntries(parts.map((part) => [part.type, part.value]));
}

function dateKey(date) {
  return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, "0")}-${String(date.getUTCDate()).padStart(2, "0")}`;
}

function isRussianWorkingDay(date) {
  const key = dateKey(date);
  if (RU_NON_WORKING_2026.has(key) || RU_NON_WORKING_2027.has(key)) return false;
  if (RU_WORKING_WEEKEND_2027.has(key)) return true;
  if (date.getUTCDay() === 0 || date.getUTCDay() === 6) return false;
  const monthDay = key.slice(5);
  return !["01-01","01-02","01-03","01-04","01-05","01-06","01-07","01-08",
    "02-23","03-08","05-01","05-09","06-12","11-04"].includes(monthDay);
}

function addRussianWorkingDays(startValue, count) {
  const parts = moscowDateParts(startValue);
  const date = new Date(Date.UTC(Number(parts.year), Number(parts.month) - 1, Number(parts.day)));
  let added = 0;
  while (added < count) {
    date.setUTCDate(date.getUTCDate() + 1);
    if (isRussianWorkingDay(date)) added += 1;
  }
  return date;
}

function addCalendarDays(startValue, count) {
  const parts = moscowDateParts(startValue);
  const date = new Date(Date.UTC(Number(parts.year), Number(parts.month) - 1, Number(parts.day)));
  date.setUTCDate(date.getUTCDate() + count);
  return date;
}

function formatDeadlineDate(date) {
  return new Intl.DateTimeFormat("ru-RU", {
    day: "numeric", month: "long", year: "numeric", timeZone: "UTC",
  }).format(date);
}

function contractSigningInfo(tender, protocols) {
  const protocol = protocols
    .filter((item) => item.protocol_type === "final" && item.published_at)
    .sort((a, b) => new Date(b.published_at) - new Date(a.published_at))[0];
  if (!protocol) return null;
  const cancellation = protocols.find((item) =>
    item.protocol_type === "cancellation"
    && item.protocol_number
    && item.protocol_number === protocol.protocol_number
    && (!item.published_at || new Date(item.published_at).getTime() >= new Date(protocol.published_at).getTime())
  );
  if (cancellation) {
    const cancelledAt = cancellation.cancellation_date || cancellation.published_at;
    return { text: `Итоговый протокол отменён${cancelledAt ? ` ${formatDateTime(cancelledAt)}` : ""}${cancellation.cancellation_reason ? `: ${cancellation.cancellation_reason}` : ""}. Срок подписания по отменённому протоколу не рассчитывается.`, dates: [] };
  }

  if (tender.law === "44-ФЗ") {
    const supportedElectronicProcedure = [
      "электронный аукцион",
      "открытый конкурс",
      "запрос котировок",
    ].includes(tender.procedure_type);
    if (!supportedElectronicProcedure) {
      return {
        text: "Статья 51 Закона № 44-ФЗ применяется к электронной процедуре. По указанному способу закупки автоматический расчёт не выполняется: необходимо проверить специальный порядок заключения контракта.",
        dates: [],
      };
    }
    const isQuotation = tender.procedure_type === "запрос котировок";
    const projectDays = isQuotation ? 1 : 2;
    const participantDays = isQuotation ? 1 : 5;
    const customerDays = isQuotation ? 1 : 2;
    const projectDeadline = addRussianWorkingDays(protocol.published_at, projectDays);
    const participantDeadline = addRussianWorkingDays(projectDeadline, participantDays);
    const customerDeadline = addRussianWorkingDays(participantDeadline, customerDays);
    const earliestContractDate = isQuotation
      ? addRussianWorkingDays(protocol.published_at, 2)
      : addCalendarDays(protocol.published_at, 10);
    const finalDeadline = customerDeadline > earliestContractDate ? customerDeadline : earliestContractDate;
    const quotationYear = Number(moscowDateParts(protocol.published_at).year);
    const dates = [
      { label: "Предельная дата размещения проекта заказчиком", date: projectDeadline },
      { label: "Предельная дата действия участника без протокола разногласий", date: participantDeadline },
      { label: "Предельная дата подписания заказчиком без протокола разногласий", date: finalDeadline },
    ];
    let explanation = isQuotation
      ? "Расчёт по электронному запросу котировок: п. 1–3 ч. 6 ст. 50 Закона № 44-ФЗ. Заказчик размещает проект в течение 1 рабочего дня; участник действует в течение следующего 1 рабочего дня; заказчик подписывает в течение следующего 1 рабочего дня, но не ранее истечения 2 рабочих дней после итогового протокола."
      : "Расчёт по электронной процедуре: ч. 1–5 ст. 51 Закона № 44-ФЗ. Заказчик размещает проект не позднее 2 рабочих дней; участник подписывает его либо направляет протокол разногласий в течение 5 рабочих дней; заказчик подписывает контракт либо размещает исправленный проект в течение 2 рабочих дней. Заключение контракта — не ранее чем через 10 календарных дней после итогового протокола.";
    if (isQuotation && quotationYear >= 2027) {
      // С 01.01.2027 п. 4 ч. 6 ст. 50 утрачивает силу (ФЗ № 279-ФЗ):
      // запрет на протокол разногласий больше не действует. Считаем
      // отдельную ветку, если участник использует это право.
      const disagreementDeadline = addRussianWorkingDays(projectDeadline, 1);
      const customerReplyDeadline = addRussianWorkingDays(disagreementDeadline, 2);
      const participantFinalDeadline = addRussianWorkingDays(customerReplyDeadline, 1);
      const customerFinalDeadline = addRussianWorkingDays(participantFinalDeadline, 2);
      const disagreementPathDeadline = customerFinalDeadline > earliestContractDate
        ? customerFinalDeadline
        : earliestContractDate;
      dates.push(
        { label: "Если участник направит протокол разногласий — заказчик отвечает не позднее", date: customerReplyDeadline },
        { label: "После протокола разногласий — участник подписывает не позднее", date: participantFinalDeadline },
        { label: "После протокола разногласий — заказчик подписывает не позднее", date: disagreementPathDeadline },
      );
      explanation += " С 01.01.2027 участник вправе направить протокол разногласий: для этой ветки отдельно рассчитаны сроки ответа заказчика, повторного подписания участником и финального подписания заказчиком (Федеральный закон от 04.08.2026 № 279-ФЗ).";
    } else if (isQuotation) {
      explanation += " До 01.01.2027 протокол разногласий при электронном запросе котировок не допускается.";
    } else {
      const disagreementDeadline = participantDeadline;
      const customerReplyDeadline = addRussianWorkingDays(disagreementDeadline, 2);
      const participantFinalDeadline = addRussianWorkingDays(customerReplyDeadline, 1);
      const customerFinalDeadline = addRussianWorkingDays(participantFinalDeadline, 2);
      const disagreementPathDeadline = customerFinalDeadline > earliestContractDate
        ? customerFinalDeadline
        : earliestContractDate;
      dates.push(
        { label: "Если участник направит протокол разногласий — заказчик отвечает не позднее", date: customerReplyDeadline },
        { label: "После ответа заказчика — участник подписывает не позднее", date: participantFinalDeadline },
        { label: "После ответа участника — заказчик подписывает не позднее", date: disagreementPathDeadline },
      );
    }
    explanation += " Все даты рассчитаны по предельным срокам, исходя из того, что каждая сторона использует весь предоставленный ей законом срок. Фактическое более раннее размещение проекта или подписание сдвигает следующие даты на более ранний срок. Выходные и праздничные дни учтены по производственному календарю РФ на 2026–2027 годы.";
    return { text: explanation, dates };
  }

  if (tender.law === "223-ФЗ") {
    const competitiveProcedure = [
      "электронный аукцион",
      "открытый конкурс",
      "запрос котировок",
      "запрос предложений",
    ].includes(tender.procedure_type);
    if (!competitiveProcedure) {
      return {
        text: "Срок по части 15 статьи 3.2 Закона № 223-ФЗ установлен для конкурентных закупок. По закупке с указанным способом автоматический расчёт не выполняется: необходимо проверить положение о закупке и документацию заказчика.",
        dates: [],
      };
    }
    const earliest = addCalendarDays(protocol.published_at, 10);
    const latest = addCalendarDays(protocol.published_at, 20);
    return {
      text: "Для конкурентной закупки договор заключается не ранее чем через 10 и не позднее чем через 20 дней с даты размещения итогового протокола (ч. 15 ст. 3.2 Закона № 223-ФЗ). Если требуется одобрение органа управления заказчика либо обжалование в ФАС, применяется специальный предельный срок — 5 дней с даты одобрения или решения ФАС. Такие обстоятельства система пока не извлекает автоматически, поэтому расчёт показывает общий срок без этих исключений. Для закупки у единственного поставщика общий срок по ч. 15 ст. 3.2 не применяется.",
      dates: [
        { label: "Не ранее этой даты", date: earliest },
        { label: "Предельная дата заключения договора", date: latest },
      ],
    };
  }
  return null;
}

function highlightDocumentSnippet(snippet, matchedTerm) {
  if (!snippet || !matchedTerm) return snippet;
  const index = snippet.toLocaleLowerCase("ru-RU").indexOf(matchedTerm.toLocaleLowerCase("ru-RU"));
  if (index < 0) return snippet;
  return (
    <>
      {snippet.slice(0, index)}
      <mark>{snippet.slice(index, index + matchedTerm.length)}</mark>
      {snippet.slice(index + matchedTerm.length)}
    </>
  );
}

function highlightDocumentFragment(fragment) {
  if (!fragment?.text) return null;
  const start = Math.max(0, Math.min(fragment.match_start ?? 0, fragment.text.length));
  const end = Math.max(start, Math.min(fragment.match_end ?? start, fragment.text.length));
  return (
    <>
      {fragment.text.slice(0, start)}
      <mark>{fragment.text.slice(start, end)}</mark>
      {fragment.text.slice(end)}
    </>
  );
}

function SectionTitle({ children }) {
  // children иногда приходит не одной строкой, а массивом JSX-узлов (когда в
  // заголовке есть счётчик вида "Лоты / позиции ({count})") — склеиваем в
  // текст перед поиском иконки по началу строки.
  const text = Array.isArray(children) ? children.join("") : String(children);
  const icon = Object.entries(SECTION_ICONS).find(([key]) => text.startsWith(key))?.[1];
  return (
    <div className="detail-section__title">
      {icon && <span className="detail-section__icon">{icon}</span>}
      {children}
    </div>
  );
}

function Row({ label, value }) {
  if (value === null || value === undefined || value === "") return null;
  return (
    <div className="detail-row">
      <span className="detail-row__label">{label}</span>
      <span className="detail-row__value">{value}</span>
    </div>
  );
}

// Честный рендер даты процедуры/итогов (правки пользователя, п.6): раньше
// backend дорисовывал фиктивные 00:00, когда реальный источник (ЕИС) давал
// только дату, без времени — и фронтенд показывал это выдуманное время как
// настоящее. Теперь backend честно отдаёт hasTime (procedure_date_has_time/
// results_date_has_time, см. app/models/tender.py) — когда оно false, время
// НЕ показываем вообще, а вместо него — пояснение, что в извещении его нет.
function formatProcedureDateTime(value, hasTime) {
  if (!value) return "—";
  if (hasTime) return formatDateTime(value);
  return (
    <>
      {formatDate(value)}
      <span className="detail-key-fact__sub">Время согласно извещению</span>
    </>
  );
}

export default function TenderDetailPanel({
  tenderId,
  documentMatches = [],
  relevance = null,
  savedTender,
  enabledQuickStatuses,
  statusColors,
  onQuickStatusChange,
  onLabelsChange,
  onRemove,
}) {
  const [tender, setTender] = useState(null);
  const [documents, setDocuments] = useState([]);
  const [consistencyFindings, setConsistencyFindings] = useState([]);
  const [protocols, setProtocols] = useState([]);
  const [changes, setChanges] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [statusBusy, setStatusBusy] = useState(false);
  const [documentFragments, setDocumentFragments] = useState({});
  const [fragmentLoadingId, setFragmentLoadingId] = useState(null);
  const [fragmentError, setFragmentError] = useState(null);

  useEffect(() => {
    if (!tenderId) {
      setTender(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    setDocumentFragments({});
    setFragmentError(null);
    Promise.all([
      api.getTender(tenderId),
      api.listTenderDocuments(tenderId).catch(() => []),
      api.listTenderConsistency(tenderId).catch(() => []),
      api.listTenderProtocols(tenderId).catch(() => []),
      api.listTenderChanges(tenderId).catch(() => []),
    ])
      .then(([t, docs, consistencyRows, protocolRows, changeRows]) => {
        if (cancelled) return;
        setTender(t);
        setDocuments(docs);
        setConsistencyFindings(consistencyRows);
        setProtocols(protocolRows);
        setChanges(changeRows);
      })
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) return;
        if (!cancelled) setError("Не удалось загрузить карточку закупки");
      })
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [tenderId]);

  const openDocumentFragment = async (match) => {
    const key = String(match.document_id);
    if (documentFragments[key]) {
      setDocumentFragments((current) => {
        const next = { ...current };
        delete next[key];
        return next;
      });
      return;
    }
    setFragmentLoadingId(key);
    setFragmentError(null);
    try {
      const fragment = await api.getTenderDocumentFragment(
        tenderId, match.document_id, match.match_offset, match.match_length
      );
      setDocumentFragments((current) => ({ ...current, [key]: fragment }));
    } catch (err) {
      setFragmentError(err?.message || "Не удалось открыть фрагмент документа");
    } finally {
      setFragmentLoadingId(null);
    }
  };

  const toggleFavorite = async () => {
    if (!tender) return;
    const next = !tender.is_favorite;
    setTender({ ...tender, is_favorite: next });
    try {
      await api.updateTender(tender.id, { is_favorite: next });
    } catch {
      setTender({ ...tender, is_favorite: !next });
    }
  };

  // Текущий статус тендера: статус его записи на рабочей доске, если уже
  // добавлен, иначе "" — пункт "не на доске" в выпадающем списке.
  const currentStatus = savedTender?.status || "";

  // Набор статусов в выпадающем списке настраивается в "Настройках"
  // (enabledQuickStatuses), но текущий статус показываем всегда, даже если
  // его потом выключили в настройках — иначе состояние тендера станет не
  // видно и не выставляемо обратно через этот список.
  const statusOptions = Array.from(new Set([...(enabledQuickStatuses || []), ...(currentStatus ? [currentStatus] : [])]));

  const handleStatusChange = async (e) => {
    const value = e.target.value;
    setStatusBusy(true);
    try {
      if (value === "") {
        if (savedTender) await onRemove(savedTender.id);
      } else {
        await onQuickStatusChange(tender.id, value);
      }
    } finally {
      setStatusBusy(false);
    }
  };

  if (!tenderId) {
    return (
      <div className="workspace-detail workspace-detail--empty">
        <div className="empty-state">Выберите закупку в списке слева, чтобы увидеть карточку.</div>
      </div>
    );
  }

  if (loading || !tender) {
    return <div className="workspace-detail">{error ? <div className="page__hint">{error}</div> : <div className="empty-state">Загрузка…</div>}</div>;
  }

  // Берём из уже существующего, надёжного поля источника — не гадаем по
  // числу цифр в номере извещения.
  const isFz44 = tender.law === "44-ФЗ";

  return (
    <div className="workspace-detail">
      <div className="detail-layout">
        <div className="detail-main">
          <div className="detail-header">
            {/* Правки пользователя, п.4.1: убрали текстовый бейдж статуса
               ("published" — техническое значение enum, ничего не говорящее
               пользователю без перевода; реальный статус на доске уже виден
               через селектор "Статус на доске" в рельсе справа). Порядок:
               закон → номер извещения → способ определения поставщика —
               способ переехал сюда из блока НМЦК (см. ниже). */}
            <div className="detail-header__badges">
              <span className="badge badge--blue">{tender.law}</span>
              <span className="detail-header__registry">№ {tender.registry_number}</span>
              {tender.procedure_type && <span className="detail-header__procedure-type">{tender.procedure_type}</span>}
            </div>
            <button type="button" className="detail-registry__fav" onClick={toggleFavorite} title="Избранное">
              {tender.is_favorite ? "⭐" : "☆"}
            </button>
          </div>

          <h2 className="detail-title">{tender.title || tender.subject}</h2>

          <div className="detail-key-facts">
            <div className="detail-key-fact detail-key-fact--deadline">
              <div className="detail-key-fact__label">Срок подачи заявок</div>
              <div className="detail-key-fact__value">
                {tender.submission_end_date ? (
                  <>
                    {formatProcedureDateTime(tender.submission_end_date, tender.submission_end_date_has_time)}
                    <span className="detail-key-fact__sub">{daysLeftLabel(tender.submission_end_date, tender.submission_end_date_has_time)}</span>
                  </>
                ) : (
                  "—"
                )}
              </div>
            </div>
            <div className="detail-key-fact">
              <div className="detail-key-fact__label">НМЦК</div>
              <div className="detail-key-fact__value">{formatMoney(tender.nmck, tender.currency)}</div>
            </div>

            {/* Правки пользователя, п.4.2: вместо способа/региона — реальное
               обеспечение. "Указано в документации" — честный заполнитель
               ТОЛЬКО для 223-ФЗ/коммерческих закупок (там обеспечение почти
               всегда есть, но не разбирается структурно); для 44-ФЗ, когда
               тег в источнике реально отсутствует (как в примере пользователя
               — "обеспечение заявки" не нашлось вовсе), честно показываем
               прочерк, а не выдумываем значение. */}
            <div className="detail-key-fact">
              <div className="detail-key-fact__label">Обеспечение заявки</div>
              <div className="detail-key-fact__value">
                {tender.bid_security_required === false
                  ? "Не требуется"
                  : tender.bid_security_amount != null && Number(tender.bid_security_amount) > 0
                    ? formatMoney(tender.bid_security_amount, tender.currency)
                    : tender.bid_security_required === true
                      ? "Требуется, сумма не указана"
                      : !isFz44 ? "Указано в документации" : "—"}
              </div>
            </div>
            <div className="detail-key-fact">
              <div className="detail-key-fact__label">Процент обеспечения заявки</div>
              <div className="detail-key-fact__value">
                {tender.bid_security_percent != null
                  ? `${tender.bid_security_percent}%`
                  : !isFz44 ? "Указано в документации" : "—"}
              </div>
            </div>
            <div className="detail-key-fact">
              <div className="detail-key-fact__label">Обеспечение исполнения контракта</div>
              <div className="detail-key-fact__value">
                {tender.contract_security_required === false
                  ? "Не требуется"
                  : tender.contract_security_amount != null && Number(tender.contract_security_amount) > 0
                    ? formatMoney(tender.contract_security_amount, tender.currency)
                    : tender.contract_security_required === true
                      ? "Требуется, сумма не указана"
                      : !isFz44 ? "Указано в документации" : "—"}
              </div>
            </div>
            <div className="detail-key-fact">
              <div className="detail-key-fact__label">Процент обеспечения контракта</div>
              <div className="detail-key-fact__value">
                {tender.contract_security_percent != null
                  ? `${tender.contract_security_percent}%`
                  : !isFz44 ? "Указано в документации" : "—"}
              </div>
            </div>
            <div className="detail-key-fact">
              <div className="detail-key-fact__label">Независимая гарантия</div>
              <div className="detail-key-fact__value">
                {tender.independent_guarantee_required === true
                  ? "Требуется"
                  : tender.independent_guarantee_required === false
                    ? "Не требуется"
                    : !isFz44 ? "Указано в документации" : "—"}
              </div>
            </div>
            {tender.bid_security_form && (
              <div className="detail-key-fact">
                <div className="detail-key-fact__label">Форма обеспечения заявки</div>
                <div className="detail-key-fact__value">{tender.bid_security_form}</div>
              </div>
            )}
            {tender.contract_security_form && (
              <div className="detail-key-fact">
                <div className="detail-key-fact__label">Форма обеспечения контракта</div>
                <div className="detail-key-fact__value">{tender.contract_security_form}</div>
              </div>
            )}
            <div className="detail-key-fact">
              <div className="detail-key-fact__label">Площадка</div>
              <div className="detail-key-fact__value">
                {tender.platform?.name ? (
                  tender.source_url ? (
                    <a href={tender.source_url} target="_blank" rel="noreferrer">
                      {tender.platform.name}
                    </a>
                  ) : tender.platform.name
                ) : "—"}
              </div>
            </div>
            {tender.source_url && (
              <div className="detail-key-fact">
                <div className="detail-key-fact__label">Ссылка на извещение</div>
                <div className="detail-key-fact__value">
                  <a href={tender.source_url} target="_blank" rel="noreferrer">Открыть извещение</a>
                </div>
              </div>
            )}
          </div>

          {documentMatches.length > 0 && (
            <section className="detail-section detail-document-matches">
              <SectionTitle>Совпадения в документации ({documentMatches.length})</SectionTitle>
              {documentMatches.map((match, index) => (
                <article className="detail-document-match" key={match.document_id || index}>
                  <div className="detail-document-match__heading">
                    {match.file_url ? (
                      <a href={match.file_url} target="_blank" rel="noreferrer">{match.file_name}</a>
                    ) : (
                      <strong>{match.file_name}</strong>
                    )}
                    {match.page_number ? <span>стр. {match.page_number}</span> : null}
                  </div>
                  <div className="detail-document-match__term">
                    Совпадение: <strong>{match.matched_term}</strong>
                    {match.match_type === "wordform" ? " · словоформа" : match.match_type === "synonym" ? " · синоним" : ""}
                  </div>
                  <p>{highlightDocumentSnippet(match.snippet, match.matched_term)}</p>
                  <button
                    type="button"
                    className="detail-document-match__open"
                    onClick={() => openDocumentFragment(match)}
                    disabled={fragmentLoadingId === String(match.document_id)}
                  >
                    {fragmentLoadingId === String(match.document_id)
                      ? "Загрузка фрагмента…"
                      : documentFragments[String(match.document_id)]
                        ? "Скрыть фрагмент"
                        : "Показать точный фрагмент"}
                  </button>
                  {documentFragments[String(match.document_id)] && (
                    <div className="detail-document-fragment">
                      <div className="detail-document-fragment__meta">
                        {documentFragments[String(match.document_id)].page_number
                          ? `Страница ${documentFragments[String(match.document_id)].page_number}`
                          : "Страница не определена"}
                        {" · "}
                        Смещение в тексте: {documentFragments[String(match.document_id)].source_offset}
                      </div>
                      <pre>{highlightDocumentFragment(documentFragments[String(match.document_id)])}</pre>
                      {match.file_url && (
                        <a href={match.file_url} target="_blank" rel="noreferrer">Открыть исходный файл</a>
                      )}
                    </div>
                  )}
                </article>
              ))}
            </section>
          )}
          {fragmentError && <p className="detail-document-fragment__error">{fragmentError}</p>}
          {relevance && (
            <section className="detail-section detail-profile-relevance">
              <SectionTitle>Соответствие поисковому профилю: {relevance.score}%</SectionTitle>
              {relevance.reasons?.length > 0 && (
                <ul>{relevance.reasons.map((reason, index) => <li key={index}>{reason}</li>)}</ul>
              )}
              {relevance.unknown_fields?.length > 0 && (
                <p className="detail-profile-relevance__unknown">
                  Не определено в структурированных данных: {relevance.unknown_fields.join(", ")}.
                  Проверьте соответствующие разделы документации.
                </p>
              )}
            </section>
          )}
          <TenderAIAnalysis tenderId={tender.id} documents={documents} />
          {renderOrderedBlocks(tender, documents, protocols, isFz44, changes)}
        </div>

        <aside className="detail-rail">
          <div className="detail-rail__card">
            <div className="detail-rail__title">Быстрые действия</div>

            <label className="detail-rail__field">
              <span>Статус на доске</span>
              <select
                className="detail-header__status-select"
                value={currentStatus}
                onChange={handleStatusChange}
                disabled={statusBusy}
                style={currentStatus && statusColors?.[currentStatus] ? { borderColor: statusColors[currentStatus] } : undefined}
              >
                <option value="">Не на доске</option>
                {statusOptions.map((s) => (
                  <option key={s} value={s}>
                    {STATUS_LABELS[s]}
                  </option>
                ))}
              </select>
            </label>

            <button type="button" className="detail-rail__action" onClick={toggleFavorite}>
              {tender.is_favorite ? "★ В избранном" : "☆ В избранное"}
            </button>

            {savedTender && (
              <div className="detail-rail__labels">
                <span className="detail-rail__labels-title">Метки</span>
                <LabelChips labels={savedTender.labels} onChange={(labels) => onLabelsChange(savedTender.id, labels)} />
              </div>
            )}

            {/* Пока не реализовано — честно показываем кнопками, но неактивными
               (по просьбе пользователя: "показать все, но неактивные"), чтобы
               было видно, что появится в продукте, без обмана про готовность. */}
            {["Назначить ответственного", "Добавить комментарий", "Создать задачу", "Поделиться"].map((label) => (
              <button key={label} type="button" className="detail-rail__action detail-rail__action--disabled" disabled title="Скоро">
                {label}
                <span className="detail-rail__soon">скоро</span>
              </button>
            ))}
          </div>

          {/* Заглушки: в макете ChatGPT были блоки с данными, которых у нас
             реально нет (аналитика заказчика, тариф, похожие закупки) —
             рисовать выдуманные цифры нечестно, поэтому оставляем честные
             заглушки "скоро", без каких-либо чисел. */}
          <div className="detail-rail__card detail-rail__card--stub">
            <div className="detail-rail__title">Тариф</div>
            <div className="detail-rail__stub-text">Скоро — информация о тарифе появится здесь</div>
          </div>

          <div className="detail-rail__card detail-rail__card--stub">
            <div className="detail-rail__title">Аналитика заказчика</div>
            <div className="detail-rail__stub-text">Скоро — статистика по закупкам этого заказчика</div>
          </div>

          <div className="detail-rail__card detail-rail__card--stub">
            <div className="detail-rail__title">Похожие закупки</div>
            <div className="detail-rail__stub-text">Скоро — подбор похожих закупок</div>
          </div>
        </aside>
      </div>
    </div>
  );
}

// Блоки собраны в словарь и расставляются по одному из двух порядков (см.
// комментарий в начале файла) — так порядок виден одним взглядом в
// _FZ44_ORDER/_OTHER_ORDER, а не угадывается по расположению JSX ниже.
function renderOrderedBlocks(tender, documents, protocols, isFz44, changes = []) {
  const blocks = {
    customer: (tender.customer || tender.delivery_address) && (
      <div className="detail-section" key="customer">
        <SectionTitle>Заказчик</SectionTitle>
        {tender.customer && (
          <>
            <Row label="Наименование" value={tender.customer.full_name || tender.customer.name} />
            <Row label="ИНН / КПП" value={[tender.customer.inn, tender.customer.kpp].filter(Boolean).join(" / ")} />
            <Row label="ОГРН" value={tender.customer.ogrn} />
            <Row label="Регион" value={tender.customer.region} />
            <Row label="Юридический адрес" value={tender.customer.legal_address} />
            <CustomerAnalytics customerId={tender.customer.id} />
          </>
        )}
        <Row label="Место поставки" value={tender.delivery_address} />
      </div>
    ),

    // Подтверждено реальной страницей извещения (секция "Контактная
    // информация" / "Контактное лицо") — это поле самого извещения, а не
    // что-то, что нужно доставать из прикреплённых файлов. Пока у
    // большинства закупок будет пусто (коннектор ЕИС ещё не заполняет —
    // см. комментарий у Tender.contact_person), блок появляется только
    // когда хоть что-то реально есть.
    contacts: (tender.contact_person || tender.contact_phone || tender.contact_email) && (
      <div className="detail-section" key="contacts">
        <SectionTitle>Контакты</SectionTitle>
        <Row label="Контактное лицо" value={tender.contact_person} />
        <Row label="Телефон" value={tender.contact_phone} />
        <Row label="Email" value={tender.contact_email} />
      </div>
    ),

    lots: tender.lots?.length > 0 && (
      <div className="detail-section" key="lots">
        <SectionTitle>Лоты / позиции ({tender.lots.length})</SectionTitle>
        <table className="detail-lots">
          <thead>
            <tr>
              <th>№</th>
              <th>Предмет</th>
              <th>Категория</th>
              <th>ОКПД2</th>
              <th>Кол-во</th>
              <th>НМЦК</th>
            </tr>
          </thead>
          <tbody>
            {tender.lots.map((lot) => (
              <tr key={lot.id}>
                <td>{lot.lot_number}</td>
                <td>
                  <div>{lot.subject}</div>
                  {lot.items?.length > 0 && (
                    <div className="detail-lot-items">
                      {lot.items.map((item, index) => (
                        <div className="detail-lot-items__item" key={item.guid || item.ordinal_number || index}>
                          <span>{item.ordinal_number || index + 1}. {item.name || "Позиция"}</span>
                          {item.okpd2 && <span>ОКПД2: {item.okpd2}</span>}
                          {item.quantity != null && (
                            <span>{item.quantity} {item.unit || ""}</span>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </td>
                <td>{({ goods: "Товар", work: "Работа", service: "Услуга" })[lot.procurement_category] || "Не определено"}</td>
                <td>{lot.okpd2 || "—"}</td>
                <td>{lot.quantity ? `${lot.quantity} ${lot.unit || ""}` : "—"}</td>
                <td>{formatMoney(lot.nmck, tender.currency)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    ),

    // Блок "Обеспечение" убран как отдельная секция (правки пользователя,
    // п.4.2) — обе суммы теперь в ключевых фактах вверху карточки, второй
    // блок с теми же двумя строками был бы дублирующим механизмом показа
    // одних и тех же данных.

    schedule: (
      <div className="detail-section" key="schedule">
        <SectionTitle>Полный график дат</SectionTitle>
        <Row label="Публикация" value={formatDate(tender.publish_date)} />
        <Row label="Начало подачи заявок" value={formatProcedureDateTime(tender.submission_start_date, tender.submission_start_date_has_time)} />
        <Row label="Окончание подачи заявок" value={formatProcedureDateTime(tender.submission_end_date, tender.submission_end_date_has_time)} />
        {/* Правки пользователя, п.6: не дорисовываем 00:00, которого нет в
           источнике — см. formatProcedureDateTime и *_has_time флаги. */}
        <Row
          label="Дата проведения процедуры"
          value={tender.procedure_date
            ? formatProcedureDateTime(tender.procedure_date, tender.procedure_date_has_time)
            : tender.law === "223-ФЗ"
              ? <span className="detail-key-fact__sub">Точная дата будет уточнена по протоколу ЭТП</span>
              : "—"}
        />
        <Row label="Дата подведения итогов" value={formatProcedureDateTime(tender.results_date, tender.results_date_has_time)} />
      </div>
    ),

    description: tender.description && (
      <div className="detail-section" key="description">
        <SectionTitle>Описание закупки</SectionTitle>
        <p className="detail-text">{tender.description}</p>
      </div>
    ),

    requirements: (
      tender.participant_requirements
      || tender.payment_terms
      || tender.advance_percent != null
      || tender.payment_after_delivery_days != null
      || tender.payment_days_type != null
      || tender.sme_only != null
      || tender.sme_participation_mode != null
      || tender.experience_required != null
      || tender.license_required != null
      || tender.additional_participant_requirements != null
    ) && (
      <div className="detail-section" key="requirements">
        <SectionTitle>Условия оплаты и требования к участникам</SectionTitle>
        {tender.payment_terms && <Row label="Условия оплаты" value={tender.payment_terms} />}
        <Row
          label="Срок оплаты после поставки"
          value={tender.payment_after_delivery_days == null
            ? "Не определено"
            : `${tender.payment_after_delivery_days} ${tender.payment_days_type === "working" ? "рабочих дней" : tender.payment_days_type === "calendar" ? "календарных дней" : "дней"}`}
        />
        <Row
          label="Аванс"
          value={tender.advance_percent == null
            ? "Не определено"
            : Number(tender.advance_percent) === 0 ? "Не предусмотрен" : `${tender.advance_percent}%`}
        />
        <Row
          label="Участие СМП"
          value={({ exclusive: "Только для СМП", required_involvement: "Требуется привлечение СМП", unrestricted: "Не ограничено участием только СМП" })[tender.sme_participation_mode]
            || (tender.sme_only === true ? "Только для СМП" : tender.sme_only === false ? "Не ограничено" : "Не определено")}
        />
        <Row
          label="Требование об опыте"
          value={tender.experience_required == null ? "Не определено" : tender.experience_required ? "Обязательно" : "Не требуется"}
        />
        <Row
          label="Требование о лицензии или допуске"
          value={tender.license_required == null ? "Не определено" : tender.license_required ? "Обязательно" : "Не требуется"}
        />
        <Row
          label="Дополнительные требования"
          value={tender.additional_participant_requirements == null ? "Не определено" : tender.additional_participant_requirements ? "Установлены" : "Не установлены"}
        />
        {tender.participant_requirements && (
          <>
            <SectionTitle>Требования к участникам по документации</SectionTitle>
            <p className="detail-text">{tender.participant_requirements}</p>
          </>
        )}
      </div>
    ),

    // Только 44-ФЗ: льгота по ч. 3 ст. 30 44-ФЗ (СМП/СОНО и т.п.) — у
    // 223-ФЗ/коммерческих закупок этого института нет, поэтому блок для
    // них не показывается вовсе, даже если в данных случайно есть текст.
    advantages: isFz44 && tender.advantages && (
      <div className="detail-section" key="advantages">
        <SectionTitle>Преимущества и льготы</SectionTitle>
        <Row label="Условия участия СМП" value={({ exclusive: "Только для СМП", required_involvement: "Требуется привлечение СМП", unrestricted: "Не ограничено участием только СМП" })[tender.sme_participation_mode] || "Не определено"} />
        <Row label="Направление закупки" value={({ equipment: "Поставка оборудования", materials: "Поставка материалов", construction: "Строительно-монтажные работы", services: "Оказание услуг" })[tender.procurement_direction] || "Не определено"} />
        <Row label="Национальный режим" value={tender.national_regime_known == null ? "Не определено" : (tender.national_regime || []).length ? tender.national_regime.join(", ") : "Не установлен"} />
        <Row label="Основание" value={tender.national_regime_basis} />
        <Row label="Национальный режим" value={tender.national_regime_known == null ? "Не определено" : (tender.national_regime || []).length ? tender.national_regime.join(", ") : "Не установлен"} />
        <Row label="Основание" value={tender.national_regime_basis} />
        <p className="detail-text">{tender.advantages}</p>
      </div>
    ),

    results: (tender.winner_organization || tender.final_price || tender.participants_count) && (
      <div className="detail-section" key="results">
        <SectionTitle>Итоги определения поставщика</SectionTitle>
        <Row label="Победитель" value={tender.winner_organization?.name} />
        <Row label="Итоговая цена" value={tender.final_price ? formatMoney(tender.final_price, tender.currency) : null} />
        <Row label="Количество участников" value={tender.participants_count} />
      </div>
    ),

    // Протоколы 44-ФЗ и 223-ФЗ приходят через единый API.
    protocol: (protocols.length > 0 || tender.law === "223-ФЗ") && (
      <div className="detail-section" key="protocol">
        <SectionTitle>Протоколы и результаты ({protocols.length})</SectionTitle>
        {protocols.length === 0 ? (
          <p className="page__hint">
            Пока нет загруженных протоколов. Для 223-ФЗ ЕИС проверяется отдельным ежедневным проходом;
            отсутствие записи здесь не подтверждает отсутствие опубликованного документа.
          </p>
        ) : protocols.map((p) => (
          <div key={p.id} className="detail-protocol">
            {p.source_type_name && (
              <div className="detail-protocol__subtitle">{p.source_type_name}</div>
            )}
            <Row label="Номер протокола" value={p.protocol_number} />
            <Row label="Дата публикации" value={formatDateTime(p.published_at)} />
            <Row label="Тип документа ЕИС" value={p.source_document_type} />
            <Row label="Код формы" value={p.source_type_code} />
            {p.protocol_type === "cancellation" && (
              <>
                <Row label="Дата отмены" value={formatDateTime(p.cancellation_date)} />
                <Row label="Причина отмены" value={p.cancellation_reason || "Не указана в XML"} />
              </>
            )}

            {(p.attachments?.length > 0 || p.file_url) && (
              <div className="detail-protocol__attachments">
                <div className="detail-protocol__subtitle">Файлы протокола</div>
                <ul className="detail-documents">
                  {(p.attachments?.length ? p.attachments : [{ file_name: "Файл протокола", url: p.file_url }]).map((file, i) => (
                    <li key={file.content_uid || file.url || i}>
                      {file.url ? (
                        <a href={file.url} target="_blank" rel="noreferrer">
                          {file.file_name || file.doc_kind_name || "Открыть документ"}
                        </a>
                      ) : (
                        <span>{file.file_name || file.doc_kind_name || "Документ без ссылки"}</span>
                      )}
                      {file.doc_kind_name && <span className="detail-document__version">{file.doc_kind_name}</span>}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {p.lots?.length > 0 && (
              <div className="detail-protocol__subtitle">
                Лоты: {p.lots.map((lot) => lot.subject).filter(Boolean).join("; ")}
              </div>
            )}

            {p.raw_data && (
              <details className="detail-protocol__raw">
                <summary>Полная структура XML и вкладок ЕИС</summary>
                <pre>{JSON.stringify(p.raw_data, null, 2)}</pre>
              </details>
            )}

            {p.commission_members?.length > 0 && (
              <>
                <div className="detail-protocol__subtitle">Состав комиссии</div>
                <ul className="detail-protocol__commission">
                  {p.commission_members.map((m, i) => (
                    <li key={i}>
                      {[m.last_name, m.first_name, m.middle_name].filter(Boolean).join(" ")}
                      {m.role_name ? ` — ${m.role_name}` : ""}
                    </li>
                  ))}
                </ul>
              </>
            )}

            {p.applications?.length > 0 && (
              <>
                <div className="detail-protocol__subtitle">
                  Заявки ({p.applications.length})
                </div>
                <div className="detail-table-wrap">
                  <table className="detail-protocol__applications">
                    <thead>
                      <tr>
                        <th>Рейтинг</th>
                        <th>Лот</th>
                        <th>№ заявки</th>
                        <th>Участник</th>
                        <th>Подана</th>
                        <th>Цена</th>
                        <th>Допуск</th>
                      </tr>
                    </thead>
                    <tbody>
                      {[...p.applications]
                        .sort((a, b) => (a.rating ?? 999) - (b.rating ?? 999))
                        .map((a, i) => {
                          const supplier = a.supplier || {};
                          const supplierInfo = supplier.mainInfo || supplier;
                          const supplierName = supplierInfo.name || supplierInfo.fullName || supplierInfo.shortName;
                          const supplierInn = supplierInfo.inn;
                          const supplierLabel = [
                            supplierName,
                            supplierInn ? `ИНН ${supplierInn}` : null,
                          ].filter(Boolean).join(" · ") || "Не раскрыт в XML ЕИС";
                          const price = a.final_price ?? a.price ?? a.last_price;
                          const admission = a.admitted === true
                            ? "Допущена"
                            : a.admitted === false
                              ? "Отклонена"
                              : (a.accepted_raw || "Не указано");
                          return (
                            <tr
                              key={`${a.app_number || "app"}-${i}`}
                              className={a.is_winner === true || a.rating === 1 ? "detail-protocol__winner-row" : ""}
                            >
                              <td>{a.rating ?? "—"}</td>
                              <td>{a.lot_subject || a.lot_number || "—"}</td>
                              <td>{a.app_number || "—"}</td>
                              <td>{supplierLabel}</td>
                              <td>{formatDateTime(a.app_date)}</td>
                              <td>{price != null ? formatMoney(price, tender.currency) : "—"}</td>
                              <td>{admission}</td>
                            </tr>
                          );
                        })}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </div>
        ))}
      </div>
    ),

    history: changes.length > 0 && (
      <div className="detail-section" key="history">
        <SectionTitle>История изменений ({changes.length})</SectionTitle>
        {changes.map((change) => (
          <div className="detail-change" key={change.id}>
            <time>{formatDateTime(change.detected_at)}</time>
            <strong>{({
              nmck: "НМЦК",
              submission_end_date: "Срок подачи заявок",
              document: "Добавлен документ",
              document_version: "Обновлена версия документа",
              lot_added: "Добавлена позиция",
              protocol: "Обновлён протокол",
              final_price: "Итоговая цена",
              participants_count: "Количество участников",
              winner_organization: "Победитель закупки",
              payment_terms: "Условия оплаты",
              advance_percent: "Аванс",
              independent_guarantee_required: "Независимая гарантия",
            })[change.field_name] || change.field_name}</strong>
            <span>{change.old_value ? `Было: ${change.old_value} → ` : ""}{change.new_value || "Значение изменено"}</span>
          </div>
        ))}
      </div>
    ),

    documents: documents.length > 0 && (
      <div className="detail-section" key="documents">
        <SectionTitle>Документы ({documents.length})</SectionTitle>
        {consistencyFindings.length > 0 && (
          <div className="document-consistency">
            <div className="document-consistency__heading">
              <strong>Противоречия в документации</strong>
              <span>{consistencyFindings.length}</span>
            </div>
            {consistencyFindings.map((finding, index) => (
              <article className="document-consistency__finding" key={finding.code + "-" + index}>
                <strong>{finding.title}</strong>
                <p>{finding.message}</p>
                <div className="document-consistency__sources">
                  {finding.sources.map((source, sourceIndex) => (
                    <div key={source.role + "-" + sourceIndex}>
                      <b>{source.label}</b>
                      <small>{source.document}</small>
                      <blockquote>{source.excerpt}</blockquote>
                    </div>
                  ))}
                </div>
              </article>
            ))}
          </div>
        )}

        <ul className="detail-documents">
          {documents.map((doc) => (
            <li key={doc.id} className={doc.is_current === false ? "detail-document--old" : ""}>
              <a href={doc.file_url} target="_blank" rel="noreferrer">
                {doc.file_name}
              </a>
              <span className="detail-document__version">
                v{doc.version_number || 1}{doc.is_current === false ? " · предыдущая версия" : " · актуальная"}
                {doc.is_indexed ? " · текст извлечён" : doc.processing_error ? " · не обработан" : " · ожидает обработки"}
              </span>
              {doc.processing_error && (
                <span className="detail-document__processing-error" title={doc.processing_error}>
                  {doc.processing_error}
                </span>
              )}
              {Object.keys(doc.conditions_evidence || {}).length > 0 && (
                <details className="detail-document__evidence">
                  <summary>Основания извлечённых условий ({Object.keys(doc.conditions_evidence).length})</summary>
                  <ul>
                    {Object.entries(doc.conditions_evidence).map(([field, excerpt]) => (
                      <li key={field}>
                        <strong>{CONDITION_EVIDENCE_LABELS[field] || field}</strong>
                        <span>{excerpt}</span>
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </li>
          ))}
        </ul>
      </div>
    ),
  };

  const contractInfo = contractSigningInfo(tender, protocols);
  if (contractInfo) {
    blocks.contract_deadline = (
      <div className="detail-section" key="contract_deadline">
        <SectionTitle>Срок подписания контракта</SectionTitle>
        <p className="detail-text">{contractInfo.text}</p>
        {contractInfo.dates.map((item) => (
          <Row key={item.label} label={item.label} value={formatDeadlineDate(item.date)} />
        ))}
      </div>
    );
  }

  const order = isFz44
    ? ["customer", "contacts", "lots", "schedule", "contract_deadline", "description", "requirements", "advantages", "results", "protocol", "history", "documents"]
    : ["schedule", "contract_deadline", "customer", "contacts", "lots", "description", "requirements", "results", "protocol", "history", "documents"];

  return order.map((key) => blocks[key]).filter(Boolean);
}



function TenderAIAnalysis({ tenderId, documents }) {
  const [reports, setReports] = useState([]);
  const [activeReport, setActiveReport] = useState(null);
  const [messages, setMessages] = useState([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [chatBusy, setChatBusy] = useState(false);
  const [error, setError] = useState(null);

  const loadMessages = async (reportId) => {
    if (!reportId) return;
    try {
      setMessages(await api.listAIChatMessages(reportId));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Не удалось загрузить историю чата");
    }
  };

  useEffect(() => {
    let cancelled = false;
    setError(null);
    setReports([]);
    setActiveReport(null);
    setMessages([]);
    api.listAIReports(tenderId).then((rows) => {
      if (cancelled) return;
      setReports(rows);
      if (rows.length) {
        setActiveReport(rows[0]);
        api.listAIChatMessages(rows[0].id).then((items) => {
          if (!cancelled) setMessages(items);
        }).catch(() => {});
      }
    }).catch((err) => {
      if (!cancelled) setError(err instanceof ApiError ? err.message : "Не удалось загрузить AI-отчёты");
    });
    return () => { cancelled = true; };
  }, [tenderId]);

  const generate = async () => {
    setBusy(true);
    setError(null);
    try {
      const report = await api.createAIReport(tenderId);
      setReports((prev) => [report, ...prev]);
      setActiveReport(report);
      setMessages([]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Не удалось сформировать AI-анализ");
    } finally {
      setBusy(false);
    }
  };

  const ask = async (event) => {
    event.preventDefault();
    const text = question.trim();
    if (!text || !activeReport) return;
    setChatBusy(true);
    setError(null);
    try {
      await api.sendAIChatMessage(activeReport.id, text);
      setQuestion("");
      await loadMessages(activeReport.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Не удалось отправить вопрос");
    } finally {
      setChatBusy(false);
    }
  };

  const sections = [
    ["procurement_items", "Предмет закупки и характеристики"],
    ["requirements", "Требования к участнику"],
    ["participant_requirements", "Опыт, лицензии и дополнительные требования"],
    ["execution_conditions", "Условия исполнения"],
    ["risks", "Риски"],
    ["contradictions", "Противоречия между документами"],
    ["key_dates", "Сроки и даты"],
    ["security", "Обеспечение"],
    ["financial_conditions", "Финансовые условия"],
    ["national_regime", "Национальный режим"],
    ["participant_conditions", "Условия участия субъектов МСП"],
  ];

  return (
    <section className="detail-section ai-analysis">
      <div className="detail-section__title">AI-анализ документации</div>
      <p className="ai-analysis__hint">
        Анализируются только документы, из которых уже извлечён текст. Каждый вывод должен содержать ссылку на документ и подтверждающую цитату.
      </p>
      <div className="ai-analysis__toolbar">
        <button type="button" className="detail-rail__action" onClick={generate} disabled={busy || !documents.some((doc) => doc.is_indexed)}>
          {busy ? "Формирование…" : activeReport ? "Сформировать новый анализ" : "Сформировать анализ"}
        </button>
        {reports.length > 1 && (
          <select
            value={activeReport?.id || ""}
            onChange={(e) => {
              const selected = reports.find((report) => report.id === e.target.value);
              setActiveReport(selected || null);
              loadMessages(selected?.id);
            }}
          >
            {reports.map((report) => (
              <option key={report.id} value={report.id}>
                {new Date(report.generated_at).toLocaleString("ru-RU")}
              </option>
            ))}
          </select>
        )}
      </div>
      {!documents.some((doc) => doc.is_indexed) && (
        <div className="ai-analysis__hint">Пока нет обработанных документов. Анализ станет доступен после извлечения текста из вложений.</div>
      )}
      {error && <div className="ai-analysis__error">{error}</div>}
      {activeReport && (
        <>
          <p className="ai-analysis__summary">{activeReport.structured_result?.summary}</p>
          {sections.map(([key, title]) => {
            const items = activeReport.structured_result?.[key] || [];
            if (!items.length) return null;
            return (
              <div className="ai-analysis__group" key={key}>
                <h4>{title}</h4>
                {items.map((item, index) => {
                  if (key === "contradictions") {
                    const leftDoc = documents.find((row) => row.id === item.left_document_id);
                    const rightDoc = documents.find((row) => row.id === item.right_document_id);
                    return (
                      <article className="ai-analysis__item" key={index}>
                        <div>{item.text}</div>
                        <div className="ai-analysis__citation">
                          {leftDoc ? <a href={leftDoc.file_url} target="_blank" rel="noreferrer">{leftDoc.file_name}</a> : "Первый документ"}
                          {item.left_page_number ? <> · стр. {item.left_page_number}</> : null}
                          {" — «"}{item.left_quote}{"»"}
                        </div>
                        <div className="ai-analysis__citation">
                          {rightDoc ? <a href={rightDoc.file_url} target="_blank" rel="noreferrer">{rightDoc.file_name}</a> : "Второй документ"}
                          {item.right_page_number ? <> · стр. {item.right_page_number}</> : null}
                          {" — «"}{item.right_quote}{"»"}
                        </div>
                      </article>
                    );
                  }
                  const doc = documents.find((row) => row.id === item.source_document_id);
                  return (
                    <article className="ai-analysis__item" key={index}>
                      <div>
                        {item.text || item.name || "Позиция документации"}
                        {item.value ? `: ${item.value}` : ""}
                        {item.characteristics ? ` · ${item.characteristics}` : ""}
                        {item.quantity != null ? ` · Количество: ${item.quantity} ${item.unit || ""}` : ""}
                      </div>
                      <div className="ai-analysis__citation">
                        {doc ? <a href={doc.file_url} target="_blank" rel="noreferrer">{doc.file_name}</a> : "Документ-источник"}
                        {item.page_number ? <> · стр. {item.page_number}</> : null}
                        {item.quote ? <> — «{item.quote}»</> : null}
                      </div>
                    </article>
                  );
                })}
              </div>
            );
          })}
          <div className="ai-analysis__chat">
            <h4>Вопрос по документации</h4>
            {messages.map((message) => (
              <div className={`ai-analysis__message ai-analysis__message--${message.role}`} key={message.id}>
                <strong>{message.role === "user" ? "Вы" : "AI"}</strong>
                <div>{message.content}</div>
              </div>
            ))}
            <form onSubmit={ask} className="ai-analysis__ask">
              <input value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="Задайте вопрос по условиям закупки…" />
              <button type="submit" disabled={chatBusy || !question.trim()}>{chatBusy ? "Отправка…" : "Спросить"}</button>
            </form>
          </div>
        </>
      )}
    </section>
  );
}
