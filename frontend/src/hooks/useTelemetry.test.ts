import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getLatest } from "../api/client";
import { NetworkError, UnauthorizedError, UnavailableError } from "../api/errors";
import { openStream, type StreamHandlers } from "../api/stream";
import type { Reading } from "../types";
import { useTelemetry } from "./useTelemetry";

vi.mock("../api/client", () => ({ getLatest: vi.fn() }));
vi.mock("../api/stream", () => ({ openStream: vi.fn() }));

interface Connection {
  handlers: StreamHandlers;
  end: () => void;
  fail: (error: unknown) => void;
}

const connections: Connection[] = [];
const getLatestMock = vi.mocked(getLatest);

function reading(identifier: Reading["identifier"], second: number, value = 1): Reading {
  return {
    identifier,
    value,
    timestamp: new Date(Date.UTC(2024, 0, 1, 0, 0, second)).toISOString(),
    level: "NORMAL",
  };
}

const OPTIONS = { pollIntervalMs: 3000, reconnectBaseMs: 5000, reconnectMaxMs: 30000, historyLimit: 5 };

function current(): Connection {
  return connections.at(-1)!;
}

async function flush() {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0);
  });
}

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

beforeEach(() => {
  vi.useFakeTimers();
  connections.length = 0;
  getLatestMock.mockReset();
  getLatestMock.mockResolvedValue([reading("S01", 10)]);
  vi.mocked(openStream).mockImplementation((handlers) => {
    return new Promise<void>((resolve, reject) => {
      connections.push({ handlers, end: resolve, fail: reject });
      handlers.signal?.addEventListener("abort", () => resolve());
    });
  });
});

afterEach(() => {
  vi.useRealTimers();
});

function open(hook: { current: unknown }) {
  void hook;
  act(() => {
    current().handlers.onOpen?.();
  });
}

