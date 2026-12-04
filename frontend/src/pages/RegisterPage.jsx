import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext.jsx";
import { ApiError } from "../api/client.js";

export default function RegisterPage() {
  const { register } = useAuth();
  const navigate = useNavigate();
  const [form, setForm] = useState({ accountName: "", fullName: "", email: "", password: "" });
  const [error, setError] = useState(null);
  const [submitting, setSubmitting] = useState(false);

  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value });

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await register(form);
      navigate("/", { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Не удалось подключиться к серверу");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="auth-screen">
      <form className="auth-card" onSubmit={handleSubmit}>
        <div className="auth-card__logo">
          <span className="sidebar__logo-mark">Т</span>
          <span>TenderOS</span>
        </div>
        <h1>Регистрация</h1>

        <label>
          Название компании
          <input type="text" value={form.accountName} onChange={set("accountName")} required autoFocus />
        </label>
        <label>
          Ваше имя (необязательно)
          <input type="text" value={form.fullName} onChange={set("fullName")} />
        </label>
        <label>
          Email
          <input type="email" value={form.email} onChange={set("email")} required />
        </label>
        <label>
          Пароль
          <input type="password" value={form.password} onChange={set("password")} required minLength={8} />
        </label>

        {error && <div className="auth-card__error">{error}</div>}

        <button type="submit" className="btn-primary" disabled={submitting}>
          {submitting ? "Создаём аккаунт…" : "Создать аккаунт"}
        </button>

        <div className="auth-card__footer">
          Уже есть аккаунт? <Link to="/login">Войти</Link>
        </div>
      </form>
    </div>
  );
}
