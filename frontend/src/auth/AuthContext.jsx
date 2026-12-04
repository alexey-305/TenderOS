import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api, ApiError, clearToken, getToken, setToken } from "../api/client.js";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [me, setMe] = useState(null); // { user, account, role }
  const [loading, setLoading] = useState(true);

  const loadMe = useCallback(async () => {
    if (!getToken()) {
      setMe(null);
      setLoading(false);
      return;
    }
    try {
      const data = await api.me();
      setMe(data);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        clearToken();
      }
      setMe(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadMe();
  }, [loadMe]);

  useEffect(() => {
    // Токен истёк/отозван посреди работы (ответ 401 от любого запроса) —
    // client.js уже стёр токен, здесь просто синхронизируем состояние,
    // чтобы RequireAuth сразу увёл на /login, а не показывал пустые списки.
    const onUnauthorized = () => setMe(null);
    window.addEventListener("auth:unauthorized", onUnauthorized);
    return () => window.removeEventListener("auth:unauthorized", onUnauthorized);
  }, []);

  const login = async (email, password) => {
    const res = await api.login({ email, password });
    setToken(res.access_token);
    await loadMe();
    return res;
  };

  const register = async ({ email, password, accountName, fullName }) => {
    const res = await api.register({
      email,
      password,
      account_name: accountName,
      full_name: fullName || null,
    });
    setToken(res.access_token);
    await loadMe();
    return res;
  };

  const logout = () => {
    clearToken();
    setMe(null);
  };

  return (
    <AuthContext.Provider
      value={{ me, loading, login, register, logout, refresh: loadMe, isAuthenticated: !!me }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth должен использоваться внутри <AuthProvider>");
  return ctx;
}
