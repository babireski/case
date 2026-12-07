import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  buildQuery,
  getAggregate,
  getAlerts,
  getHealth,
  getLatest,
  getReadings,
  login,
  REQUEST_TIMEOUT_MS,
} from "./client";
import {
  NetworkError,
  ServerError,
  UnauthorizedError,
  UnavailableError,
  ValidationError,
} from "./errors";
import { getToken, onTokenCleared, setToken } from "./token";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const fetchMock = vi.fn();

beforeEach(() => {
  sessionStorage.clear();
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

function lastCall(): { url: string; init: RequestInit } {
  const [url, init] = fetchMock.mock.calls.at(-1) as [string, RequestInit];
  return { url, init };
}

describe("buildQuery", () => {
  it("omits undefined values and formats dates as ISO strings", () => {
    const query = buildQuery({
      sensor: "S01",
      limit: 5,
      level: undefined,
      from: new Date("2024-01-02T03:04:05.000Z"),
    });
    expect(query).toBe("sensor=S01&limit=5&from=2024-01-02T03%3A04%3A05.000Z");
  });
});

describe("request", () => {
  it("sends the bearer token and serializes the parameters", async () => {
    setToken("abc", 60);
    fetchMock.mockResolvedValue(jsonResponse([]));
    await getReadings({ sensor: "S02", limit: 10, to: new Date("2024-01-01T00:00:00Z") });
    const { url, init } = lastCall();
    expect(url).toBe("/api/readings?sensor=S02&limit=10&to=2024-01-01T00%3A00%3A00.000Z");
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer abc");
  });

  it("calls the other data endpoints", async () => {
    setToken("abc", 60);
    fetchMock.mockImplementation(() => Promise.resolve(jsonResponse([])));
    await getLatest();
    expect(lastCall().url).toBe("/api/readings/latest");
    await getAlerts({ level: "CRITICAL" });
    expect(lastCall().url).toBe("/api/alerts?level=CRITICAL");
    await getAggregate("S01", { limit: 30 });
    expect(lastCall().url).toBe("/api/readings/aggregate?sensor=S01&limit=30");
  });

  it("sends no Authorization header to the health endpoint", async () => {
    setToken("abc", 60);
    fetchMock.mockResolvedValue(jsonResponse({ api: "ok", database: "ok" }));
    await expect(getHealth()).resolves.toEqual({ api: "ok", database: "ok" });
    expect(lastCall().init.headers).not.toHaveProperty("Authorization");
  });

  it.each([
    [401, UnauthorizedError],
    [422, ValidationError],
    [503, UnavailableError],
    [500, ServerError],
  ])("maps status %i to the typed error", async (status, type) => {
    fetchMock.mockResolvedValue(jsonResponse({ detail: "Mensagem do servidor" }, status));
    const error = await getLatest().catch((e: unknown) => e);
    expect(error).toBeInstanceOf(type);
    expect((error as Error).message).toBe("Mensagem do servidor");
  });

  it("keeps the 422 detail list", async () => {
    const detail = [{ loc: ["query", "limit"], msg: "valor inválido", type: "x" }];
    fetchMock.mockResolvedValue(jsonResponse({ detail }, 422));
    const error = (await getReadings().catch((e: unknown) => e)) as ValidationError;
    expect(error.details).toEqual(detail);
    expect(error.message).toBe("valor inválido");
  });

  it("clears the token and notifies on 401", async () => {
    setToken("abc", 60);
    const listener = vi.fn();
    const unsubscribe = onTokenCleared(listener);
    fetchMock.mockResolvedValue(jsonResponse({ detail: "Token expirado" }, 401));
    await expect(getLatest()).rejects.toBeInstanceOf(UnauthorizedError);
    unsubscribe();
    expect(getToken()).toBeNull();
    expect(listener).toHaveBeenCalledTimes(1);
  });

  it("raises NetworkError when fetch rejects", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    await expect(getLatest()).rejects.toBeInstanceOf(NetworkError);
  });

  it("raises NetworkError when the request times out", async () => {
    vi.useFakeTimers();
    fetchMock.mockImplementation(
      (_url: string, init: RequestInit) =>
        new Promise((_resolve, reject) => {
          init.signal?.addEventListener("abort", () => reject(new DOMException("", "AbortError")));
        }),
    );
    const result = getLatest().catch((e: unknown) => e);
    await vi.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS);
    const error = await result;
    expect(error).toBeInstanceOf(NetworkError);
    expect((error as NetworkError).timedOut).toBe(true);
  });

  it("rethrows a caller abort unchanged", async () => {
    const controller = new AbortController();
    fetchMock.mockImplementation(
      (_url: string, init: RequestInit) =>
        new Promise((_resolve, reject) => {
          init.signal?.addEventListener("abort", () => reject(new DOMException("", "AbortError")));
        }),
    );
    const result = getLatest(controller.signal).catch((e: unknown) => e);
    controller.abort();
    const error = await result;
    expect(error).not.toBeInstanceOf(NetworkError);
    expect((error as DOMException).name).toBe("AbortError");
  });
});

describe("login", () => {
  it("posts the credentials and stores the token", async () => {
    fetchMock.mockResolvedValue(
      jsonResponse({ access_token: "tok", token_type: "bearer", expires_in: 900 }),
    );
    await login("admin", "segredo");
    const { url, init } = lastCall();
    expect(url).toBe("/api/authentication/login");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({ username: "admin", password: "segredo" });
    expect(getToken()).toBe("tok");
  });

  it("raises UnauthorizedError on bad credentials and stores nothing", async () => {
    fetchMock.mockResolvedValue(jsonResponse({ detail: "Credenciais inválidas" }, 401));
    await expect(login("a", "b")).rejects.toBeInstanceOf(UnauthorizedError);
    expect(getToken()).toBeNull();
  });
});

describe("token", () => {
  it("returns null once expired", () => {
    setToken("abc", 10, 1_000);
    expect(getToken(10_999)).toBe("abc");
    expect(getToken(11_000)).toBeNull();
  });
});
