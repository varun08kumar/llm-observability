import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { ChatPage } from "./pages/ChatPage";
import { DashboardPage } from "./pages/DashboardPage";
import { LoginPage } from "./pages/LoginPage";
import { RegisterPage } from "./pages/RegisterPage";
import { useAuth } from "./hooks/useAuth";
import { useDarkMode } from "./hooks/useDarkMode";
import { BarChartIcon, ChatIcon, MoonIcon, SunIcon } from "./components/icons";
import { IconLink } from "./components/layout/IconLink";
import { UserMenu } from "./components/layout/UserMenu";

export default function App() {
  const [dark, toggleDark] = useDarkMode();
  const { user, isAuthenticated, isLoading, logout } = useAuth();
  const location = useLocation();
  const onDashboard = location.pathname.startsWith("/dashboard");

  return (
    <div className="relative h-full">
      <div className="absolute right-3 top-3 z-10 flex items-center gap-2">
        {isAuthenticated &&
          (onDashboard ? (
            <IconLink to="/" title="Back to chat">
              <ChatIcon />
            </IconLink>
          ) : (
            <IconLink to="/dashboard" title="Dashboard">
              <BarChartIcon />
            </IconLink>
          ))}
        <button
          onClick={toggleDark}
          aria-label="Toggle theme"
          title="Toggle theme"
          className="grid h-8 w-8 place-items-center rounded-lg border border-zinc-200 text-zinc-500 transition-colors hover:bg-zinc-100 focus-visible:ring-2 focus-visible:ring-brand-600 dark:border-zinc-800 dark:text-zinc-400 dark:hover:bg-zinc-900"
        >
          {dark ? <SunIcon /> : <MoonIcon />}
        </button>
        {isAuthenticated && user && (
          <UserMenu user={user} onLogout={() => logout.mutate()} />
        )}
      </div>

      <Routes>
        <Route path="/login" element={isAuthenticated ? <Navigate to="/" replace /> : <LoginPage />} />
        <Route path="/register" element={isAuthenticated ? <Navigate to="/" replace /> : <RegisterPage />} />
        <Route
          path="/"
          element={
            <RequireAuth isAuthenticated={isAuthenticated} isLoading={isLoading}>
              <ChatPage />
            </RequireAuth>
          }
        />
        <Route
          path="/c/:conversationId"
          element={
            <RequireAuth isAuthenticated={isAuthenticated} isLoading={isLoading}>
              <ChatPage />
            </RequireAuth>
          }
        />
        <Route
          path="/dashboard"
          element={
            <RequireAuth isAuthenticated={isAuthenticated} isLoading={isLoading}>
              <DashboardPage />
            </RequireAuth>
          }
        />
      </Routes>
    </div>
  );
}

function RequireAuth({
  isAuthenticated,
  isLoading,
  children,
}: {
  isAuthenticated: boolean;
  isLoading: boolean;
  children: React.ReactNode;
}) {
  if (isLoading) return null; // avoid a login-page flash while the session check is in flight
  if (!isAuthenticated) return <Navigate to="/login" replace />;
  return <>{children}</>;
}
