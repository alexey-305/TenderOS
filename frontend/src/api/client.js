const BASE_URL = "/api";
const TOKEN_KEY = "tenderos_token";

export function getToken() {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token) {
  try {
    localStorage.setItem(TOKEN_KEY, token);
  } catch {
    // приватный режим браузера / заблокировано — просто продолжаем без сохранения
  }
}

export function clearToken() {
  try {
    localStorage.removeItem(TOKEN_KEY);
  } catch {
    // см. выше
  }
}

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

async function fetchWithTimeout(url, options = {}, timeoutMs = 30000) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...options, signal: controller.signal });
  } catch (error) {
    if (controller.signal.aborted) {
      throw new ApiError(408, "Сервер не ответил вовремя. Проверьте, что backend запущен и доступен.");
    }
    throw error;
  } finally {
    clearTimeout(timeout);
  }
}

async function request(path, options = {}) {
  const token = getToken();
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  if (token) headers.Authorization = `Bearer ${token}`;

  const { timeoutMs, ...fetchOptions } = options;
  const res = await fetchWithTimeout(`${BASE_URL}${path}`, { ...fetchOptions, headers }, timeoutMs ?? 30000);

  if (!res.ok) {
    let message = res.statusText;
    try {
      const body = await res.json();
      message = body.detail || message;
    } catch {
      // тело не JSON — оставляем statusText
    }
    if (res.status === 401) {
      clearToken();
      window.dispatchEvent(new CustomEvent("auth:unauthorized"));
    }
    throw new ApiError(res.status, message);
  }

  if (res.status === 204) return null;
  return res.json();
}

export const api = {
  // --- auth ---
  register: (payload) => request("/auth/register", { method: "POST", body: JSON.stringify(payload) }),
  login: (payload) => request("/auth/login", { method: "POST", body: JSON.stringify(payload) }),
  me: () => request("/auth/me"),
  updateAccountSettings: (payload) =>
    request("/auth/account-settings", { method: "PATCH", body: JSON.stringify(payload) }),
  // --- пользователи аккаунта (настройки → "Пользователи") ---
  listMembers: () => request("/auth/members"),
  createMember: (payload) =>
    request("/auth/members", { method: "POST", body: JSON.stringify(payload) }),

  // --- tenders ---
  listTenders: (params = {}) => {
    const query = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== "")
    ).toString();
    return request(`/tenders${query ? `?${query}` : ""}`);
  },
  getTender: (id) => request(`/tenders/${id}`),
  updateTender: (id, payload) =>
    request(`/tenders/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  listTenderDocuments: (id) => request(`/tenders/${id}/documents`),
  getTenderDocumentFragment: (tenderId, documentId, offset, length) =>
    request(`/tenders/${tenderId}/documents/${documentId}/fragment?${new URLSearchParams({ offset, length })}`),
  listTenderConsistency: (id) => request(`/tenders/${id}/consistency`),
  listTenderProtocols: (id) => request(`/tenders/${id}/protocols`),
  listTenderChanges: (id) => request(`/tenders/${id}/changes`),
  downloadTendersBySearch: async (filters, columns) => {
    const token = getToken();
    const response = await fetchWithTimeout(`${BASE_URL}/tenders/export-search.xlsx`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ filters, columns }),
    }, 300000);
    if (!response.ok) {
      let message = response.statusText;
      try { message = (await response.json()).detail || message; } catch {}
      throw new ApiError(response.status, message);
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "tenderos-search-export.xlsx";
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  },
  downloadTenders: async (ids, columns) => {
    const token = getToken();
    const response = await fetchWithTimeout(`${BASE_URL}/tenders/export.xlsx`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ ids, columns }),
    }, 120000);
    if (!response.ok) {
      let message = response.statusText;
      try { message = (await response.json()).detail || message; } catch {}
      throw new ApiError(response.status, message);
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "tenderos-export.xlsx";
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  },
  createAIReport: (tenderId) => request(`/tenders/${tenderId}/ai-reports`, { method: "POST" }),
  listAIReports: (tenderId) => request(`/tenders/${tenderId}/ai-reports`),
  listAIChatMessages: (reportId) => request(`/ai-reports/${reportId}/messages`),
  sendAIChatMessage: (reportId, content) =>
    request(`/ai-reports/${reportId}/messages`, { method: "POST", body: JSON.stringify({ content }) }),

  // --- рабочая доска (канбан "Мои тендеры") ---
  listSavedTenders: () => request("/saved-tenders"),
  addSavedTender: (tenderId) =>
    request("/saved-tenders", { method: "POST", body: JSON.stringify({ tender_id: tenderId }) }),
  updateSavedTender: (id, payload) =>
    request(`/saved-tenders/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),

  // --- сохранённые поисковые шаблоны (мониторинг) ---
  listSearchTemplates: () => request("/search-templates"),
  getSearchDictionaries: () => request("/search-metadata/dictionaries"),
  searchOkpd2Codes: (params = {}) => {
    const query = new URLSearchParams(Object.entries(params).filter(([, value]) => value !== undefined && value !== null && value !== "")).toString();
    return request("/search-metadata/okpd2" + (query ? "?" + query : ""));
  },
  createSearchTemplate: (payload) =>
    request("/search-templates", { method: "POST", body: JSON.stringify(payload) }),
  updateSearchTemplate: (id, payload) =>
    request(`/search-templates/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteSearchTemplate: (id) => request(`/search-templates/${id}`, { method: "DELETE" }),
  // Прогон сохранённого шаблона — совпадающие закупки (средняя колонка
  // рабочего пространства, см. WorkspacePage.jsx).
  runSearchTemplate: (id, params = {}) => {
    const query = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== "")
    ).toString();
    return request(`/search-templates/${id}/tenders${query ? `?${query}` : ""}`);
  },

  // --- источники (админ-экран) ---
  listSources: () => request("/sources"),
  syncSource: (code) => request(`/sources/${code}/sync`, { method: "POST" }),

  getAnalytics: () => request("/analytics/overview"),
  getCustomerAnalytics: (id) => request(`/analytics/customers/${id}`),
  getCompetitorAnalytics: (okpd2Prefix = "") => request(`/analytics/competitors${okpd2Prefix ? `?okpd2_prefix=${encodeURIComponent(okpd2Prefix)}` : ""}`),
  listNotifications: (unreadOnly = false) => request(`/notifications${unreadOnly ? "?unread_only=true" : ""}`),
  getUnreadNotificationCount: () => request("/notifications/unread-count"),
  markNotificationRead: (id) => request(`/notifications/${id}/read`, { method: "PATCH" }),
  markAllNotificationsRead: () => request("/notifications/read-all", { method: "POST" }),
  calculateNmck: (payload) =>
    request("/nmck/calculate", { method: "POST", body: JSON.stringify(payload) }),
};
