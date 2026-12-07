/** Live telemetry: server-sent events with a polling fallback. */
import { useCallback, useEffect, useRef, useState } from "react";
import { getLatest } from "../api/client";
import { NetworkError, UnauthorizedError, UnavailableError } from "../api/errors";
import { openStream } from "../api/stream";
import type { Reading, SensorId } from "../types";

/** Connection state. `degraded`: data still flows but the stream or the database is impaired. */
export type TelemetryStatus = "loading" | "ok" | "degraded" | "offline";

/** State exposed by {@link useTelemetry}. */
export interface TelemetryState {
  /** Latest reading of each sensor seen so far. */
  latest: Partial<Record<SensorId, Reading>>;
  /** Recent readings, oldest first, bounded by `historyLimit` per sensor. */
  history: Reading[];
  status: TelemetryStatus;
  /** Database state as last reported by the API. */
  database: "ok" | "unavailable" | "unknown";
  /** When data last arrived, or null before the first. */
  lastUpdate: Date | null;
  /** Message in Portuguese when something is wrong. */
  error?: string;
}

/** Timing and size knobs. Tests override them. */
export interface TelemetryOptions {
  /** Interval between polls while the stream is down. Default 3000. */
  pollIntervalMs?: number;
  /** First wait before reopening the stream; doubles on each failure. Default 5000. */
  reconnectBaseMs?: number;
  /** Longest wait before reopening the stream. Default 30000. */
  reconnectMaxMs?: number;
  /** Readings kept in `history` for each sensor. Default 600. */
  historyLimit?: number;
}

/** Result of {@link useTelemetry}. */
export interface TelemetryResult extends TelemetryState {
  /** Fetch the latest readings now, outside the polling schedule. */
  refresh: () => Promise<void>;
}

export const DEFAULT_POLL_INTERVAL_MS = 3000;
export const DEFAULT_RECONNECT_BASE_MS = 5000;
export const DEFAULT_RECONNECT_MAX_MS = 30000;
export const DEFAULT_HISTORY_LIMIT = 600;

const MSG_NETWORK = "API indisponível";
const MSG_DATABASE = "Banco de dados indisponível";
const MSG_SESSION = "Sessão expirada";

const INITIAL: TelemetryState = {
  latest: {},
  history: [],
  status: "loading",
  database: "unknown",
  lastUpdate: null,
};

/** Keep at most `limit` readings of each sensor (the newest), preserving the overall order. */
function trimPerSensor(history: Reading[], limit: number): Reading[] {
  const counts = new Map<string, number>();
  for (const r of history) counts.set(r.identifier, (counts.get(r.identifier) ?? 0) + 1);
  if (![...counts.values()].some((n) => n > limit)) return history;
  const excess = new Map([...counts].map(([id, n]) => [id, Math.max(0, n - limit)]));
  return history.filter((r) => {
    const left = excess.get(r.identifier) ?? 0;
    if (left > 0) {
      excess.set(r.identifier, left - 1);
      return false;
    }
    return true;
  });
}

function mergeReadings(state: TelemetryState, readings: Reading[], limit: number): TelemetryState {
  if (readings.length === 0) return state;
  const latest = { ...state.latest };
  let history = state.history;
  const known = new Set(history.map((r) => `${r.identifier}|${r.timestamp}`));
  for (const reading of readings) {
    const current = latest[reading.identifier];
    if (!current || Date.parse(reading.timestamp) >= Date.parse(current.timestamp)) {
      latest[reading.identifier] = reading;
    }
    const key = `${reading.identifier}|${reading.timestamp}`;
    if (known.has(key)) continue;
    known.add(key);
    history = [...history, reading];
  }
  history = trimPerSensor(history, limit);
  return { ...state, latest, history, lastUpdate: new Date() };
}

/**
 * Subscribe to the telemetry stream.
 *
 * Opens the SSE stream. When it fails, polls `GET /readings/latest` every few seconds and
 * keeps trying to reopen the stream with backoff; once it reopens, polling stops. The last
 * data stays visible in every state. A 401 clears the token (the app then returns to the
 * login) and stops all activity. Nothing is thrown into React.
 */
