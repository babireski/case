import type { Reading, SensorId } from "../types";
import { SENSOR_IDS } from "../utils/sensors";
import { SensorCard } from "./SensorCard";
import "./SensorCard.css";

/** Props of {@link SensorGrid}. */
export interface SensorGridProps {
  /** Latest reading per sensor; missing sensors show as "Sem dados". */
  latest: Partial<Record<SensorId, Reading>>;
}

/** Responsive grid with one {@link SensorCard} per sensor, in catalog order. */
export function SensorGrid({ latest }: SensorGridProps) {
  return (
    <div className="sensor-grid">
      {SENSOR_IDS.map((identifier) => (
        <SensorCard key={identifier} identifier={identifier} reading={latest[identifier]} />
      ))}
    </div>
  );
}
