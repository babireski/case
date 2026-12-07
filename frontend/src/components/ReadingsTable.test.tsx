import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ServerError, UnavailableError } from "../api/errors";
import type { Reading } from "../types";
import {
  fetchFilteredReadings,
  ReadingsTable,
  type FetchReadings,
  type ReadingsQuery,
} from "./ReadingsTable";

const ROWS: Reading[] = [
  { identifier: "S01", value: 350.5, timestamp: "2024-05-01T10:00:00Z", level: "NORMAL" },
  { identifier: "S04", value: "MAINTENANCE", timestamp: "2024-05-01T10:02:00Z", level: "WARNING" },
  { identifier: "S02", value: 240, timestamp: "2024-05-01T10:01:00Z", level: "CRITICAL" },
];

function source(rows: Reading[] = ROWS) {
  return vi.fn<FetchReadings>(async () => rows);
}

/** Sensor names in the order the rows are displayed. */
function sensorOrder(): string[] {
  const body = screen.getAllByRole("rowgroup")[1] as HTMLElement;
  return within(body)
    .getAllByRole("row")
    .map((row) => (within(row).getAllByRole("cell")[1] as HTMLElement).textContent ?? "");
}

function header(name: string): HTMLElement {
  return screen.getByRole("columnheader", { name: new RegExp(name) });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ReadingsTable", () => {
  it("shows a loading message and then the rows", async () => {
    render(<ReadingsTable fetchReadings={source()} />);
    expect(screen.getByText("Carregando…")).toBeInTheDocument();
    expect(await screen.findByText(/Temperatura/)).toBeInTheDocument();
    expect(screen.queryByText("Carregando…")).not.toBeInTheDocument();
  });

  it("shows level and status labels in Portuguese", async () => {
    render(<ReadingsTable fetchReadings={source()} />);
    await screen.findByText(/Temperatura/);
    const badges = Array.from(document.querySelectorAll(".badge")).map((b) => b.textContent);
    expect(badges.sort()).toEqual(["⚠ Atenção", "✖ Crítico", "✔ Normal"].sort());
    expect(screen.getByText("Manutenção")).toBeInTheDocument();
    expect(screen.queryByText("MAINTENANCE")).not.toBeInTheDocument();
  });

  it("sorts by timestamp descending at first and toggles direction by column", async () => {
    const user = userEvent.setup();
    render(<ReadingsTable fetchReadings={source()} />);
    await screen.findByText(/Temperatura/);
    expect(header("Horário")).toHaveAttribute("aria-sort", "descending");
    expect(sensorOrder()[0]).toMatch(/Status da máquina/);

    await user.click(screen.getByRole("button", { name: /Sensor/ }));
    expect(header("Sensor")).toHaveAttribute("aria-sort", "ascending");
    expect(header("Horário")).toHaveAttribute("aria-sort", "none");
    expect(sensorOrder().map((s) => s.slice(-3))).toEqual(["S01", "S02", "S04"]);

    await user.click(screen.getByRole("button", { name: /Sensor/ }));
    expect(header("Sensor")).toHaveAttribute("aria-sort", "descending");
    expect(sensorOrder().map((s) => s.slice(-3))).toEqual(["S04", "S02", "S01"]);
  });

  it("sorts by value and by level", async () => {
    const user = userEvent.setup();
    render(<ReadingsTable fetchReadings={source()} />);
    await screen.findByText(/Temperatura/);

    await user.click(screen.getByRole("button", { name: /Valor/ }));
    expect(sensorOrder().map((s) => s.slice(-3))).toEqual(["S02", "S01", "S04"]);

    await user.click(screen.getByRole("button", { name: /Nível/ }));
    expect(header("Nível")).toHaveAttribute("aria-sort", "ascending");
    expect(sensorOrder().map((s) => s.slice(-3))).toEqual(["S01", "S04", "S02"]);
    await user.click(screen.getByRole("button", { name: /Nível/ }));
    expect(sensorOrder().map((s) => s.slice(-3))).toEqual(["S02", "S04", "S01"]);

    await user.click(screen.getByRole("button", { name: /Horário/ }));
    expect(header("Horário")).toHaveAttribute("aria-sort", "ascending");
    expect(sensorOrder().map((s) => s.slice(-3))).toEqual(["S01", "S02", "S04"]);
  });

  it("sends the English codes, ISO dates and limit only when applied", async () => {
    const user = userEvent.setup();
    const fetchReadings = source();
    render(<ReadingsTable fetchReadings={fetchReadings} />);
    await screen.findByText(/Temperatura/);
    expect(fetchReadings).toHaveBeenCalledTimes(1);
    expect(fetchReadings.mock.calls[0]?.[0]).toEqual<ReadingsQuery>({ limit: 100 });

    await user.selectOptions(screen.getByLabelText("Sensor"), "S02");
    await user.selectOptions(screen.getByLabelText("Nível"), "Atenção");
    await user.selectOptions(screen.getByLabelText("Limite"), "500");
    fireEvent.change(screen.getByLabelText("De"), { target: { value: "2024-05-01T10:00" } });
    fireEvent.change(screen.getByLabelText("Até"), { target: { value: "2024-05-01T11:00" } });
    expect(fetchReadings).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "Aplicar" }));
    await waitFor(() => expect(fetchReadings).toHaveBeenCalledTimes(2));
    expect(fetchReadings.mock.calls[1]?.[0]).toEqual<ReadingsQuery>({
      sensor: "S02",
      level: "WARNING",
      from: new Date("2024-05-01T10:00").toISOString(),
      to: new Date("2024-05-01T11:00").toISOString(),
      limit: 500,
    });

    await user.click(screen.getByRole("button", { name: "Limpar" }));
    await waitFor(() => expect(fetchReadings).toHaveBeenCalledTimes(3));
    expect(fetchReadings.mock.calls[2]?.[0]).toEqual<ReadingsQuery>({ limit: 100 });
    expect(screen.getByLabelText("Sensor")).toHaveValue("");
  });

  it("offers the sensors and levels in Portuguese", () => {
    render(<ReadingsTable fetchReadings={source([])} />);
    expect(screen.getByRole("option", { name: "Temperatura (S01)" })).toHaveValue("S01");
    expect(screen.getByRole("option", { name: "Crítico" })).toHaveValue("CRITICAL");
    expect(screen.getByRole("option", { name: "Normal" })).toHaveValue("NORMAL");
  });

  it("shows the empty message when nothing matches", async () => {
    render(<ReadingsTable fetchReadings={source([])} />);
    expect(
      await screen.findByText("Nenhuma leitura encontrada para os filtros selecionados"),
    ).toBeInTheDocument();
  });

  it("shows an error message and does not throw", async () => {
    const fetchReadings = vi.fn<FetchReadings>().mockRejectedValue(new ServerError("x", 500));
    render(<ReadingsTable fetchReadings={fetchReadings} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Não foi possível carregar as leituras");
  });

  it("shows a specific message when the database is unavailable", async () => {
    const fetchReadings = vi.fn<FetchReadings>().mockRejectedValue(new UnavailableError("x"));
    render(<ReadingsTable fetchReadings={fetchReadings} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Banco de dados indisponível");
  });
});

