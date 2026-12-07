import type { Reading, SensorId } from "../types";
import type { TelemetryState } from "../hooks/useTelemetry";
import { levelLabel } from "../utils/labels";
import { formatValue } from "../utils/readings";
import { SENSOR_IDS, SENSORS } from "../utils/sensors";
import "./AlertBanner.css";

/** Props of {@link AlertBanner}. */
export interface AlertBannerProps {
  /** Connection state of the telemetry hook. */
  status: TelemetryState["status"];
  /** Database state as last reported by the API. */
  database: TelemetryState["database"];
  /** Latest reading of each sensor; the ones at CRITICAL level are highlighted. */
  latest: Partial<Record<SensorId, Reading>>;
}

/** Readings currently at CRITICAL level, in catalog order. */
export function criticalReadings(latest: Partial<Record<SensorId, Reading>>): Reading[] {
  const found: Reading[] = [];
  for (const identifier of SENSOR_IDS) {
    const reading = latest[identifier];
    if (reading && reading.level === "CRITICAL") found.push(reading);
  }
  return found;
}

/**
 * Fixed notices above the dashboard: API unreachable, database unavailable and active
 * CRITICAL alerts. Each notice has an icon and text besides its colour. Renders nothing
 * when there is nothing to report, so the notices disappear when the API recovers.
 */
export function AlertBanner({ status, database, latest }: AlertBannerProps) {
  const apiDown = status === "offline";
  const databaseDown = !apiDown && database === "unavailable";
  const critical = criticalReadings(latest);

  if (!apiDown && !databaseDown && critical.length === 0) return null;

  return (
    <div className="alert-banner">
      {apiDown && (
        <div className="alert-banner__item alert-banner__item--critical" role="alert">
          <span aria-hidden="true">✖</span> API indisponível. Exibindo os últimos dados recebidos.
        </div>
      )}
      {databaseDown && (
        <div className="alert-banner__item alert-banner__item--warning" role="alert">
          <span aria-hidden="true">⚠</span> Banco de dados indisponível. Exibindo os últimos dados
          recebidos.
        </div>
      )}
      {critical.length > 0 && (
        <div
          className="alert-banner__item alert-banner__item--critical alert-banner__item--emphasis"
          role="alert"
          aria-label="Alertas críticos ativos"
        >
          <span aria-hidden="true">✖</span> {levelLabel("CRITICAL")}:{" "}
          {critical.map((reading, index) => (
            <span key={reading.identifier} className="alert-banner__sensor">
              {index > 0 ? "; " : ""}
              {Object.hasOwn(SENSORS, reading.identifier)
                ? SENSORS[reading.identifier].name
                : reading.identifier}{" "}
              ({formatValue(reading)})
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

export default AlertBanner;
