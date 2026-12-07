/** Client of the server-sent events stream of new readings (`GET /stream`). */
import { fetchEventSource } from "@microsoft/fetch-event-source";
import type { Reading } from "../types";
import { BASE_URL, toError } from "./client";
import { ApiError, NetworkError, ServerError } from "./errors";
import { getToken } from "./token";

/** Callbacks of {@link openStream}. */
export interface StreamHandlers {
  /** Latest reading of each sensor, sent once when the stream opens. */
  onSnapshot?: (readings: Reading[]) => void;
  /** One new reading. */
  onReading?: (reading: Reading) => void;
  /** The API reported that its database failed (`error` event). The stream stays open. */
  onError?: (detail: string) => void;
  /** The database answers again (`status` event). */
  onStatus?: (database: string) => void;
  /** The server accepted the connection. */
  onOpen?: () => void;
  /** The server ended the stream. */
  onClose?: () => void;
  /** Closes the stream. */
  signal?: AbortSignal;
}

function parse(data: string): unknown {
  try {
    return JSON.parse(data);
  } catch {
    return undefined;
  }
}

/**
 * Open the stream and resolve when it ends: closed by the server or aborted through `signal`.
 *
 * The promise rejects with a typed error when the connection cannot be kept: `UnauthorizedError`
 * (401, which also clears the token, see `toError`), `UnavailableError` (503), `ServerError`
 * (other status or a body that is not an event stream) or `NetworkError`. The library's own
 * retry loop is disabled: the caller decides when to reconnect. The stream stays open while the
 * tab is hidden.
 */
export function openStream(handlers: StreamHandlers): Promise<void> {
  const { signal } = handlers;
  const headers: Record<string, string> = { Accept: "text/event-stream" };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;

  return fetchEventSource(`${BASE_URL}/stream`, {
    signal,
    headers,
    openWhenHidden: true,
    async onopen(response) {
      const type = response.headers.get("content-type") ?? "";
      if (response.ok && type.includes("text/event-stream")) {
        handlers.onOpen?.();
        return;
      }
      if (response.ok) throw new ServerError("Resposta inválida da API", response.status);
      throw await toError(response);
    },
    onmessage(message) {
      const payload = parse(message.data);
      switch (message.event) {
        case "snapshot":
          if (Array.isArray(payload)) handlers.onSnapshot?.(payload as Reading[]);
          break;
        case "reading":
          if (payload && typeof payload === "object") handlers.onReading?.(payload as Reading);
          break;
        case "error": {
          const detail = (payload as { detail?: unknown } | undefined)?.detail;
          handlers.onError?.(typeof detail === "string" ? detail : "Banco de dados indisponível");
          break;
        }
        case "status": {
          const database = (payload as { database?: unknown } | undefined)?.database;
          if (typeof database === "string") handlers.onStatus?.(database);
          break;
        }
        default:
          break;
      }
    },
    onclose() {
      handlers.onClose?.();
    },
    onerror(error: unknown) {
      // Throwing stops the library's retry loop and rejects the promise.
      throw error instanceof ApiError ? error : new NetworkError();
    },
  });
}
