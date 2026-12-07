import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import fc from "fast-check";
import { describe, expect, it } from "vitest";
import type { Reading, ReadingValue, SensorId } from "../types";
import { HistoryChart, toChartData } from "./HistoryChart";

function reading(identifier: SensorId, value: ReadingValue, second: number): Reading {
  const timestamp = new Date(Date.UTC(2025, 0, 1, 12, 0, second)).toISOString();
  return { identifier, value, timestamp, level: "NORMAL" };
}

describe("toChartData", () => {
  it("keeps only the selected sensor, in order", () => {
    const history = [
      reading("S01", 100, 0),
      reading("S02", 5, 1),
      reading("S01", 110, 2),
    ];
    expect(toChartData(history, "S01").map((p) => p.value)).toEqual([100, 110]);
  });

  it("keeps the last points up to the limit", () => {
    const history = Array.from({ length: 10 }, (_, i) => reading("S01", i, i));
    expect(toChartData(history, "S01", 3).map((p) => p.value)).toEqual([7, 8, 9]);
  });

  it("maps S03 lists to three axes", () => {
    const [point] = toChartData([reading("S03", [0.1, 0.2, 0.3], 0)], "S03");
    expect(point).toMatchObject({ x: 0.1, y: 0.2, z: 0.3 });
  });

  it("ignores malformed values and timestamps", () => {
    const history = [
      reading("S01", "abc", 0),
      reading("S01", Number.NaN, 1),
      reading("S01", 90, 2),
      { ...reading("S01", 91, 3), timestamp: "not a date" },
      reading("S03", [0.1, 0.2], 4),
      reading("S03", 0.5, 5),
    ];
    expect(toChartData(history, "S01").map((p) => p.value)).toEqual([90]);
    expect(toChartData(history, "S03")).toEqual([]);
  });

  it("never returns more than the limit and preserves time order", () => {
    fc.assert(
      fc.property(
        fc.array(fc.double({ noNaN: true, noDefaultInfinity: true }), { maxLength: 60 }),
        fc.integer({ min: 1, max: 30 }),
        (values, limit) => {
          const history = values.map((v, i) => reading("S01", v, i));
          const data = toChartData(history, "S01", limit);
          expect(data.length).toBe(Math.min(values.length, limit));
          expect(data.map((p) => p.time)).toEqual([...data.map((p) => p.time)].sort((a, b) => a - b));
        },
      ),
    );
  });
});

describe("HistoryChart", () => {
  const history = [reading("S01", 300, 0), reading("S01", 310, 1), reading("S03", [0.1, 0.2, 0.3], 2)];

  // ResponsiveContainer measures its parent, which is 0x0 in jsdom. The component passes
  // an initial dimension, so the chart renders; the tests assert on the data attributes
  // of the plot wrapper instead of on SVG details.
  it("starts on temperature and switches to vibration", async () => {
    render(<HistoryChart history={history} />);
    const temperature = screen.getByRole("radio", { name: "Temperatura (S01)" });
    expect(temperature).toBeChecked();
    expect(screen.getByTestId("history-chart-plot")).toHaveAttribute("data-points", "2");

    await userEvent.click(screen.getByRole("radio", { name: "Vibração (S03)" }));
    const plot = screen.getByTestId("history-chart-plot");
    expect(plot).toHaveAttribute("data-sensor", "S03");
    expect(plot).toHaveAttribute("data-points", "1");
  });

  it("selects with the keyboard", async () => {
    render(<HistoryChart history={history} />);
    screen.getByRole("radio", { name: "Temperatura (S01)" }).focus();
    await userEvent.keyboard("{ArrowDown}");
    expect(screen.getByRole("radio", { name: "Vibração (S03)" })).toBeChecked();
  });

  it("shows a message when the selected sensor has no data", () => {
    render(<HistoryChart history={[reading("S03", [0, 0, 0], 0)]} />);
    expect(screen.getByText("Sem dados para o sensor selecionado")).toBeInTheDocument();
    expect(screen.queryByTestId("history-chart-plot")).not.toBeInTheDocument();
  });

  it("appends a new reading when the history grows", () => {
    const { rerender } = render(<HistoryChart history={history} />);
    expect(screen.getByTestId("history-chart-plot")).toHaveAttribute("data-points", "2");
    rerender(<HistoryChart history={[...history, reading("S01", 320, 3)]} />);
    expect(screen.getByTestId("history-chart-plot")).toHaveAttribute("data-points", "3");
  });
});
