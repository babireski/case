import type { Reading, SensorId } from "../types";
import { levelLabel } from "../utils/labels";
import { formatValue, levelToClass } from "../utils/readings";
import { SENSORS } from "../utils/sensors";
import "./SensorCard.css";

/** Props of {@link SensorCard}. */
export interface SensorCardProps {
  identifier: SensorId;
  /** Latest reading of the sensor; absent while no data has arrived. */
  reading?: Reading;
}

const LEVEL_ICONS: Record<string, string> = {
  NORMAL: "✔",
  WARNING: "⚠",
  CRITICAL: "✖",
};

const LEVEL_MODIFIERS: Record<string, string> = {
  NORMAL: "sensor-card--normal",
  WARNING: "sensor-card--warning",
  CRITICAL: "sensor-card--critical",
};

function pick(map: Record<string, string>, key: string, fallback: string): string {
  return Object.hasOwn(map, key) ? (map[key] as string) : fallback;
}

/** Local time of an ISO instant as HH:MM:SS, or "—" when invalid. */
function formatTime(timestamp: string): string {
  const date = new Date(timestamp);
  if (Number.isNaN(date.getTime())) return "—";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

/**
 * Card with the current value of one sensor. The alert level is shown by
 * colour, an icon and a Portuguese label, so it never depends on colour alone.
 */
export function SensorCard({ identifier, reading }: SensorCardProps) {
  const sensor = SENSORS[identifier];
  const level = reading?.level;
  const modifier = level ? pick(LEVEL_MODIFIERS, level, "sensor-card--neutral") : "sensor-card--neutral";

  return (
    <section
      className={`card sensor-card ${modifier}`}
      role="group"
      aria-label={`${sensor.name} (${identifier})`}
      data-level={level ?? "NONE"}
    >
      <h3 className="card-title">
        {sensor.name} <span className="sensor-card__id">{identifier}</span>
      </h3>
      {reading ? (
        <>
          <p className="card-value">{formatValue(reading)}</p>
          <p className={`badge ${levelToClass(reading.level)}`}>
            <span aria-hidden="true" className="sensor-card__icon">
              {pick(LEVEL_ICONS, reading.level, "?")}
            </span>{" "}
            {levelLabel(reading.level)}
          </p>
          <p className="sensor-card__time">
            Atualizado às <time dateTime={reading.timestamp}>{formatTime(reading.timestamp)}</time>
          </p>
        </>
      ) : (
        <>
          <p className="card-value">—</p>
          <p className="badge badge-neutral">Sem dados</p>
        </>
      )}
    </section>
  );
}
