/** Root component. Shows the login page until there is a valid token. */
import { useEffect, useState } from "react";
import { clearToken, getToken, onTokenCleared } from "./api/token";
import LoginPage from "./pages/LoginPage";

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

  return (
    <main className="page">
      <h1 className="page-title">Painel de Telemetria</h1>
      <button type="button" className="button" onClick={clearToken}>
        Sair
      </button>
      <section className="card" aria-label="Estados">
        <h2 className="card-title">Estados</h2>
        <p className="card-value">1800 RPM</p>
        <p>
          <span className="badge badge-normal">✔ Normal</span>{" "}
          <span className="badge badge-warning">▲ Atenção</span>{" "}
          <span className="badge badge-critical">✖ Crítico</span>
        </p>
      </section>
    </main>
  );
}
