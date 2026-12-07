import { useEffect, useId, useMemo, useRef, useState, type FormEvent } from "react";
import { getAlerts, getReadings } from "../api/client";
import { UnavailableError } from "../api/errors";
import type { Level, Reading, SensorId } from "../types";
import { levelLabel } from "../utils/labels";
import {
  filterReadings,
  formatValue,
  levelToClass,
  sortReadings,
  type SortDirection,
  type SortKey,
} from "../utils/readings";
import { SENSOR_IDS, SENSORS } from "../utils/sensors";
import "./ReadingsTable.css";

/** Filters sent to the data source. Codes are the English ones used by the API; dates are ISO 8601 UTC. */
export interface ReadingsQuery {
  sensor?: SensorId;
  level?: Level;
  from?: string;
  to?: string;
  limit: number;
}

/** Function that loads the readings for a query. */
export type FetchReadings = (query: ReadingsQuery, signal?: AbortSignal) => Promise<Reading[]>;

/** Props of {@link ReadingsTable}. */
export interface ReadingsTableProps {
  /** Data source. Defaults to {@link fetchFilteredReadings}, which queries the API. */
  fetchReadings?: FetchReadings;
  /**
   * Live readings (any order) delivered by the telemetry stream. While no search is
   * active, new ones are merged into the table as they arrive.
   */
  live?: Reading[];
}

/** Page sizes offered to the user. */
export const LIMIT_OPTIONS = [50, 100, 500] as const;

const DEFAULT_LIMIT = 100;

/**
 * Query the API for a {@link ReadingsQuery}.
 * WARNING and CRITICAL use `/alerts` (which has no sensor filter, so the sensor is
 * applied here); NORMAL and no level use `/readings`, with NORMAL applied here
 * because `/alerts` does not accept it.
 */
export const fetchFilteredReadings: FetchReadings = async (query, signal) => {
  const { sensor, level, from, to, limit } = query;
  if (level === "WARNING" || level === "CRITICAL") {
    const rows = await getAlerts({ level, from, to, limit }, signal);
    return filterReadings(rows, { sensor });
  }
  const rows = await getReadings({ sensor, from, to, limit }, signal);
  return level ? filterReadings(rows, { level }) : rows;
};

/**
 * Merge live readings into `rows`: drop duplicates (same sensor and timestamp), keep the
 * newest `limit` by timestamp. Returns `rows` itself when nothing new arrived.
 */
export function mergeLive(rows: Reading[], live: Reading[], limit: number): Reading[] {
  const known = new Set(rows.map((r) => `${r.identifier}|${r.timestamp}`));
  const fresh = live.filter((r) => !known.has(`${r.identifier}|${r.timestamp}`));
  if (fresh.length === 0) return rows;
  const time = (r: Reading) => {
    const t = Date.parse(r.timestamp);
    return Number.isNaN(t) ? -Infinity : t;
  };
  return [...rows, ...fresh].sort((a, b) => time(b) - time(a)).slice(0, limit);
}

/** True when any of the search fields (not the page size) is set. */
function hasFilters(f: { sensor?: unknown; level?: unknown; from?: unknown; to?: unknown }): boolean {
  return Boolean(f.sensor || f.level || f.from || f.to);
}

const LEVEL_ICONS: Record<string, string> = { NORMAL: "✔", WARNING: "⚠", CRITICAL: "✖" };

const LEVEL_OPTIONS: { value: Level; label: string }[] = [
  { value: "NORMAL", label: levelLabel("NORMAL") },
  { value: "WARNING", label: levelLabel("WARNING") },
  { value: "CRITICAL", label: levelLabel("CRITICAL") },
];

const COLUMNS: { key: SortKey; label: string }[] = [
  { key: "timestamp", label: "Horário" },
  { key: "identifier", label: "Sensor" },
  { key: "value", label: "Valor" },
  { key: "level", label: "Nível" },
];

interface Draft {
  sensor: string;
  level: string;
  from: string;
  to: string;
  limit: number;
}

const EMPTY_DRAFT: Draft = { sensor: "", level: "", from: "", to: "", limit: DEFAULT_LIMIT };

/** ISO UTC string of a `datetime-local` value (local time), or undefined when empty or invalid. */
function toIso(local: string): string | undefined {
  if (!local) return undefined;
  const date = new Date(local);
  return Number.isNaN(date.getTime()) ? undefined : date.toISOString();
}

function toQuery(draft: Draft): ReadingsQuery {
  return {
    sensor: (draft.sensor || undefined) as SensorId | undefined,
    level: (draft.level || undefined) as Level | undefined,
    from: toIso(draft.from),
    to: toIso(draft.to),
    limit: draft.limit,
  };
}

function formatTime(timestamp: string): string {
  const date = new Date(timestamp);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString("pt-BR");
}

function errorMessage(error: unknown): string {
  return error instanceof UnavailableError
    ? "Banco de dados indisponível"
    : "Não foi possível carregar as leituras";
}

type Load =
  | { state: "loading" }
  | { state: "error"; message: string }
  | { state: "ready"; rows: Reading[] };

/**
 * Table of readings with sortable columns and filters by sensor, period and level.
 * Filters are applied with the "Aplicar" button and sent to the data source with
 * English codes; sorting is done locally. Loading, error and empty states are
 * shown inside the table area.
 *
 * With no filter set or applied, new `live` readings are merged in automatically. Any
 * filter (typed or applied) freezes the rows; clearing the filters reloads and resumes.
 */
