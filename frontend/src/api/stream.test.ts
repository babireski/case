import { fetchEventSource, type FetchEventSourceInit } from "@microsoft/fetch-event-source";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { NetworkError, ServerError, UnauthorizedError, UnavailableError } from "./errors";
import { openStream } from "./stream";
import { getToken, setToken } from "./token";

vi.mock("@microsoft/fetch-event-source", () => ({ fetchEventSource: vi.fn() }));

const mocked = vi.mocked(fetchEventSource);

function lastInit(): FetchEventSourceInit {
  return mocked.mock.calls.at(-1)![1] as FetchEventSourceInit;
}

function response(status: number, type = "application/json", body: unknown = {}): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": type } });
}

beforeEach(() => {
  sessionStorage.clear();
  mocked.mockReset();
  mocked.mockResolvedValue(undefined);
});

describe("openStream", () => {
  it("sends the token in the header, keeps the stream when hidden and never puts it in the URL", async () => {
    setToken("abc", 60);
    await openStream({});
    const [url, init] = mocked.mock.calls[0]!;
    expect(String(url)).toMatch(/\/stream$/);
    expect(String(url)).not.toContain("abc");
    expect(init?.headers).toMatchObject({ Authorization: "Bearer abc" });
    expect(init?.openWhenHidden).toBe(true);
  });

  it("accepts a 200 event stream and calls onOpen", async () => {
    const onOpen = vi.fn();
    await openStream({ onOpen });
    await lastInit().onopen!(response(200, "text/event-stream"));
    expect(onOpen).toHaveBeenCalledOnce();
  });

  it("maps 401 to UnauthorizedError and clears the token", async () => {
    setToken("abc", 60);
    await openStream({});
    await expect(lastInit().onopen!(response(401, "application/json", { detail: "Token inválido" }))).rejects.toBeInstanceOf(
      UnauthorizedError,
    );
    expect(getToken()).toBeNull();
  });

  it("maps 503, other statuses and a wrong content type", async () => {
    await openStream({});
    const { onopen } = lastInit();
    await expect(onopen!(response(503))).rejects.toBeInstanceOf(UnavailableError);
    await expect(onopen!(response(500))).rejects.toBeInstanceOf(ServerError);
    await expect(onopen!(response(200, "text/html"))).rejects.toBeInstanceOf(ServerError);
  });

  it("stops the library retry loop by throwing from onerror", async () => {
    await openStream({});
    const { onerror } = lastInit();
    expect(() => onerror!(new TypeError("failed"))).toThrow(NetworkError);
    const typed = new UnavailableError("x");
    expect(() => onerror!(typed)).toThrow(typed);
  });

  it("dispatches events and ignores malformed data", async () => {
    const handlers = {
      onSnapshot: vi.fn(),
      onReading: vi.fn(),
      onError: vi.fn(),
      onStatus: vi.fn(),
      onClose: vi.fn(),
    };
    await openStream(handlers);
    const { onmessage, onclose } = lastInit();
    const reading = { identifier: "S01", value: 1, timestamp: "2024-01-01T00:00:00Z", level: "NORMAL" };
    onmessage!({ id: "", event: "snapshot", data: JSON.stringify([reading]), retry: undefined });
    onmessage!({ id: "", event: "reading", data: JSON.stringify(reading), retry: undefined });
    onmessage!({ id: "", event: "error", data: '{"detail":"Banco de dados indisponível"}', retry: undefined });
    onmessage!({ id: "", event: "status", data: '{"database":"ok"}', retry: undefined });
    onmessage!({ id: "", event: "reading", data: "not json", retry: undefined });
    onclose!();
    expect(handlers.onSnapshot).toHaveBeenCalledWith([reading]);
    expect(handlers.onReading).toHaveBeenCalledOnce();
    expect(handlers.onError).toHaveBeenCalledWith("Banco de dados indisponível");
    expect(handlers.onStatus).toHaveBeenCalledWith("ok");
    expect(handlers.onClose).toHaveBeenCalledOnce();
  });
});
