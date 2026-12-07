/** Domain types shared by the dashboard. They mirror the API responses. */

/** Alert level of a reading. */
export type Level = "NORMAL" | "WARNING" | "CRITICAL";

/** Machine status reported by sensor S04. */
export type Status = "RUNNING" | "IDLE" | "MAINTENANCE" | "FAILURE";

/** Identifier of a sensor in the catalog. */
export type SensorId =
  | "S01"
  | "S02"
  | "S03"
  | "S04"
  | "S05"
  | "S06"
  | "S07"
  | "S08"
  | "S09"
  | "S10";

/** Value of a reading: number, boolean, status text or list of numbers (vibration). */
export type ReadingValue = number | boolean | string | number[];

/** A sensor reading as returned by the API. */
export interface Reading {
  identifier: SensorId;
  value: ReadingValue;
  /** ISO 8601 instant in UTC. */
  timestamp: string;
  level: Level;
}

/** Average of a numeric sensor over one minute. */
export interface AggregatePoint {
  /** Start of the minute, ISO 8601 in UTC. */
  minute: string;
  average: number;
  /** Number of readings in the minute. */
  count: number;
}