export function ReadingsTable({ fetchReadings = fetchFilteredReadings, live }: ReadingsTableProps) {
  const id = useId();
  const [draft, setDraft] = useState<Draft>(EMPTY_DRAFT);
  const [applied, setApplied] = useState<ReadingsQuery>(() => toQuery(EMPTY_DRAFT));
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [sort, setSort] = useState<{ key: SortKey; direction: SortDirection }>({
    key: "timestamp",
    direction: "descending",
  });

  const [generation, setGeneration] = useState(0);
  const searching = hasFilters(draft) || hasFilters(applied);
  const liveRef = useRef(live);
  liveRef.current = live;

  useEffect(() => {
    const controller = new AbortController();
    setLoad({ state: "loading" });
    fetchReadings(applied, controller.signal).then(
      (rows) => {
        if (controller.signal.aborted) return;
        const extra = liveRef.current;
        setLoad({
          state: "ready",
          rows: extra && !hasFilters(applied) ? mergeLive(rows, extra, applied.limit) : rows,
        });
      },
      (error: unknown) => {
        if (!controller.signal.aborted) setLoad({ state: "error", message: errorMessage(error) });
      },
    );
    return () => controller.abort();
  }, [applied, fetchReadings, generation]);

  useEffect(() => {
    if (searching || !live || live.length === 0) return;
    setLoad((current) => {
      if (current.state !== "ready") return current;
      const rows = mergeLive(current.rows, live, applied.limit);
      return rows === current.rows ? current : { state: "ready", rows };
    });
  }, [live, searching, applied.limit]);

  const rows = useMemo(
    () => (load.state === "ready" ? sortReadings(load.rows, sort.key, sort.direction) : []),
    [load, sort],
  );

  function update<K extends keyof Draft>(key: K, value: Draft[K]) {
    const next = { ...draft, [key]: value };
    setDraft(next);
    // Emptying the last filter by hand ends the search: reload to catch up.
    if (hasFilters(draft) && !hasFilters(next) && !hasFilters(applied)) setGeneration((g) => g + 1);
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    setApplied(toQuery(draft));
  }

  function clear() {
    setDraft(EMPTY_DRAFT);
    setApplied(toQuery(EMPTY_DRAFT));
  }

  function toggleSort(key: SortKey) {
    setSort((current) =>
      current.key === key
        ? { key, direction: current.direction === "ascending" ? "descending" : "ascending" }
        : { key, direction: "ascending" },
    );
  }

  return (
    <section className="card readings-table" aria-labelledby={`${id}-title`}>
      <h2 className="card-title" id={`${id}-title`}>
        Leituras
      </h2>

      <p className="readings-table__mode" aria-live="polite">
        {searching ? "Atualização pausada durante a pesquisa" : "Atualização automática"}
      </p>

      <form className="readings-table__filters" onSubmit={submit} aria-label="Filtros de leituras">
        <label className="readings-table__field">
          Sensor
          <select value={draft.sensor} onChange={(e) => update("sensor", e.target.value)}>
            <option value="">Todos</option>
            {SENSOR_IDS.map((sensor) => (
              <option key={sensor} value={sensor}>
                {SENSORS[sensor].name} ({sensor})
              </option>
            ))}
          </select>
        </label>
        <label className="readings-table__field">
          Nível
          <select value={draft.level} onChange={(e) => update("level", e.target.value)}>
            <option value="">Todos</option>
            {LEVEL_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
        <label className="readings-table__field">
          De
          <input
            type="datetime-local"
            value={draft.from}
            onChange={(e) => update("from", e.target.value)}
          />
        </label>
        <label className="readings-table__field">
          Até
          <input type="datetime-local" value={draft.to} onChange={(e) => update("to", e.target.value)} />
        </label>
        <label className="readings-table__field">
          Limite
          <select value={draft.limit} onChange={(e) => update("limit", Number(e.target.value))}>
            {LIMIT_OPTIONS.map((limit) => (
              <option key={limit} value={limit}>
                {limit}
              </option>
            ))}
          </select>
        </label>
        <div className="readings-table__actions">
          <button type="submit" className="button">
            Aplicar
          </button>
          <button type="button" className="button" onClick={clear}>
            Limpar
          </button>
        </div>
      </form>

      <div className="readings-table__scroll">
        <table className="readings-table__table">
          <thead>
            <tr>
              {COLUMNS.map((column) => (
                <th
                  key={column.key}
                  scope="col"
                  aria-sort={sort.key === column.key ? sort.direction : "none"}
                >
                  <button type="button" className="readings-table__sort" onClick={() => toggleSort(column.key)}>
                    {column.label}
                    <span aria-hidden="true" className="readings-table__arrow">
                      {sort.key === column.key ? (sort.direction === "ascending" ? "▲" : "▼") : "↕"}
                    </span>
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <tr key={`${row.identifier}-${row.timestamp}-${index}`}>
                <td>
                  <time dateTime={row.timestamp}>{formatTime(row.timestamp)}</time>
                </td>
                <td>
                  {Object.hasOwn(SENSORS, row.identifier) ? SENSORS[row.identifier].name : row.identifier}{" "}
                  <span className="readings-table__id">{row.identifier}</span>
                </td>
                <td className="readings-table__value">{formatValue(row)}</td>
                <td>
                  <span className={`badge ${levelToClass(row.level)}`}>
                    <span aria-hidden="true">
                      {Object.hasOwn(LEVEL_ICONS, row.level) ? LEVEL_ICONS[row.level] : "?"}
                    </span>{" "}
                    {levelLabel(row.level)}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {load.state === "loading" && (
          <p className="readings-table__message" role="status">
            Carregando…
          </p>
        )}
        {load.state === "error" && (
          <p className="readings-table__message form-error" role="alert">
            {load.message}
          </p>
        )}
        {load.state === "ready" && rows.length === 0 && (
          <p className="readings-table__message" role="status">
            Nenhuma leitura encontrada para os filtros selecionados
          </p>
        )}
      </div>
    </section>
  );
}
