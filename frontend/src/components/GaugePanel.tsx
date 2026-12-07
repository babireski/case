import type { Reading, SensorId } from "../types";
import { levelLabel } from "../utils/labels";
import { formatValue, levelToClass } from "../utils/readings";
import { SENSORS } from "../utils/sensors";
import "./GaugePanel.css";

/** Props of {@link GaugePanel}. */
export interface GaugePanelProps {
  /** Latest reading of each sensor; absent sensors are shown as "Sem dados". */
  latest: Partial<Record<SensorId, Reading>>;
}

interface GaugeConfig {
  identifier: "S01" | "S02";
  /** Value where the alert zone starts. */
  threshold: number;
  /** CSS colour variable of the alert zone. */
  alertColor: string;
}

const GAUGES: GaugeConfig[] = [
  { identifier: "S01", threshold: 850, alertColor: "var(--color-warning)" },
  { identifier: "S02", threshold: 200, alertColor: "var(--color-critical)" },
];

const LEVEL_ICONS: Record<string, string> = { NORMAL: "✔", WARNING: "⚠", CRITICAL: "✖" };

const CENTER = 100;
const RADIUS = 80;
const NEEDLE_LENGTH = 66;

/** Point at a fraction (0 = left end, 1 = right end) of the semicircle. */
function point(fraction: number, radius: number): { x: number; y: number } {
  const angle = Math.PI * (1 - fraction);
  return { x: CENTER + radius * Math.cos(angle), y: CENTER - radius * Math.sin(angle) };
}

/** SVG path of the arc between two fractions of the semicircle. */
function arc(from: number, to: number): string {
  const start = point(from, RADIUS);
  const end = point(to, RADIUS);
  return `M ${start.x.toFixed(2)} ${start.y.toFixed(2)} A ${RADIUS} ${RADIUS} 0 0 1 ${end.x.toFixed(2)} ${end.y.toFixed(2)}`;
}

function Gauge({ config, reading }: { config: GaugeConfig; reading?: Reading }) {
  const sensor = SENSORS[config.identifier];
  const minimum = sensor.minimum as number;
  const maximum = sensor.maximum as number;
  const span = maximum - minimum;
  const thresholdFraction = (config.threshold - minimum) / span;

  const value =
    reading && typeof reading.value === "number" && Number.isFinite(reading.value)
      ? reading.value
      : undefined;
  const fraction =
    value === undefined ? 0 : Math.min(1, Math.max(0, (value - minimum) / span));
  const needle = point(fraction, NEEDLE_LENGTH);
  const tickInner = point(thresholdFraction, RADIUS - 14);
  const tickOuter = point(thresholdFraction, RADIUS + 6);
  const label = point(thresholdFraction, RADIUS + 16);
  const unit = sensor.unit ? ` ${sensor.unit}` : "";

  const text = value === undefined || !reading ? "Sem dados" : formatValue(reading);
  const valueText =
    value === undefined || !reading ? "Sem dados" : `${text}, ${levelLabel(reading.level)}`;
  const meterProps =
    value === undefined
      ? {}
      : { "aria-valuenow": value };

  return (
    <section className="card gauge" aria-label={sensor.name}>
      <h3 className="card-title">{sensor.name}</h3>
      <div
        className="gauge-meter"
        role="meter"
        aria-label={sensor.name}
        aria-valuemin={minimum}
        aria-valuemax={maximum}
        aria-valuetext={valueText}
        {...meterProps}
      >
        <svg viewBox="0 0 200 125" className="gauge-svg" aria-hidden="true" focusable="false">
          <path
            className="gauge-zone gauge-zone-normal"
            d={arc(0, thresholdFraction)}
            data-zone="normal"
          />
          <path
            className="gauge-zone"
            style={{ stroke: config.alertColor }}
            d={arc(thresholdFraction, 1)}
            data-zone="alert"
          />
          <line
            className="gauge-tick"
            x1={tickInner.x}
            y1={tickInner.y}
            x2={tickOuter.x}
            y2={tickOuter.y}
          />
          <text
            className="gauge-tick-label"
            x={label.x}
            y={label.y}
            textAnchor="middle"
          >
            {`${config.threshold}${unit}`}
          </text>
          {value !== undefined && (
            <line
              className="gauge-needle"
              x1={CENTER}
              y1={CENTER}
              x2={needle.x}
              y2={needle.y}
            />
          )}
          <circle className="gauge-hub" cx={CENTER} cy={CENTER} r="5" />
        </svg>
      </div>
      <p className="card-value gauge-value">{text}</p>
      {reading && value !== undefined ? (
        <span className={`badge ${levelToClass(reading.level)}`}>
          <span aria-hidden="true">{LEVEL_ICONS[reading.level] ?? "•"}</span>{" "}
          {levelLabel(reading.level)}
        </span>
      ) : null}
    </section>
  );
}

/** Gauges of temperature (S01) and pressure (S02) with their alert zones. */
export function GaugePanel({ latest }: GaugePanelProps) {
  return (
    <div className="gauge-panel">
      {GAUGES.map((config) => (
        <Gauge key={config.identifier} config={config} reading={latest[config.identifier]} />
      ))}
    </div>
  );
}

export default GaugePanel;
