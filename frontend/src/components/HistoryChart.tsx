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
import { ALERT_LIMITS } from "../utils/settings";
import "./HistoryChart.css";

/** Sensors the chart can show. */
export type ChartSensor = "S01" | "S02" | "S03" | "S07" | "S08" | "S09" | "S10";

/** One point of the chart. `time` is epoch milliseconds. */
export interface ChartPoint {
  time: number;
  /** Scalar value (every sensor but S03). */
  value?: number;
  /** Vibration axes (S03). */
  x?: number;
  y?: number;
  z?: number;
}

/** Default number of points kept on the chart. */
export const DEFAULT_CHART_LIMIT = 120;

/** Chart options: label, line name and alert threshold (from the shared `ALERT_LIMITS`). */
export const CHART_OPTIONS: readonly { sensor: ChartSensor; label: string; alertLimit?: number }[] = [
  { sensor: "S01", label: "Temperatura (S01)", alertLimit: ALERT_LIMITS.temperature },
  { sensor: "S02", label: "Pressão (S02)", alertLimit: ALERT_LIMITS.pressure },
  { sensor: "S03", label: "Vibração (S03)" },
  { sensor: "S07", label: "Consumo de energia (S07)" },
  { sensor: "S08", label: "Umidade (S08)" },
  { sensor: "S09", label: "Rotação (S09)", alertLimit: ALERT_LIMITS.rotation },
  { sensor: "S10", label: "Nível do reservatório (S10)", alertLimit: ALERT_LIMITS.reservoir },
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
 * timestamp or with a malformed value (scalar sensors need a finite number, S03 a list
 * of three finite numbers), and returns only the last `limit` points.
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
    if (sensor !== "S03") {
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

interface SensorChartProps {
  sensor: ChartSensor;
  label: string;
  alertLimit?: number;
  history: Reading[];
  limit: number;
  /** Shared time window, so every chart spans the same period. */
  domain: [number, number] | null;
}

/** One line chart with its own title, unit and Y axis. */
function SensorChart({ sensor, label, alertLimit, history, limit, domain }: SensorChartProps) {
  const data = useMemo(() => toChartData(history, sensor, limit), [history, sensor, limit]);
  const unit = SENSORS[sensor].unit ?? "";

  return (
    <article className="history-chart-item" aria-label={label} data-testid="history-chart-item">
      <h3 className="history-chart-title">
        {label} <span className="history-chart-unit">({unit})</span>
      </h3>
      {data.length === 0 ? (
        <p className="history-chart-empty" role="status">
          Sem dados para este sensor
        </p>
      ) : (
        <div
          className="history-chart-plot"
          data-testid="history-chart-plot"
          data-sensor={sensor}
          data-points={data.length}
          data-unit={unit}
          data-alert-limit={alertLimit ?? ""}
        >
          <ResponsiveContainer width="100%" height={260} initialDimension={{ width: 480, height: 260 }}>
            <LineChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 8 }}>
              <CartesianGrid stroke="var(--color-border)" strokeDasharray="3 3" />
              <XAxis
                dataKey="time"
                type="number"
                scale="time"
                domain={domain ?? ["dataMin", "dataMax"]}
                allowDataOverflow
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
                labelFormatter={(value) => formatTime(Number(value))}
                formatter={(value) => `${value} ${unit}`}
                contentStyle={{
                  background: "var(--color-panel-raised)",
                  border: "1px solid var(--color-border)",
                  color: "var(--color-text)",
                }}
              />
              <Legend />
              {sensor !== "S03" ? (
                <Line
                  type="monotone"
                  dataKey="value"
                  name={`${SENSORS[sensor].name} (${unit})`}
                  stroke="var(--color-normal)"
                  dot={false}
                  isAnimationActive={false}
                />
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
              {alertLimit !== undefined && (
                <ReferenceLine
                  y={alertLimit}
                  stroke="var(--color-critical)"
                  strokeDasharray="6 4"
                  ifOverflow="extendDomain"
                  label={{
                    value: "Limite de alerta",
                    position: "insideTopRight",
                    fill: "var(--color-critical)",
                  }}
                />
              )}
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
    </article>
  );
}

/** Props of {@link HistoryChart}. */
export interface HistoryChartProps {
  /** Recent readings, oldest first. New readings are appended as they arrive. */
  history: Reading[];
  /** Points shown per sensor. Default 120. */
  limit?: number;
}

/**
 * History charts of the sensors the user ticks, one chart each, in a responsive grid.
 * Temperature (S01) is selected at first. All charts share the same time window.
 */
export function HistoryChart({ history, limit = DEFAULT_CHART_LIMIT }: HistoryChartProps) {
  const [selected, setSelected] = useState<ReadonlySet<ChartSensor>>(new Set<ChartSensor>(["S01"]));
  const name = useId();
  const shown = CHART_OPTIONS.filter((option) => selected.has(option.sensor));

  // Time window common to the shown charts: from the oldest first point to the newest last point.
  const domain = useMemo<[number, number] | null>(() => {
    let low = Infinity;
    let high = -Infinity;
    for (const option of shown) {
      const data = toChartData(history, option.sensor, limit);
      if (data.length === 0) continue;
      low = Math.min(low, data[0]!.time);
      high = Math.max(high, data[data.length - 1]!.time);
    }
    return Number.isFinite(low) ? [low, high] : null;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [history, limit, selected]);

  const toggle = (sensor: ChartSensor) =>
    setSelected((current) => {
      const next = new Set(current);
      if (!next.delete(sensor)) next.add(sensor);
      return next;
    });

  return (
    <section className="card history-chart" aria-labelledby={`${name}-title`}>
      <h2 className="card-title" id={`${name}-title`}>
        Histórico
      </h2>
      <fieldset className="history-chart-selector">
        <legend className="history-chart-legend">Sensores do gráfico</legend>
        {CHART_OPTIONS.map((option) => (
          <label key={option.sensor} className="history-chart-option">
            <input
              type="checkbox"
              value={option.sensor}
              checked={selected.has(option.sensor)}
              onChange={() => toggle(option.sensor)}
            />
            <span>{option.label}</span>
          </label>
        ))}
      </fieldset>
      {shown.length === 0 ? (
        <p className="history-chart-empty" role="status">
          Selecione ao menos um sensor para ver o gráfico
        </p>
      ) : (
        <div className="history-chart-grid">
          {shown.map((option) => (
            <SensorChart
              key={option.sensor}
              sensor={option.sensor}
              label={option.label}
              alertLimit={option.alertLimit}
              history={history}
              limit={limit}
              domain={domain}
            />
          ))}
        </div>
      )}
    </section>
  );
}