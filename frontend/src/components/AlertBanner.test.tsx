import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Reading } from "../types";
import { AlertBanner, criticalReadings } from "./AlertBanner";

const TIMESTAMP = "2024-01-01T12:00:00Z";

function reading(identifier: Reading["identifier"], value: number, level: Reading["level"]): Reading {
  return { identifier, value, level, timestamp: TIMESTAMP };
}

describe("AlertBanner", () => {
  it("renders nothing when everything is fine", () => {
    const { container } = render(<AlertBanner status="ok" database="ok" latest={{}} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("warns that the API is unavailable when offline", () => {
    render(<AlertBanner status="offline" database="unknown" latest={{}} />);
    expect(screen.getByRole("alert")).toHaveTextContent("API indisponível");
  });

  it("warns that the database is unavailable", () => {
    render(<AlertBanner status="degraded" database="unavailable" latest={{}} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Banco de dados indisponível");
  });

  it("highlights only CRITICAL readings, with the level label in Portuguese", () => {
    const latest = { S01: reading("S01", 95, "CRITICAL"), S02: reading("S02", 5, "WARNING") };
    render(<AlertBanner status="ok" database="ok" latest={latest} />);
    const alert = screen.getByRole("alert", { name: "Alertas críticos ativos" });
    expect(alert).toHaveTextContent("Crítico");
    expect(alert).toHaveTextContent("Temperatura");
    expect(alert).not.toHaveTextContent("Pressão");
    expect(criticalReadings(latest).map((r) => r.identifier)).toEqual(["S01"]);
  });

  it("removes the notice when the API recovers", () => {
    const { rerender, container } = render(<AlertBanner status="offline" database="unknown" latest={{}} />);
    expect(screen.getByRole("alert")).toBeInTheDocument();
    rerender(<AlertBanner status="ok" database="ok" latest={{}} />);
    expect(container).toBeEmptyDOMElement();
  });
});
