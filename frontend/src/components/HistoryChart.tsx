import { useId, useMemo, useState } from "react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { Reading } from "../types";
import { SENSORS } from "../utils/sensors";
import "./HistoryChart.css";

/** Sensors the chart can show. */
export type ChartSensor = "S01" | "S03";

/** One point of the chart. `time` is epoch milliseconds. */
export interface ChartPoint {
  time: number;
  /** Scalar value (S01). */
  value?: number;
  /** Vibration axes (S03). */
  x?: number;
  y?: number;
  z?: number;
}

/** Default number of points kept on the chart. */
export const DEFAULT_CHART_LIMIT = 120;

/** Temperature at which S01 raises an alert. */
export const TEMPERATURE_ALERT_LIMIT = 850;

const OPTIONS: { sensor: ChartSensor; label: string }[] = [
  { sensor: "S01", label: "Temperatura (S01)" },
  { sensor: "S03", label: "Vibração (S03)" },
];

const AXES = [
  { key: "x", name: "Eixo X", color: "var(--color-normal)" },
  { key: "y", name: "Eixo Y", color: "var(--color-warning)" },
  { key: "z", name: "Eixo Z", color: "var(--color-focus)" },
] as const;

/**
 * Builds the chart points of one sensor from the history (oldest first).
 *
 * Keeps the order of the input, drops readings of other sensors, with an invalid
 * timestamp or with a malformed value (S01 needs a finite number, S03 a list of
 * three finite numbers), and returns only the last `limit` points.
 */
export function toChartData(
  history: Reading[],
  sensor: ChartSensor,
  limit: number = DEFAULT_CHART_LIMIT,
): ChartPoint[] {
  const points: ChartPoint[] = [];
  for (const reading of history) {
    if (reading.identifier !== sensor) continue;
    const time = Date.parse(reading.timestamp);
    if (!Number.isFinite(time)) continue;
    const value = reading.value;
    if (sensor === "S01") {
      if (typeof value !== "number" || !Number.isFinite(value)) continue;
      points.push({ time, value });
    } else {
      if (!Array.isArray(value) || value.length !== 3) continue;
      if (!value.every((v) => typeof v === "number" && Number.isFinite(v))) continue;
      points.push({ time, x: value[0], y: value[1], z: value[2] });
    }
  }
  return limit > 0 ? points.slice(-limit) : [];
}

function formatTime(time: number): string {
  return new Date(time).toLocaleTimeString("pt-BR", { hour12: false });
}

/** Props of {@link HistoryChart}. */
export interface HistoryChartProps {
  /** Recent readings, oldest first. New readings are appended as they arrive. */
  history: Reading[];
  /** Points shown per sensor. Default 120. */
  limit?: number;
}

/** Line chart of the temperature (S01) or vibration (S03) history, chosen by the user. */
export function HistoryChart({ history, limit = DEFAULT_CHART_LIMIT }: HistoryChartProps) {
  const [sensor, setSensor] = useState<ChartSensor>("S01");
  const name = useId();
  const data = useMemo(() => toChartData(history, sensor, limit), [history, sensor, limit]);
  const unit = SENSORS[sensor].unit ?? "";

  return (
    <section className="card history-chart" aria-labelledby={`${name}-title`}>
      <h2 className="card-title" id={`${name}-title`}>
        Histórico
      </h2>
      <fieldset className="history-chart-selector">
        <legend className="history-chart-legend">Sensor do gráfico</legend>
        {OPTIONS.map((option) => (
          <label key={option.sensor} className="history-chart-option">
            <input
              type="radio"
              name={name}
              value={option.sensor}
              checked={sensor === option.sensor}
              onChange={() => setSensor(option.sensor)}
            />
            <span>{option.label}</span>
          </label>
        ))}
      </fieldset>
      {data.length === 0 ? (
        <p className="history-chart-empty" role="status">
          Sem dados para o sensor selecionado
        </p>
      ) : (
        <div
          className="history-chart-plot"
          data-testid="history-chart-plot"
          data-sensor={sensor}
          data-points={data.length}
        >
          <ResponsiveContainer width="100%" height={320} initialDimension={{ width: 640, height: 320 }}>
            <LineChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 8 }}>
              <CartesianGrid stroke="var(--color-border)" strokeDasharray="3 3" />
              <XAxis
                dataKey="time"
                type="number"
                scale="time"
                domain={["dataMin", "dataMax"]}
                tickFormatter={formatTime}
                stroke="var(--color-text-muted)"
              />
              <YAxis
                stroke="var(--color-text-muted)"
                domain={["auto", "auto"]}
                label={{
                  value: unit,
                  angle: -90,
                  position: "insideLeft",
                  fill: "var(--color-text-muted)",
                }}
              />
              <Tooltip
                labelFormatter={(label) => formatTime(Number(label))}
                formatter={(value) => `${value} ${unit}`}
                contentStyle={{
                  background: "var(--color-panel-raised)",
                  border: "1px solid var(--color-border)",
                  color: "var(--color-text)",
                }}
              />
              <Legend />
              {sensor === "S01" ? (
                <>
                  <Line
                    type="monotone"
                    dataKey="value"
                    name={`Temperatura (${unit})`}
                    stroke="var(--color-normal)"
                    dot={false}
                    isAnimationActive={false}
                  />
                  <ReferenceLine
                    y={TEMPERATURE_ALERT_LIMIT}
                    stroke="var(--color-critical)"
                    strokeDasharray="6 4"
                    ifOverflow="extendDomain"
                    label={{
                      value: "Limite de alerta",
                      position: "insideTopRight",
                      fill: "var(--color-critical)",
                    }}
                  />
                </>
              ) : (
                AXES.map((axis) => (
                  <Line
                    key={axis.key}
                    type="monotone"
                    dataKey={axis.key}
                    name={axis.name}
                    stroke={axis.color}
                    dot={false}
                    isAnimationActive={false}
                  />
                ))
              )}
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
    </section>
  );
}
