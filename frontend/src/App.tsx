/** Root component. Shows the login page until there is a valid token, then the dashboard. */
import { useEffect, useState } from "react";
import { clearToken, getToken, onTokenCleared } from "./api/token";
import { AlertBanner } from "./components/AlertBanner";
import { GaugePanel } from "./components/GaugePanel";
import { HistoryChart } from "./components/HistoryChart";
import { ReadingsTable } from "./components/ReadingsTable";
import { SensorGrid } from "./components/SensorGrid";
import { StatusIndicators } from "./components/StatusIndicators";
import { useTelemetry } from "./hooks/useTelemetry";
import LoginPage from "./pages/LoginPage";

/** Dashboard layout: banner, last update time, sensors, gauges, indicators, chart and table. */
function Dashboard() {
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
        <button type="button" className="button" onClick={clearToken}>
          Sair
        </button>
      </header>
      <AlertBanner status={status} database={database} latest={latest} />
      <SensorGrid latest={latest} />
      <GaugePanel latest={latest} />
      <StatusIndicators latest={latest} />
      <HistoryChart history={history} />
      <ReadingsTable />
    </main>
  );
}

/**
 * Authentication gate.
 *
 * The app has two screens, so a state switch replaces a router library. A 401 anywhere
 * clears the token, which fires `onTokenCleared` and sends the user back to login.
 */
export default function App() {
  const [authenticated, setAuthenticated] = useState(() => getToken() !== null);

  useEffect(() => {
    const unsubscribe = onTokenCleared(() => setAuthenticated(false));
    // The token may have been cleared between the first render and this subscription.
    setAuthenticated(getToken() !== null);
    return unsubscribe;
  }, []);

  if (!authenticated) {
    return <LoginPage onLogin={() => setAuthenticated(true)} />;
  }

  return <Dashboard />;
}
