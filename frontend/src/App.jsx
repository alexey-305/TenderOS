import { Routes, Route } from "react-router-dom";
import { AuthProvider } from "./auth/AuthContext.jsx";
import RequireAuth from "./auth/RequireAuth.jsx";
import Sidebar from "./components/Sidebar.jsx";
import TendersPage from "./pages/TendersPage.jsx";
import WorkspacePage from "./pages/WorkspacePage.jsx";
import WorkboardPage from "./pages/WorkboardPage.jsx";
import CalendarPage from "./pages/CalendarPage.jsx";
import SearchTemplatesPage from "./pages/SearchTemplatesPage.jsx";
import NmckPage from "./pages/NmckPage.jsx";
import SettingsPage from "./pages/SettingsPage.jsx";
import AnalyticsPage from "./pages/AnalyticsPage.jsx";
import NotificationsPage from "./pages/NotificationsPage.jsx";
import LoginPage from "./pages/LoginPage.jsx";
import RegisterPage from "./pages/RegisterPage.jsx";

function Layout({ children }) {
  return (
    <div className="layout">
      <Sidebar />
      <main className="layout__content">{children}</main>
    </div>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />

        <Route
          path="/*"
          element={
            <RequireAuth>
              <Layout>
                <Routes>
                  <Route path="/" element={<WorkspacePage />} />
                  <Route path="/calendar" element={<CalendarPage />} />
                  <Route path="/workboard" element={<WorkboardPage />} />
                  <Route path="/favorites" element={<TendersPage forceView="table" favoritesOnly />} />
                  <Route path="/search-templates" element={<SearchTemplatesPage />} />
                  <Route path="/nmck" element={<NmckPage />} />
                  <Route path="/analytics" element={<AnalyticsPage />} />
                  <Route path="/notifications" element={<NotificationsPage />} />
                  <Route path="/settings" element={<SettingsPage />} />
                </Routes>
              </Layout>
            </RequireAuth>
          }
        />
      </Routes>
    </AuthProvider>
  );
}
