/** Typed HTTP client of the telemetry API. */
import type {
  AggregatePoint,
  Reading,
  SectionDocument,
  SectionName,
  SensorId,
  SettingsDocument,
  SettingsGroup,
  SettingsSchema,
} from "../types";
import {
  NetworkError,
  ServerError,
  UnauthorizedError,
  UnavailableError,
  ValidationError,
  type ValidationDetail,
} from "./errors";
import { clearToken, getToken, setToken } from "./token";

/** Base URL of the API. Override with `VITE_API_BASE` (no trailing slash). */
export const BASE_URL: string = (import.meta.env.VITE_API_BASE as string | undefined) || "/api";

/** Time limit of a request, in milliseconds. */
export const REQUEST_TIMEOUT_MS = 8000;

type ParamValue = string | number | boolean | Date | null | undefined;

/** Query parameters. Undefined and null values are omitted; dates are sent as ISO 8601. */
export type Params = Record<string, ParamValue>;

/** Options of {@link request}. */
export interface RequestOptions {
  method?: "GET" | "POST" | "PUT";
  params?: Params;
  body?: unknown;
  signal?: AbortSignal;
  /** Send the `Authorization` header. Defaults to true. */
  authenticated?: boolean;
}

/** Period bounds shared by the list endpoints. */
export interface PeriodFilters {
  from?: Date | string;
  to?: Date | string;
  limit?: number;
}

/** Filters of `GET /readings`. */
export interface ReadingsFilters extends PeriodFilters {
  sensor?: SensorId;
}

/** Filters of `GET /alerts`. */
export interface AlertsFilters extends PeriodFilters {
  level?: "WARNING" | "CRITICAL";
}

/** Token issued on login. */
export interface Token {
  access_token: string;
  token_type: string;
  expires_in: number;
}

/** Response of `GET /health`. */
export interface Health {
  api: "ok";
  database: "ok" | "unavailable";
}

/** Serialize parameters with `URLSearchParams`, omitting undefined and null values. */
export function buildQuery(params: Params = {}): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null) continue;
    search.append(key, value instanceof Date ? value.toISOString() : String(value));
  }
  return search.toString();
}

async function readJson(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    return undefined;
  }
}

function describe(body: unknown, fallback: string): { message: string; details: ValidationDetail[] } {
  const detail = (body as { detail?: unknown } | undefined)?.detail;
  if (typeof detail === "string") return { message: detail, details: [] };
  if (Array.isArray(detail)) {
    const details = detail as ValidationDetail[];
    const text = details
      .map((item) => item.msg)
      .filter((msg): msg is string => typeof msg === "string")
      .join("; ");
    return { message: text || fallback, details };
  }
  return { message: fallback, details: [] };
}

/** Map a failed response to a typed error. A 401 also clears the token. */
export async function toError(response: Response): Promise<Error> {
  const { message, details } = describe(await readJson(response), `Erro ${response.status}`);
  switch (response.status) {
    case 401:
      clearToken();
      return new UnauthorizedError(message);
    case 422:
      return new ValidationError(message, details);
    case 503:
      return new UnavailableError(message);
    default:
      return new ServerError(message, response.status);
  }
}

/**
 * Send a request and return the parsed JSON body.
 *
 * Failures are raised as typed errors: `NetworkError` (no response or timeout),
 * `UnauthorizedError` (401, which also clears the token), `ValidationError` (422),
 * `UnavailableError` (503) and `ServerError` (anything else). A caller abort is
 * rethrown unchanged.
 */
export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", params, body, signal, authenticated = true } = options;
  const query = buildQuery(params);
  const url = `${BASE_URL}${path}${query ? `?${query}` : ""}`;

  const headers: Record<string, string> = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (authenticated) {
    const token = getToken();
    if (token) headers.Authorization = `Bearer ${token}`;
  }

  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, REQUEST_TIMEOUT_MS);
  const forwardAbort = () => controller.abort();
  if (signal?.aborted) controller.abort();
  signal?.addEventListener("abort", forwardAbort, { once: true });

  try {
    let response: Response;
    try {
      response = await fetch(url, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: controller.signal,
      });
    } catch (error) {
      if (timedOut) throw new NetworkError("A API não respondeu a tempo", true);
      if (signal?.aborted) throw error;
      throw new NetworkError();
    }
    if (!response.ok) throw await toError(response);
    const data = await readJson(response);
    if (data === undefined) throw new ServerError("Resposta inválida da API", response.status);
    return data as T;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", forwardAbort);
  }
}

/** Sign in and store the token. */
export async function login(username: string, password: string): Promise<Token> {
  const token = await request<Token>("/authentication/login", {
    method: "POST",
    body: { username, password },
    authenticated: false,
  });
  setToken(token.access_token, token.expires_in);
  return token;
}

/** List readings, newest first as the API orders them. */
export function getReadings(filters: ReadingsFilters = {}, signal?: AbortSignal): Promise<Reading[]> {
  return request<Reading[]>("/readings", { params: { ...filters }, signal });
}

/** Latest reading of each sensor. */
export function getLatest(signal?: AbortSignal): Promise<Reading[]> {
  return request<Reading[]>("/readings/latest", { signal });
}

/** List alert readings (WARNING and CRITICAL). */
export function getAlerts(filters: AlertsFilters = {}, signal?: AbortSignal): Promise<Reading[]> {
  return request<Reading[]>("/alerts", { params: { ...filters }, signal });
}

/** Per-minute averages of a numeric sensor. */
export function getAggregate(
  sensor: SensorId,
  period: PeriodFilters = {},
  signal?: AbortSignal,
): Promise<AggregatePoint[]> {
  return request<AggregatePoint[]>("/readings/aggregate", {
    params: { sensor, ...period },
    signal,
  });
}

/** API and database state. Public: sends no token. */
export function getHealth(signal?: AbortSignal): Promise<Health> {
  return request<Health>("/health", { signal, authenticated: false });
}

/** Every section of the simulation parameters stored by the API. */
export function getSettings(signal?: AbortSignal): Promise<SettingsDocument> {
  return request<SettingsDocument>("/settings", { signal });
}

/** Labels, units, bounds and descriptions of every section and field. */
export function getSettingsSchema(signal?: AbortSignal): Promise<SettingsSchema> {
  return request<SettingsSchema>("/settings/schema", { signal });
}

/** Replace one section. A 422 raises a `ValidationError` whose message starts with the field path. */
export function putSection(
  section: SectionName,
  data: SettingsGroup,
  signal?: AbortSignal,
): Promise<SectionDocument> {
  return request<SectionDocument>(`/settings/${section}`, { method: "PUT", body: data, signal });
}

/** Restore one section to the values of the parameters file and return it. */
export function resetSection(section: SectionName, signal?: AbortSignal): Promise<SectionDocument> {
  return request<SectionDocument>(`/settings/${section}/reset`, { method: "POST", signal });
}
