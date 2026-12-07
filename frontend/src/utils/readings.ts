import type { Level, Reading, ReadingValue, SensorId } from "../types";
import { statusLabel } from "./labels";
import { SENSORS } from "./sensors";

/** Column a table of readings can be sorted by. */
export type SortKey = "identifier" | "timestamp" | "value" | "level";

/** Sort direction. */
export type SortDirection = "ascending" | "descending";

/** Criteria of {@link filterReadings}. A missing field does not restrict. */
export interface ReadingFilters {
  sensor?: SensorId;
  /** Inclusive lower bound. */
  from?: Date | string;
  /** Inclusive upper bound. */
  to?: Date | string;
  level?: Level;
}

/**
 * CSS class (defined in theme.css) for an alert level.
 * Unknown levels get the neutral class `badge-neutral`.
 */
export function levelToClass(level: string): string {
  switch (level) {
    case "NORMAL":
      return "badge-normal";
    case "WARNING":
      return "badge-warning";
    case "CRITICAL":
      return "badge-critical";
    default:
      return "badge-neutral";
  }
}

/** Milliseconds since the epoch of a date or ISO string; NaN when invalid. */
function instant(value: Date | string): number {
  return (value instanceof Date ? value : new Date(value)).getTime();
}

/**
 * Keep only the readings that match every given filter.
 * Time bounds are inclusive and compare instants, not strings. An invalid
 * bound is ignored. When a time bound is active, readings with an invalid
 * timestamp are dropped. The input is not modified.
 */
export function filterReadings(rows: readonly Reading[], filters: ReadingFilters = {}): Reading[] {
  const from = filters.from === undefined ? NaN : instant(filters.from);
  const to = filters.to === undefined ? NaN : instant(filters.to);
  return rows.filter((row) => {
    if (filters.sensor !== undefined && row.identifier !== filters.sensor) return false;
    if (filters.level !== undefined && row.level !== filters.level) return false;
    if (!Number.isNaN(from) || !Number.isNaN(to)) {
      const time = instant(row.timestamp);
      if (Number.isNaN(time)) return false;
      if (!Number.isNaN(from) && time < from) return false;
      if (!Number.isNaN(to) && time > to) return false;
    }
    return true;
  });
}

const LEVEL_ORDER: Record<string, number> = { NORMAL: 0, WARNING: 1, CRITICAL: 2 };

/** Position of a level in NORMAL < WARNING < CRITICAL; unknown levels come first. */
function levelRank(level: string): number {
  return Object.hasOwn(LEVEL_ORDER, level) ? (LEVEL_ORDER[level] as number) : -1;
}

/** Mean of a list; an empty list counts as 0. */
function mean(values: readonly number[]): number {
  return values.length === 0 ? 0 : values.reduce((sum, v) => sum + v, 0) / values.length;
}

/** Numeric key of a non-string value: numbers as is, false/true as 0/1, lists by their mean. */
function numericKey(value: Exclude<ReadingValue, string>): number {
  const key = Array.isArray(value) ? mean(value) : Number(value);
  return Number.isNaN(key) ? Number.NEGATIVE_INFINITY : key;
}

/**
 * Total order for values of mixed types. Numbers, booleans (false < true) and
 * lists (compared by their mean) are ordered numerically and come before
 * strings; strings are ordered with `localeCompare`.
 */
function compareValues(a: ReadingValue, b: ReadingValue): number {
  const aText = typeof a === "string";
  const bText = typeof b === "string";
  if (aText && bText) return a.localeCompare(b);
  if (aText) return 1;
  if (bText) return -1;
  const x = numericKey(a);
  const y = numericKey(b);
  return x === y ? 0 : x < y ? -1 : 1;
}

function compareTime(a: string, b: string): number {
  const x = instant(a);
  const y = instant(b);
  const lowX = Number.isNaN(x) ? Number.NEGATIVE_INFINITY : x;
  const lowY = Number.isNaN(y) ? Number.NEGATIVE_INFINITY : y;
  return lowX === lowY ? 0 : lowX < lowY ? -1 : 1;
}

function compareBy(key: SortKey, a: Reading, b: Reading): number {
  switch (key) {
    case "identifier":
      return a.identifier.localeCompare(b.identifier);
    case "timestamp":
      return compareTime(a.timestamp, b.timestamp);
    case "value":
      return compareValues(a.value, b.value);
    case "level":
      return levelRank(a.level) - levelRank(b.level);
  }
}

/**
 * Sort readings by a column and return a new array; the input is not modified.
 * The sort is stable in both directions: equal rows keep their original order.
 * Timestamps are compared as instants (invalid ones first); levels follow
 * NORMAL < WARNING < CRITICAL; values follow the order of `compareValues`.
 */
export function sortReadings(
  rows: readonly Reading[],
  key: SortKey,
  direction: SortDirection,
): Reading[] {
  const sign = direction === "ascending" ? 1 : -1;
  return [...rows].sort((a, b) => sign * compareBy(key, a, b));
}

/** Text for a numeric value with a fixed number of decimals. */
function fixed(value: number, decimals: number): string {
  return value.toFixed(decimals);
}

/**
 * Text to display for a reading, with its unit when it has one.
 * Numbers use the precision of the sensor (integers none, floats one decimal,
 * vibration three), S04 shows the Portuguese status, S06 shows
 * "Ativada"/"Desativada" and vibration lists are joined with ", ".
 */
export function formatValue(reading: Pick<Reading, "identifier" | "value">): string {
  const { identifier, value } = reading;
  const sensor = Object.hasOwn(SENSORS, identifier) ? SENSORS[identifier] : undefined;
  const unit = sensor?.unit ? ` ${sensor.unit}` : "";

  if (typeof value === "string") return statusLabel(value);
  if (typeof value === "boolean") {
    if (identifier === "S06") return value ? "Ativada" : "Desativada";
    return value ? "Sim" : "Não";
  }
  if (Array.isArray(value)) {
    return `${value.map((v) => fixed(v, 3)).join(", ")}${unit}`;
  }
  if (!Number.isFinite(value)) return String(value);
  const decimals = sensor?.datatype === "int" ? 0 : 1;
  return `${fixed(value, decimals)}${unit}`;
}