describe("fetchFilteredReadings", () => {
  function stubFetch(rows: Reading[]) {
    const mock = vi.fn(async () => new Response(JSON.stringify(rows), { status: 200 }));
    vi.stubGlobal("fetch", mock);
    return mock;
  }

  function lastUrl(mock: ReturnType<typeof stubFetch>): URL {
    const call = mock.mock.calls[0] as unknown as [string];
    return new URL(call[0], "http://localhost");
  }

  it("uses /alerts for WARNING and filters the sensor locally", async () => {
    const mock = stubFetch(ROWS);
    const result = await fetchFilteredReadings({
      level: "WARNING",
      sensor: "S04",
      from: "2024-05-01T10:00:00.000Z",
      limit: 50,
    });
    const url = lastUrl(mock);
    expect(url.pathname).toBe("/api/alerts");
    expect(url.searchParams.get("level")).toBe("WARNING");
    expect(url.searchParams.get("from")).toBe("2024-05-01T10:00:00.000Z");
    expect(url.searchParams.get("limit")).toBe("50");
    expect(url.searchParams.has("sensor")).toBe(false);
    expect(result.map((r) => r.identifier)).toEqual(["S04"]);
  });

  it("uses /readings for NORMAL and filters the level locally", async () => {
    const mock = stubFetch(ROWS);
    const result = await fetchFilteredReadings({ level: "NORMAL", sensor: "S01", limit: 100 });
    const url = lastUrl(mock);
    expect(url.pathname).toBe("/api/readings");
    expect(url.searchParams.get("sensor")).toBe("S01");
    expect(url.searchParams.has("level")).toBe(false);
    expect(result.map((r) => r.level)).toEqual(["NORMAL"]);
  });

  it("uses /readings without a level", async () => {
    const mock = stubFetch(ROWS);
    const result = await fetchFilteredReadings({ limit: 100 });
    expect(lastUrl(mock).pathname).toBe("/api/readings");
    expect(result).toHaveLength(3);
  });
});
