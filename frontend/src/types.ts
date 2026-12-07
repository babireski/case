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

/** Names of the eight settings sections, in the order of the file, the API and the screen. */
export type SectionName =
  | "transitions"
  | "sensors"
  | "smoothing"
  | "correlation"
  | "rest"
  | "rotation"
  | "reservoir"
  | "scenarios";

/** Sections in display order. */
export const SECTION_NAMES: readonly SectionName[] = [
  "transitions",
  "sensors",
  "smoothing",
  "correlation",
  "rest",
  "rotation",
  "reservoir",
  "scenarios",
];

/** Value of a settings field: number, null (nullable fields) or a [minimum, maximum] pair. */
export type SettingsValue = number | null | [number, number];

/** Data of a section: groups nested by field name down to values. */
export interface SettingsGroup {
  [key: string]: SettingsValue | SettingsGroup;
}

/** Type of a settings field, as described by `GET /settings/schema`. */
export type LeafType = "real" | "integer" | "real_range" | "integer_range";

/** A field in the settings schema. */
export interface SchemaLeaf {
  label: string;
  description: string;
  unit: string | null;
  type: LeafType;
  minimum: number;
  maximum: number;
  exclusive_minimum: boolean;
  nullable: boolean;
}

/** A group of fields in the settings schema. */
export interface SchemaGroup {
  label: string;
  fields: Record<string, SchemaNode>;
}

/** Field or group of fields. */
export type SchemaNode = SchemaLeaf | SchemaGroup;

/** A section in the settings schema. */
export interface SchemaSection {
  title: string;
  description: string;
  fields: Record<string, SchemaNode>;
  /** Rules that involve more than one field, in words. */
  constraints?: string[];
}

/** Response of `GET /settings/schema`. */
export type SettingsSchema = Record<SectionName, SchemaSection>;

/** Response of `GET /settings`: every section plus the time of the last change. */
export interface SettingsDocument {
  parameters: Record<SectionName, SettingsGroup>;
  updated_at: string;
}

/** Response of `GET` and `PUT /settings/{section}` and of `POST /settings/{section}/reset`. */
export interface SectionDocument {
  section: SectionName;
  data: SettingsGroup;
  updated_at: string;
}
