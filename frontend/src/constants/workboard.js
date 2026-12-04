// Общие константы рабочей доски — раньше TABS жил только внутри
// WorkboardPage.jsx, но теперь тот же набор вкладок с количеством нужен ещё
// и статической строкой наверху рабочего пространства (WorkspaceStageTabs),
// поэтому вынесен сюда, чтобы не держать два рассинхронизирующихся списка.
//
// Статусы "new"/"review" ("Новая"/"Рассматривается") убраны по просьбе
// пользователя — их больше нет ни здесь, ни в настройках, ни в выпадающем
// списке карточки. Значения остаются допустимыми в самом enum на бэкенде
// (см. backend/app/models/account.py) только ради безопасной обратной
// совместимости со старыми записями — на фронте они нигде не показываются.

// Полный список статусов рабочей доски в каноническом порядке — используется
// на странице "Настройки" для построения списка галочек/цветов (см.
// backend/app/models/account.py:DEFAULT_QUICK_STATUSES, тот же порядок).
export const STATUS_ORDER = [
  "analysis", "approval", "preparing_bid", "submitted", "won", "lost", "declined",
];

export const TABS = [
  { code: "applications", label: "Подача заявок", statuses: ["analysis", "approval", "preparing_bid", "submitted"] },
  { code: "auction", label: "Аукцион", statuses: null },
  { code: "contract", label: "Подписание контракта", statuses: ["won"] },
];
