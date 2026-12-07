/** Pure helpers of the settings screen: drafts, validation, transition sums and previews. */
import type {
  SchemaLeaf,
  SchemaNode,
  SchemaSection,
  SectionName,
  SettingsGroup,
  SettingsValue,
  Status,
} from "../types";
import { SENSORS } from "./sensors";

/** Text typed in a field; a range has two texts. */
export type DraftValue = string | [string, string];

/** Editable copy of a section: the same nesting as the data, with text at the leaves. */
export interface DraftGroup {
  [key: string]: DraftValue | DraftGroup;
}

/** Error messages by dotted field path (`rest.pressure`). A range has one message for both ends. */
export type FieldErrors = Record<string, string>;

/** Tolerance for the sum of a transition row. Same as the API. */
export const SUM_TOLERANCE = 1e-6;

/** Statuses in the order of the transition table. */
export const STATUS_ORDER: readonly Status[] = ["RUNNING", "IDLE", "MAINTENANCE", "FAILURE"];

/** Rotations (RPM) at which the correlation targets are previewed. */
export const PREVIEW_ROTATIONS: readonly number[] = [0, 1800, 3600];

/** Rotation range of the machine, used to check the correlation targets. */
const ROTATION = SENSORS.S09;

/** Correlation line -> sensor whose range its target must respect. */
export const CORRELATED_SENSORS = { temperature: "S01", vibration: "S03", power: "S07" } as const;

/** True when the node is a field and not a group of fields. */
export function isLeaf(node: SchemaNode): node is SchemaLeaf {
  return "type" in node;
}

function isRange(leaf: SchemaLeaf): boolean {
  return leaf.type === "real_range" || leaf.type === "integer_range";
}

/** Format a number for display: no float noise, at most 6 significant digits. */
export function formatNumber(value: number): string {
  return String(Number(value.toPrecision(6)));
}

/** Describe the allowed interval of a field, for example "de 0 a 250 bar". */
export function formatInterval(leaf: SchemaLeaf): string {
  const unit = leaf.unit ? ` ${leaf.unit}` : "";
  const minimum = formatNumber(leaf.minimum);
  const maximum = formatNumber(leaf.maximum);
  const text = leaf.exclusive_minimum
    ? `maior que ${minimum} e até ${maximum}`
    : `de ${minimum} a ${maximum}`;
  return `${text}${unit}`;
}

/** Build the draft of a section from its data. A null value becomes empty text. */
export function toDraft(fields: Record<string, SchemaNode>, data: SettingsGroup): DraftGroup {
  const draft: DraftGroup = {};
  for (const [key, node] of Object.entries(fields)) {
    const value = data[key];
    if (isLeaf(node)) {
      draft[key] = Array.isArray(value)
        ? [String(value[0]), String(value[1])]
        : value === null || value === undefined
          ? ""
          : String(value);
    } else {
      draft[key] = toDraft(node.fields, (value ?? {}) as SettingsGroup);
    }
  }
  return draft;
}

/** Parse the text of a number. Accepts a decimal comma. Returns null if it is not a finite number. */
export function parseNumber(text: string): number | null {
  const trimmed = text.trim().replace(",", ".");
  if (trimmed === "") return null;
  const value = Number(trimmed);
  return Number.isFinite(value) ? value : null;
}

/** Check one number against the bounds of its field. Returns the reason, or null if valid. */
function checkNumber(leaf: SchemaLeaf, text: string, integer: boolean): string | null {
  const value = parseNumber(text);
  if (value === null) return "Informe um número válido";
  if (integer && !Number.isInteger(value)) return "Informe um número inteiro";
  if (leaf.exclusive_minimum && value <= leaf.minimum) {
    return `Deve ser maior que ${formatNumber(leaf.minimum)} (valor informado: ${formatNumber(value)})`;
  }
  if (value < leaf.minimum || value > leaf.maximum) {
    return `Deve estar entre ${formatNumber(leaf.minimum)} e ${formatNumber(leaf.maximum)} (valor informado: ${formatNumber(value)})`;
  }
  return null;
}

/** Check the draft of one field. Returns the reason, or null if valid. */
export function checkLeaf(leaf: SchemaLeaf, draft: DraftValue): string | null {
  if (isRange(leaf)) {
    if (!Array.isArray(draft)) return "Informe o mínimo e o máximo";
    const integer = leaf.type === "integer_range";
    const reason = checkNumber(leaf, draft[0], integer) ?? checkNumber(leaf, draft[1], integer);
    if (reason) return reason;
    if ((parseNumber(draft[0]) as number) > (parseNumber(draft[1]) as number)) {
      return "O mínimo não pode ser maior que o máximo";
    }
    return null;
  }
  const text = Array.isArray(draft) ? "" : draft;
  if (leaf.nullable && text.trim() === "") return null;
  return checkNumber(leaf, text, leaf.type === "integer");
}

