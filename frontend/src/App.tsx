/** Root component. Placeholder page that shows the dark theme. */
export default function App() {
  return (
    <main className="page">
      <h1 className="page-title">Painel de Telemetria</h1>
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
