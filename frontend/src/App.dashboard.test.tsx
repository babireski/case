/** Dashboard integration: real hook and client, with the HTTP layer and the SSE stream stubbed. */
import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { openStream, type StreamHandlers } from "./api/stream";
import { getToken, setToken } from "./api/token";
import type { Reading } from "./types";

vi.mock("./api/stream", () => ({ openStream: vi.fn() }));

interface Connection {
  handlers: StreamHandlers;
  fail: (error: unknown) => void;
}

const connections: Connection[] = [];
const current = () => connections.at(-1)!;

type LatestReply = () => Response | Promise<Response>;
let latestReply: LatestReply;
let latestCalls = 0;

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function reading(identifier: Reading["identifier"], value: Reading["value"], level: Reading["level"] = "NORMAL"): Reading {
  return { identifier, value, level, timestamp: new Date().toISOString() };
}

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

/** Opens the stream and delivers a snapshot. */
async function openWithSnapshot(readings: Reading[]) {
  act(() => {
    current().handlers.onOpen?.();
    current().handlers.onSnapshot?.(readings);
  });
  await advance(0);
}

/** Makes the stream fail so the hook falls back to polling. */
async function dropStream() {
  act(() => current().fail(new TypeError("down")));
  await advance(0);
}

beforeEach(() => {
  vi.useFakeTimers();
  sessionStorage.clear();
  setToken("abc", 3600);
  connections.length = 0;
  latestCalls = 0;
  latestReply = () => json([]);
  vi.mocked(openStream).mockImplementation((handlers) => {
    return new Promise<void>((resolve, reject) => {
      connections.push({ handlers, fail: reject });
      handlers.signal?.addEventListener("abort", () => resolve());
    });
  });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (String(url).includes("/readings/latest")) {
        latestCalls += 1;
        return latestReply();
      }
      return json([]);
    }),
  );
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("Dashboard", () => {
  it("shows a loading state before the first data", async () => {
    render(<App />);
    await advance(0);
    expect(screen.getByText(/Carregando…/)).toBeInTheDocument();
    expect(screen.getByText("Última atualização:", { exact: false })).toBeInTheDocument();
  });

  it("shows cards, last update time and a CRITICAL highlight from the stream", async () => {
    render(<App />);
    await openWithSnapshot([reading("S01", 99, "CRITICAL"), reading("S04", "RUNNING")]);
    expect(screen.queryByText(/Carregando…/)).not.toBeInTheDocument();
    expect(document.querySelector(".page-last-update time")).not.toBeNull();
    expect(screen.getByRole("alert", { name: "Alertas críticos ativos" })).toHaveTextContent("Crítico");
    expect(screen.getAllByText("Operando").length).toBeGreaterThan(0);
  });

  it("falls back to polling the API when the stream fails", async () => {
    latestReply = () => json([reading("S04", "MAINTENANCE", "WARNING")]);
    render(<App />);
    await dropStream();
    expect(latestCalls).toBe(1);
    expect(screen.getAllByText("Manutenção").length).toBeGreaterThan(0);
    await advance(3000);
    expect(latestCalls).toBe(2);
  });

  it("shows a banner on a network error without unmounting the screen, and removes it on recovery", async () => {
    latestReply = () => Promise.reject(new TypeError("Failed to fetch"));
    render(<App />);
    await openWithSnapshot([reading("S04", "RUNNING")]);
    const heading = screen.getByRole("heading", { level: 1, name: "Painel de Telemetria" });
    await dropStream();

    expect(screen.getByRole("alert")).toHaveTextContent("API indisponível");
    expect(screen.getByRole("heading", { level: 1, name: "Painel de Telemetria" })).toBe(heading);
    expect(screen.getAllByText("Operando").length).toBeGreaterThan(0);

    latestReply = () => json([reading("S04", "RUNNING")]);
    await advance(3000);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Painel de Telemetria" })).toBe(heading);
  });

  it("shows a banner on 503 without unmounting the screen, and removes it on recovery", async () => {
    latestReply = () => json({ detail: "Banco de dados indisponível" }, 503);
    render(<App />);
    await openWithSnapshot([reading("S04", "IDLE")]);
    const heading = screen.getByRole("heading", { level: 1, name: "Painel de Telemetria" });
    await dropStream();

    expect(screen.getByRole("alert")).toHaveTextContent("Banco de dados indisponível");
    expect(screen.getByRole("heading", { level: 1, name: "Painel de Telemetria" })).toBe(heading);
    expect(screen.getAllByText("Aguardando").length).toBeGreaterThan(0);

    latestReply = () => json([reading("S04", "IDLE")]);
    await advance(3000);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("redirects to the login page on a 401", async () => {
    latestReply = () => json({ detail: "Token inválido" }, 401);
    render(<App />);
    await dropStream();
    expect(getToken()).toBeNull();
    expect(screen.getByRole("button", { name: "Entrar" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sair" })).not.toBeInTheDocument();
  });
});