function leafNumber(draft: DraftGroup, ...path: string[]): number | null {
  let node: DraftValue | DraftGroup | undefined = draft;
  for (const key of path) {
    if (node === undefined || typeof node === "string" || Array.isArray(node)) return null;
    node = node[key];
  }
  return typeof node === "string" ? parseNumber(node) : null;
}

/** Sum of the probabilities of a transition row, or null if some cell is not a number. */
export function rowSum(row: DraftGroup): number | null {
  let total = 0;
  for (const cell of Object.values(row)) {
    if (typeof cell !== "string") return null;
    const value = parseNumber(cell);
    if (value === null) return null;
    total += value;
  }
  return total;
}

/**
 * Mean time a machine stays in a status once it enters it, in readings: 1 / (1 − probability of
 * staying). Null when the probability of staying is 1 or more, so the status never ends.
 */
export function meanDuration(stay: number): number | null {
  return stay < 1 ? 1 / (1 - stay) : null;
}

/** Target of a correlation line at a rotation: base + slope × rotation. */
export function lineTarget(base: number, slope: number, rotation: number): number {
  return base + slope * rotation;
}

function collect(
  path: string,
  fields: Record<string, SchemaNode>,
  draft: DraftGroup,
  errors: FieldErrors,
): void {
  for (const [key, node] of Object.entries(fields)) {
    const child = `${path}.${key}`;
    const value = draft[key];
    if (isLeaf(node)) {
      const reason = checkLeaf(node, value as DraftValue);
      if (reason) errors[child] = reason;
    } else {
      collect(child, node.fields, (value ?? {}) as DraftGroup, errors);
    }
  }
}

/**
 * Validate the draft of a section with the bounds of the schema, as the API does.
 *
 * Also checks the rules that span fields: each transition row sums to 1 and each correlation
 * target stays inside the range of its sensor for every rotation.
 */
export function validateSection(
  section: SectionName,
  schema: SchemaSection,
  draft: DraftGroup,
): FieldErrors {
  const errors: FieldErrors = {};
  collect(section, schema.fields, draft, errors);

  if (section === "transitions") {
    for (const [status, row] of Object.entries(draft)) {
      if (typeof row === "string" || Array.isArray(row)) continue;
      const total = rowSum(row);
      if (total !== null && Math.abs(total - 1) > SUM_TOLERANCE) {
        errors[`${section}.${status}`] = `As probabilidades devem somar 1 (soma atual: ${formatNumber(total)})`;
      }
    }
  }

  if (section === "correlation") {
    for (const [name, identifier] of Object.entries(CORRELATED_SENSORS)) {
      const base = leafNumber(draft, name, "base");
      const slope = leafNumber(draft, name, "slope");
      if (base === null || slope === null || errors[`${section}.${name}.base`] || errors[`${section}.${name}.slope`]) {
        continue;
      }
      const sensor = SENSORS[identifier];
      const low = lineTarget(base, slope, ROTATION.minimum ?? 0);
      const high = lineTarget(base, slope, ROTATION.maximum ?? 3600);
      if (low < (sensor.minimum ?? -Infinity) || high > (sensor.maximum ?? Infinity)) {
        errors[`${section}.${name}`] =
          `O alvo deve ficar entre ${sensor.minimum} e ${sensor.maximum} ${sensor.unit} em toda a faixa de rotação (obtido: ${formatNumber(low)} a ${formatNumber(high)})`;
      }
    }
  }
  return errors;
}

function parseLeaf(leaf: SchemaLeaf, draft: DraftValue): SettingsValue {
  if (isRange(leaf)) {
    const [low, high] = draft as [string, string];
    return [parseNumber(low) as number, parseNumber(high) as number];
  }
  const text = draft as string;
  return leaf.nullable && text.trim() === "" ? null : (parseNumber(text) as number);
}

/** Convert a draft that passed {@link validateSection} to the data the API expects. */
export function parseDraft(fields: Record<string, SchemaNode>, draft: DraftGroup): SettingsGroup {
  const data: SettingsGroup = {};
  for (const [key, node] of Object.entries(fields)) {
    data[key] = isLeaf(node)
      ? parseLeaf(node, draft[key] as DraftValue)
      : parseDraft(node.fields, draft[key] as DraftGroup);
  }
  return data;
}

/** Return a copy of the draft with the value at the path replaced. */
export function setDraftValue(draft: DraftGroup, path: string[], value: DraftValue): DraftGroup {
  const [head, ...rest] = path;
  if (head === undefined) return draft;
  if (rest.length === 0) return { ...draft, [head]: value };
  return { ...draft, [head]: setDraftValue(draft[head] as DraftGroup, rest, value) };
}

/**
 * Extract the field path from a 422 message such as "rest.pressure: must be between 0 and 250".
 * Indexes of ranges ("rotation.band[0]") are dropped, since a range has one message.
 * Returns null when the message does not start with a path.
 */
