import type { Level, Status } from "../types";

/** Portuguese label of each alert level. */
export const LEVEL_LABELS: Record<Level, string> = {
  NORMAL: "Normal",
  WARNING: "Atenção",
  CRITICAL: "Crítico",
};

/** Portuguese label of each machine status. */
export const STATUS_LABELS: Record<Status, string> = {
  RUNNING: "Operando",
  IDLE: "Aguardando",
  MAINTENANCE: "Manutenção",
  FAILURE: "Falha",
};

function lookup(labels: Record<string, string>, code: string): string {
  return Object.hasOwn(labels, code) ? (labels[code] as string) : code;
}

/** Portuguese label of an alert level, or the code itself when unknown. */
export function levelLabel(code: string): string {
  return lookup(LEVEL_LABELS, code);
}

/** Portuguese label of a machine status, or the code itself when unknown. */
export function statusLabel(code: string): string {
  return lookup(STATUS_LABELS, code);
}
