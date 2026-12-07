import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Reading } from "../types";
import { GaugePanel } from "./GaugePanel";

function reading(identifier: "S01" | "S02", value: number, level: Reading["level"]): Reading {
  return { identifier, value, level, timestamp: "2025-01-01T00:00:00Z" };
}

describe("GaugePanel", () => {
  it("shows both gauges with value, unit and aria attributes", () => {
    render(
      <GaugePanel
        latest={{ S01: reading("S01", 420.5, "NORMAL"), S02: reading("S02", 120, "NORMAL") }}
      />,
    );
    const temperature = screen.getByRole("meter", { name: "Temperatura" });
    expect(temperature.getAttribute("aria-valuemin")).toBe("20");
    expect(temperature.getAttribute("aria-valuemax")).toBe("1000");
    expect(temperature.getAttribute("aria-valuenow")).toBe("420.5");
    expect(temperature.getAttribute("aria-valuetext")).toBe("420.5 °C, Normal");
    const pressure = screen.getByRole("meter", { name: "Pressão" });
    expect(pressure.getAttribute("aria-valuemax")).toBe("250");
    expect(pressure.getAttribute("aria-valuenow")).toBe("120");
    expect(screen.getByText("420.5 °C")).toBeTruthy();
    expect(screen.getByText("120.0 bar")).toBeTruthy();
  });

  it("shows the level label beyond the threshold", () => {
    render(
      <GaugePanel
        latest={{ S01: reading("S01", 900, "WARNING"), S02: reading("S02", 230, "CRITICAL") }}
      />,
    );
    expect(screen.getByText("Atenção")).toBeTruthy();
    expect(screen.getByText("Crítico")).toBeTruthy();
    expect(screen.getByText("850 °C")).toBeTruthy();
    expect(screen.getByText("200 bar")).toBeTruthy();
  });

  it("shows 'Sem dados' and no value when a reading is missing", () => {
    render(<GaugePanel latest={{}} />);
    expect(screen.getAllByText("Sem dados")).toHaveLength(2);
    const meter = screen.getByRole("meter", { name: "Temperatura" });
    expect(meter.hasAttribute("aria-valuenow")).toBe(false);
    expect(meter.getAttribute("aria-valuetext")).toBe("Sem dados");
  });
});