export function errorPath(message: string): string | null {
  const match = /^([A-Za-z0-9_.[\]]+):/.exec(message);
  return match ? (match[1] as string).replace(/\[\d+\]/g, "") : null;
}

// --- Time to alert -----------------------------------------------------------------------------

/** Alert limits of the sensors involved in scenarios. They mirror `shared/alerts.py`. */
export const ALERT_LIMITS = {
  /** S01 raises a warning above this value (°C). */
  temperature: 850,
  /** S02 raises a critical alert above this value (bar). */
  pressure: 200,
  /** S09 raises a warning above this value (RPM). */
  rotation: 3200,
  /** S10 raises a warning below this value (%). */
  reservoir: 15,
} as const;

/** Default interval between readings of the simulator, in seconds. */
export const CYCLE_SECONDS = 1.0;

const MAX_CYCLES = 100_000;

/** Scenarios that have an estimate. */
export type ScenarioName = "overheat" | "overpressure" | "overspeed" | "drain";

function number(data: SettingsGroup, ...path: string[]): number {
  let node: SettingsValue | SettingsGroup | undefined = data;
  for (const key of path) {
    if (node === undefined || node === null || typeof node === "number" || Array.isArray(node)) {
      return Number.NaN;
    }
    node = node[key];
  }
  return typeof node === "number" ? node : Number.NaN;
}

/**
 * Cycles until a value that moves toward a target crosses a limit from below.
 * Each cycle it moves by `fraction` of the distance, at most `bound`, as the engine does.
 * Returns 0 if it starts above the limit and null if it never crosses it.
 */
function cyclesAbove(
  start: number,
  target: number,
  fraction: number,
  bound: number,
  limit: number,
): number | null {
  if ([start, target, fraction, bound].some(Number.isNaN)) return null;
  let value = start;
  if (value > limit) return 0;
  for (let cycle = 1; cycle <= MAX_CYCLES; cycle += 1) {
    const delta = Math.max(-bound, Math.min(bound, fraction * (target - value)));
    if (Math.abs(delta) < 1e-9) return null;
    value += delta;
    if (value > limit) return cycle;
  }
  return null;
}

/**
 * Estimate how many cycles a scenario takes to raise its alert, or null if it never does.
 *
 * It is a rough estimate: it follows the engine without noise (which averages to zero) and
 * starts from a typical point: the correlation target at the middle of the normal rotation
 * band for temperature and rotation, the rest pressure for pressure, and a full reservoir
 * (the pump switch-off mark) for drain. Real runs vary with noise and with the machine status.
 */
export function cyclesToAlert(
  scenario: ScenarioName,
  parameters: Record<SectionName, SettingsGroup>,
): number | null {
  const follow = number(parameters.smoothing, "follow");
  const multiplier = number(parameters.scenarios, scenario, "multiplier");
  const band = parameters.rotation.band as [number, number] | undefined;
  const rotation = band ? (band[0] + band[1]) / 2 : Number.NaN;

  let result: number | null;
  switch (scenario) {
    case "overheat": {
      const start = lineTarget(
        number(parameters.correlation, "temperature", "base"),
        number(parameters.correlation, "temperature", "slope"),
        rotation,
      );
      result = cyclesAbove(
        start,
        number(parameters.scenarios, "overheat", "target"),
        follow,
        number(parameters.sensors, "S01", "step") * multiplier,
        ALERT_LIMITS.temperature,
      );
      break;
    }
    case "overpressure":
      result = cyclesAbove(
        number(parameters.rest, "pressure"),
        number(parameters.scenarios, "overpressure", "target"),
        follow,
        number(parameters.sensors, "S02", "step") * multiplier,
        ALERT_LIMITS.pressure,
      );
      break;
    case "overspeed":
      // The rotation moves straight to the target, with no smoothing.
      result = cyclesAbove(
        rotation,
        number(parameters.scenarios, "overspeed", "target"),
        1,
        number(parameters.sensors, "S09", "step") * multiplier,
        ALERT_LIMITS.rotation,
      );
      break;
    case "drain": {
      const start = number(parameters.reservoir, "refill_above");
      const fall = number(parameters.sensors, "S10", "step") * multiplier;
      result = start < ALERT_LIMITS.reservoir ? 0 : fall > 0 ? Math.floor((start - ALERT_LIMITS.reservoir) / fall) + 1 : null;
      break;
    }
  }
  return result !== null && Number.isNaN(result) ? null : result;
}

/** Describe an estimate in words, with cycles and seconds at the default interval. */
export function describeEstimate(cycles: number | null): string {
  if (cycles === null) return "Não chega a gerar alerta";
  if (cycles === 0) return "Já começa em alerta";
  const seconds = Math.round(cycles * CYCLE_SECONDS);
  return `${cycles} ${cycles === 1 ? "leitura" : "leituras"} (cerca de ${seconds} s com leituras a cada ${String(CYCLE_SECONDS).replace(".", ",")} s)`;
}
