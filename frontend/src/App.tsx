/** Root component. Shows the login page until there is a valid token, then the dashboard. */
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { clearToken, getToken, onTokenCleared } from "./api/token";
import { AlertBanner } from "./components/AlertBanner";
import { GaugePanel } from "./components/GaugePanel";
import { HistoryChart } from "./components/HistoryChart";
import { DASHBOARD_PATH, Navigation, SETTINGS_PATH } from "./components/Navigation";
import { ReadingsTable } from "./components/ReadingsTable";
import { SensorGrid } from "./components/SensorGrid";
import { StatusIndicators } from "./components/StatusIndicators";
import { useTelemetry } from "./hooks/useTelemetry";
import LoginPage from "./pages/LoginPage";
import SettingsPage from "./pages/SettingsPage";

/** Message asked before leaving the settings screen with unsaved changes. */
const UNSAVED_PROMPT = "Há alterações não salvas. Sair mesmo assim?";

/** Screen of the current location: settings for `/settings` (with or without a trailing slash), else the dashboard. */
function currentPath(): string {
  const path = window.location.pathname.replace(/\/+$/, "");
  return path === SETTINGS_PATH ? SETTINGS_PATH : DASHBOARD_PATH;
}

/** Dashboard layout: banner, last update time, sensors, gauges, indicators, chart and table. */
function Dashboard({ navigation }: { navigation: ReactNode }) {
  const { latest, history, status, database, lastUpdate } = useTelemetry();

  return (
    <main className="page">
      <header className="page-header">
        <h1 className="page-title">Painel de Telemetria</h1>
        <p className="page-last-update">
          Última atualização:{" "}
          {lastUpdate ? (
            <time dateTime={lastUpdate.toISOString()}>
              {lastUpdate.toLocaleTimeString("pt-BR", { hour12: false })}
            </time>
          ) : status === "loading" ? (
            "Carregando…"
          ) : (
            "—"
          )}
        </p>
        {navigation}
        <button type="button" className="button" onClick={clearToken}>
          Sair
        </button>
      </header>
      <AlertBanner status={status} database={database} latest={latest} />
      <SensorGrid latest={latest} />
      <GaugePanel latest={latest} />
      <StatusIndicators latest={latest} />
      <HistoryChart history={history} />
      <ReadingsTable live={history} />
    </main>
  );
}

/**
 * Authentication gate.
 *
 * The app has two screens, `/` (dashboard) and `/settings`, so the path is read from
 * `window.location` and changed with the History API instead of a router library (nginx
 * falls back to index.html for any path). A 401 anywhere clears the token, which fires
 * `onTokenCleared` and sends the user back to login.
 */
export default function App() {
  const [authenticated, setAuthenticated] = useState(() => getToken() !== null);
  const [path, setPath] = useState(() => currentPath());
  const unsaved = useRef(false);

  useEffect(() => {
    const onPopState = () => setPath(currentPath());
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const navigate = useCallback((target: string) => {
    if (target === currentPath()) return;
    if (unsaved.current && !window.confirm(UNSAVED_PROMPT)) return;
    window.history.pushState(null, "", target);
    setPath(target);
  }, []);

  const trackUnsaved = useCallback((dirty: boolean) => {
    unsaved.current = dirty;
  }, []);

  useEffect(() => {
    const unsubscribe = onTokenCleared(() => setAuthenticated(false));
    // The token may have been cleared between the first render and this subscription.
    setAuthenticated(getToken() !== null);
    return unsubscribe;
  }, []);

  if (!authenticated) {
    return <LoginPage onLogin={() => setAuthenticated(true)} />;
  }

  const navigation = <Navigation current={path} onNavigate={navigate} />;
  if (path === SETTINGS_PATH) {
    return <SettingsPage navigation={navigation} onDirtyChange={trackUnsaved} />;
  }
  return <Dashboard navigation={navigation} />;
}
