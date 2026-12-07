import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Level, Reading, SensorId } from "../types";
import { SENSOR_IDS, SENSORS } from "../utils/sensors";
import { SensorCard } from "./SensorCard";
import { SensorGrid } from "./SensorGrid";

const TIMESTAMP = "2025-01-15T12:34:56Z";

function reading(identifier: SensorId, value: Reading["value"], level: Level = "NORMAL"): Reading {
  return { identifier, value, level, timestamp: TIMESTAMP };
}

describe("SensorCard", () => {
  it.each([
    ["NORMAL", "Normal", "✔"],
    ["WARNING", "Atenção", "⚠"],
    ["CRITICAL", "Crítico", "✖"],
  ] as const)("shows value, icon and Portuguese label for %s", (level, label, icon) => {
    render(<SensorCard identifier="S01" reading={reading("S01", 85.26, level)} />);
    const card = screen.getByRole("group", { name: "Temperatura (S01)" });
    expect(card).toHaveAttribute("data-level", level);
    expect(within(card).getByText("85.3 °C")).toBeInTheDocument();
    expect(within(card).getByText(label, { exact: false })).toBeInTheDocument();
    const iconElement = within(card).getByText(icon);
    expect(iconElement).toHaveAttribute("aria-hidden", "true");
  });

  it("shows the reading time as local HH:MM:SS", () => {
    render(<SensorCard identifier="S02" reading={reading("S02", 10)} />);
    const date = new Date(TIMESTAMP);
    const pad = (n: number) => String(n).padStart(2, "0");
    const expected = `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
    expect(screen.getByText(expected)).toBeInTheDocument();
  });

  it("shows the machine status in Portuguese", () => {
    render(<SensorCard identifier="S04" reading={reading("S04", "MAINTENANCE", "WARNING")} />);
    expect(screen.getByText("Manutenção")).toBeInTheDocument();
  });

  it.each([
    [true, "Ativada"],
    [false, "Desativada"],
  ])("shows the safety barrier %s as %s", (value, text) => {
    render(<SensorCard identifier="S06" reading={reading("S06", value)} />);
    expect(screen.getByText(text)).toBeInTheDocument();
  });

  it("shows a placeholder when there is no reading", () => {
    render(<SensorCard identifier="S03" />);
    const card = screen.getByRole("group", { name: "Vibração (S03)" });
    expect(within(card).getByText("—")).toBeInTheDocument();
    expect(within(card).getByText("Sem dados")).toBeInTheDocument();
    expect(card).toHaveAttribute("data-level", "NONE");
  });
});

describe("SensorGrid", () => {
  it("renders one card per sensor in catalog order", () => {
    render(<SensorGrid latest={{ S01: reading("S01", 50) }} />);
    const cards = screen.getAllByRole("group");
    expect(cards).toHaveLength(10);
    SENSOR_IDS.forEach((id, index) => {
      expect(cards[index]).toHaveAccessibleName(`${SENSORS[id].name} (${id})`);
    });
    expect(screen.getAllByText("Sem dados")).toHaveLength(9);
  });
});