describe("useTelemetry", () => {
  it("starts loading and becomes ok with the snapshot", async () => {
    const { result } = renderHook(() => useTelemetry(OPTIONS));
    expect(result.current.status).toBe("loading");
    open(result);
    expect(result.current.status).toBe("loading");
    act(() => current().handlers.onSnapshot?.([reading("S01", 1), reading("S02", 1)]));
    expect(result.current.status).toBe("ok");
    expect(result.current.database).toBe("ok");
    expect(Object.keys(result.current.latest)).toEqual(["S01", "S02"]);
    expect(result.current.lastUpdate).toBeInstanceOf(Date);
  });

  it("updates latest and keeps a bounded, deduplicated history", () => {
    const { result } = renderHook(() => useTelemetry(OPTIONS));
    open(result);
    act(() => current().handlers.onSnapshot?.([reading("S01", 1)]));
    act(() => {
      for (let i = 2; i <= 8; i++) current().handlers.onReading?.(reading("S01", i, i));
      current().handlers.onReading?.(reading("S01", 8, 8));
    });
    expect(result.current.latest.S01?.value).toBe(8);
    expect(result.current.history).toHaveLength(5);
    expect(result.current.history.at(-1)?.value).toBe(8);
    expect(result.current.history[0]?.value).toBe(4);
  });

  it("bounds the history per sensor so busy sensors do not evict the others", () => {
    const { result } = renderHook(() => useTelemetry(OPTIONS));
    open(result);
    act(() => {
      for (let i = 1; i <= 8; i++) {
        for (const id of ["S01", "S02", "S07", "S08", "S10"] as const) {
          current().handlers.onReading?.(reading(id, i, i));
        }
      }
    });
    for (const id of ["S01", "S02", "S07", "S08", "S10"]) {
      const values = result.current.history.filter((r) => r.identifier === id).map((r) => r.value);
      expect(values).toEqual([4, 5, 6, 7, 8]);
    }
    expect(result.current.history).toHaveLength(25);
  });

  it("goes degraded on the error event and back to ok on status", () => {
    const { result } = renderHook(() => useTelemetry(OPTIONS));
    open(result);
    act(() => current().handlers.onSnapshot?.([reading("S01", 1)]));
    act(() => current().handlers.onError?.("Banco de dados indisponível"));
    expect(result.current.status).toBe("degraded");
    expect(result.current.database).toBe("unavailable");
    expect(result.current.error).toBe("Banco de dados indisponível");
    act(() => current().handlers.onStatus?.("ok"));
    expect(result.current.status).toBe("ok");
    expect(result.current.database).toBe("ok");
    expect(result.current.error).toBeUndefined();
  });

  it("polls every 3 s when the stream fails and keeps the last data", async () => {
    const { result } = renderHook(() => useTelemetry(OPTIONS));
    open(result);
    act(() => current().handlers.onSnapshot?.([reading("S02", 1)]));
    act(() => current().fail(new NetworkError()));
    await flush();
    expect(getLatestMock).toHaveBeenCalledTimes(1);
    expect(result.current.status).toBe("degraded");
    expect(result.current.latest.S02).toBeDefined();
    expect(result.current.latest.S01).toBeDefined();
    await advance(3000);
    expect(getLatestMock).toHaveBeenCalledTimes(2);
    await advance(3000);
    expect(getLatestMock).toHaveBeenCalledTimes(3);
  });

  it("is offline when polling hits a network error and recovers when it works again", async () => {
    getLatestMock.mockRejectedValue(new NetworkError());
    const { result } = renderHook(() => useTelemetry(OPTIONS));
    act(() => current().fail(new NetworkError()));
    await flush();
    expect(result.current.status).toBe("offline");
    expect(result.current.error).toBe("API indisponível");
    getLatestMock.mockResolvedValue([reading("S01", 20)]);
    await advance(3000);
    expect(result.current.status).toBe("degraded");
    expect(result.current.error).toBeUndefined();
  });

  it("reports the database as unavailable on a 503", async () => {
    getLatestMock.mockRejectedValue(new UnavailableError("Banco de dados indisponível"));
    const { result } = renderHook(() => useTelemetry(OPTIONS));
    act(() => current().fail(new NetworkError()));
    await flush();
    expect(result.current.status).toBe("degraded");
    expect(result.current.database).toBe("unavailable");
    expect(result.current.error).toBe("Banco de dados indisponível");
  });

  it("retries the stream with backoff and stops polling when it reopens", async () => {
    const { result } = renderHook(() => useTelemetry(OPTIONS));
    act(() => current().fail(new NetworkError()));
    await flush();
    expect(connections).toHaveLength(1);
    await advance(5000);
    expect(connections).toHaveLength(2);
    act(() => current().fail(new NetworkError()));
    await advance(9999);
    expect(connections).toHaveLength(2);
    await advance(1);
    expect(connections).toHaveLength(3);

    open(result);
    act(() => current().handlers.onSnapshot?.([reading("S01", 30)]));
    expect(result.current.status).toBe("ok");
    const calls = getLatestMock.mock.calls.length;
    await advance(10000);
    expect(getLatestMock).toHaveBeenCalledTimes(calls);
  });

  it("falls back to polling when the server closes the stream", async () => {
    renderHook(() => useTelemetry(OPTIONS));
    act(() => current().end());
    await flush();
    expect(getLatestMock).toHaveBeenCalledTimes(1);
  });

  it("stops everything on 401 from the stream", async () => {
    const { result } = renderHook(() => useTelemetry(OPTIONS));
    act(() => current().fail(new UnauthorizedError("Token inválido")));
    await advance(60000);
    expect(getLatestMock).not.toHaveBeenCalled();
    expect(connections).toHaveLength(1);
    expect(result.current.status).toBe("offline");
  });

  it("stops everything on 401 while polling", async () => {
    getLatestMock.mockRejectedValue(new UnauthorizedError("Token inválido"));
    renderHook(() => useTelemetry(OPTIONS));
    act(() => current().fail(new NetworkError()));
    await advance(60000);
    expect(getLatestMock).toHaveBeenCalledTimes(1);
    expect(connections).toHaveLength(1);
  });

  it("aborts the stream and clears timers on unmount", async () => {
    const { unmount } = renderHook(() => useTelemetry(OPTIONS));
    const signal = current().handlers.signal!;
    act(() => current().fail(new NetworkError()));
    await flush();
    unmount();
    expect(signal.aborted).toBe(true);
    expect(vi.getTimerCount()).toBe(0);
    await advance(60000);
    expect(getLatestMock).toHaveBeenCalledTimes(1);
    expect(connections).toHaveLength(1);
  });

  it("refresh fetches the latest readings on demand", async () => {
    const { result } = renderHook(() => useTelemetry(OPTIONS));
    open(result);
    act(() => current().handlers.onSnapshot?.([reading("S02", 1)]));
    await act(async () => {
      await result.current.refresh();
    });
    expect(getLatestMock).toHaveBeenCalledTimes(1);
    expect(result.current.status).toBe("ok");
    expect(result.current.latest.S01).toBeDefined();
  });
});
