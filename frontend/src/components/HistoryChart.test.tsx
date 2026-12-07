import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import fc from "fast-check";
import { describe, expect, it } from "vitest";
import type { Reading, ReadingValue, SensorId } from "../types";
import { ALERT_LIMITS } from "../utils/settings";
import { CHART_OPTIONS, HistoryChart, toChartData } from "./HistoryChart";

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

  it.each(["S02", "S07", "S08", "S10"] as const)("maps %s as a scalar series", (sensor) => {
    const history = [reading(sensor, 1.5, 0), reading("S01", 9, 1), reading(sensor, 2.5, 2)];
    expect(toChartData(history, sensor).map((p) => p.value)).toEqual([1.5, 2.5]);
  });

  it("maps S09 integer rotations as a scalar series", () => {
    const history = [reading("S09", 0, 0), reading("S01", 9, 1), reading("S09", 3600, 2)];
    expect(toChartData(history, "S09").map((p) => p.value)).toEqual([0, 3600]);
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
  const all = [
    reading("S01", 300, 0),
    reading("S02", 100, 0),
    reading("S03", [0.1, 0.2, 0.3], 0),
    reading("S07", 50, 0),
    reading("S08", 60, 0),
    reading("S09", 2000, 0),
    reading("S10", 80, 0),
  ];

  // ResponsiveContainer measures its parent, which is 0x0 in jsdom. The component passes
  // an initial dimension, so the chart renders; the tests assert on the data attributes
  // of the plot wrapper instead of on SVG details.
  const plots = () => screen.queryAllByTestId("history-chart-plot");

  it("offers temperature, pressure, vibration, power, humidity, rotation and reservoir", () => {
    render(<HistoryChart history={all} />);
    for (const label of [
      "Temperatura (S01)",
      "Pressão (S02)",
      "Vibração (S03)",
      "Consumo de energia (S07)",
      "Umidade (S08)",
      "Rotação (S09)",
      "Nível do reservatório (S10)",
    ]) {
      expect(screen.getByRole("checkbox", { name: label })).toBeInTheDocument();
    }
    expect(screen.getAllByRole("checkbox")).toHaveLength(7);
  });

  it("starts with temperature only and adds charts as sensors are ticked", async () => {
    render(<HistoryChart history={all} />);
    expect(screen.getByRole("checkbox", { name: "Temperatura (S01)" })).toBeChecked();
    expect(plots().map((p) => p.dataset.sensor)).toEqual(["S01"]);

    await userEvent.click(screen.getByRole("checkbox", { name: "Pressão (S02)" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Nível do reservatório (S10)" }));
    expect(plots().map((p) => p.dataset.sensor)).toEqual(["S01", "S02", "S10"]);

    await userEvent.click(screen.getByRole("checkbox", { name: "Temperatura (S01)" }));
    expect(plots().map((p) => p.dataset.sensor)).toEqual(["S02", "S10"]);
  });

  it("renders all seven charts at once with their own title and unit", async () => {
    render(<HistoryChart history={all} />);
    for (const option of CHART_OPTIONS.slice(1)) {
      await userEvent.click(screen.getByRole("checkbox", { name: option.label }));
    }
    expect(plots()).toHaveLength(7);
    const unit = (sensor: string) => plots().find((p) => p.dataset.sensor === sensor)?.dataset.unit;
    expect(unit("S01")).toBe("°C");
    expect(unit("S02")).toBe("bar");
    expect(unit("S03")).toBe("RMS");
    expect(unit("S07")).toBe("kW");
    expect(unit("S08")).toBe("%");
    expect(unit("S09")).toBe("RPM");
    expect(unit("S10")).toBe("%");
    expect(screen.getAllByRole("heading", { level: 3 })).toHaveLength(7);
  });

  it("marks alert thresholds only where the rules define them, matching ALERT_LIMITS", async () => {
    render(<HistoryChart history={all} />);
    for (const option of CHART_OPTIONS.slice(1)) {
      await userEvent.click(screen.getByRole("checkbox", { name: option.label }));
    }
    const limit = (sensor: string) => plots().find((p) => p.dataset.sensor === sensor)?.dataset.alertLimit;
    expect(limit("S01")).toBe(String(ALERT_LIMITS.temperature));
    expect(limit("S02")).toBe(String(ALERT_LIMITS.pressure));
    expect(limit("S09")).toBe(String(ALERT_LIMITS.rotation));
    expect(limit("S10")).toBe(String(ALERT_LIMITS.reservoir));
    expect(limit("S01")).toBe("850");
    expect(limit("S02")).toBe("200");
    expect(limit("S09")).toBe("3200");
    expect(limit("S10")).toBe("15");
    for (const sensor of ["S03", "S07", "S08"]) expect(limit(sensor)).toBe("");
  });

  it("counts the points of each chart and keeps the vibration axes", async () => {
    render(<HistoryChart history={history} />);
    expect(plots()[0]).toHaveAttribute("data-points", "2");
    await userEvent.click(screen.getByRole("checkbox", { name: "Vibração (S03)" }));
    expect(plots().find((p) => p.dataset.sensor === "S03")).toHaveAttribute("data-points", "1");
  });

  it("selects with the keyboard", async () => {
    render(<HistoryChart history={all} />);
    screen.getByRole("checkbox", { name: "Umidade (S08)" }).focus();
    await userEvent.keyboard(" ");
    expect(screen.getByRole("checkbox", { name: "Umidade (S08)" })).toBeChecked();
    expect(plots()).toHaveLength(2);
  });

  it("shows a message in a chart whose sensor has no data", async () => {
    render(<HistoryChart history={[reading("S03", [0, 0, 0], 0)]} />);
    expect(screen.getByText("Sem dados para este sensor")).toBeInTheDocument();
    expect(plots()).toHaveLength(0);
  });

  it("shows an empty state when nothing is selected", async () => {
    render(<HistoryChart history={all} />);
    await userEvent.click(screen.getByRole("checkbox", { name: "Temperatura (S01)" }));
    expect(screen.getByText("Selecione ao menos um sensor para ver o gráfico")).toBeInTheDocument();
    expect(plots()).toHaveLength(0);
  });

  it("appends a new reading when the history grows", () => {
    const { rerender } = render(<HistoryChart history={history} />);
    expect(plots()[0]).toHaveAttribute("data-points", "2");
    rerender(<HistoryChart history={[...history, reading("S01", 320, 3)]} />);
    expect(plots()[0]).toHaveAttribute("data-points", "3");
  });
});