export function useTelemetry(options: TelemetryOptions = {}): TelemetryResult {
  const {
    pollIntervalMs = DEFAULT_POLL_INTERVAL_MS,
    reconnectBaseMs = DEFAULT_RECONNECT_BASE_MS,
    reconnectMaxMs = DEFAULT_RECONNECT_MAX_MS,
    historyLimit = DEFAULT_HISTORY_LIMIT,
  } = options;

  const [state, setState] = useState<TelemetryState>(INITIAL);
  const refreshRef = useRef<() => Promise<void>>(() => Promise.resolve());

  useEffect(() => {
    let stopped = false;
    let attempt = 0;
    let polling = false;
    let streamLive = false;
    let streamController: AbortController | null = null;
    let pollController: AbortController | null = null;
    let pollTimer: ReturnType<typeof setTimeout> | undefined;
    let reconnectTimer: ReturnType<typeof setTimeout> | undefined;

    const update = (change: (current: TelemetryState) => TelemetryState) => {
      if (!stopped) setState(change);
    };

    const stopPolling = () => {
      polling = false;
      clearTimeout(pollTimer);
      pollTimer = undefined;
      pollController?.abort();
      pollController = null;
    };

    const stopAll = () => {
      stopped = true;
      stopPolling();
      clearTimeout(reconnectTimer);
      reconnectTimer = undefined;
      streamController?.abort();
      streamController = null;
    };

    const endSession = () => {
      const wasStopped = stopped;
      stopAll();
      if (!wasStopped) {
        setState((s) => ({ ...s, status: "offline", error: MSG_SESSION }));
      }
    };

    const pollOnce = async (): Promise<void> => {
      const controller = new AbortController();
      pollController = controller;
      try {
        const readings = await getLatest(controller.signal);
        if (controller.signal.aborted) return;
        update((s) => ({
          ...mergeReadings(s, readings, historyLimit),
          status: streamLive ? s.status : "degraded",
          database: "ok",
          error: undefined,
        }));
      } catch (error) {
        if (controller.signal.aborted || stopped) return;
        if (error instanceof UnauthorizedError) {
          endSession();
        } else if (error instanceof UnavailableError) {
          update((s) => ({ ...s, status: "degraded", database: "unavailable", error: MSG_DATABASE }));
        } else if (error instanceof NetworkError) {
          update((s) => ({ ...s, status: "offline", error: MSG_NETWORK }));
        } else {
          update((s) => ({
            ...s,
            status: "degraded",
            error: error instanceof Error ? error.message : MSG_NETWORK,
          }));
        }
      }
    };

    const schedulePoll = () => {
      pollTimer = setTimeout(async () => {
        if (!polling || stopped) return;
        await pollOnce();
        if (polling && !stopped) schedulePoll();
      }, pollIntervalMs);
    };

    const startPolling = () => {
      if (polling || stopped) return;
      polling = true;
      void pollOnce().then(() => {
        if (polling && !stopped) schedulePoll();
      });
    };

    const scheduleReconnect = () => {
      clearTimeout(reconnectTimer);
      const delay = Math.min(reconnectBaseMs * 2 ** attempt, reconnectMaxMs);
      attempt += 1;
      reconnectTimer = setTimeout(connect, delay);
    };

    const handleDrop = (controller: AbortController, error?: unknown) => {
      if (stopped || controller !== streamController || controller.signal.aborted) return;
      streamLive = false;
      if (error instanceof UnauthorizedError) {
        endSession();
        return;
      }
      if (error instanceof UnavailableError) {
        update((s) => ({ ...s, database: "unavailable", error: MSG_DATABASE }));
      }
      startPolling();
      scheduleReconnect();
    };

    function connect() {
      if (stopped) return;
      const controller = new AbortController();
      streamController = controller;
      const live = () => !stopped && streamController === controller;
      openStream({
        signal: controller.signal,
        onOpen: () => {
          if (!live()) return;
          attempt = 0;
          streamLive = true;
          stopPolling();
          update((s) => (s.status === "loading" ? s : { ...s, status: "ok", error: undefined }));
        },
        onSnapshot: (readings) => {
          if (!live()) return;
          update((s) => ({
            ...mergeReadings(s, readings, historyLimit),
            status: "ok",
            database: "ok",
            error: undefined,
            lastUpdate: s.lastUpdate && readings.length === 0 ? s.lastUpdate : new Date(),
          }));
        },
        onReading: (reading) => {
          if (!live()) return;
          update((s) => mergeReadings(s, [reading], historyLimit));
        },
        onError: (detail) => {
          if (!live()) return;
          update((s) => ({ ...s, status: "degraded", database: "unavailable", error: detail || MSG_DATABASE }));
        },
        onStatus: (database) => {
          if (!live() || database !== "ok") return;
          update((s) => ({ ...s, status: "ok", database: "ok", error: undefined }));
        },
      }).then(
        () => handleDrop(controller),
        (error: unknown) => handleDrop(controller, error),
      );
    }

    refreshRef.current = async () => {
      if (!stopped) await pollOnce();
    };

    connect();
    return () => {
      stopAll();
    };
  }, [pollIntervalMs, reconnectBaseMs, reconnectMaxMs, historyLimit]);

  const refresh = useCallback(() => refreshRef.current(), []);
  return { ...state, refresh };
}
