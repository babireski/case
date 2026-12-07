import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Reading } from "../types";
import { StatusIndicators } from "./StatusIndicators";

function status(value: string): Reading {
  return { identifier: "S04", value, level: "NORMAL", timestamp: "2025-01-01T00:00:00Z" };
}

function barrier(value: boolean): Reading {
  return { identifier: "S06", value, level: "NORMAL", timestamp: "2025-01-01T00:00:00Z" };
}

describe("StatusIndicators", () => {
  it.each([
    ["RUNNING", "Operando", "▶"],
    ["IDLE", "Aguardando", "⏸"],
    ["MAINTENANCE", "Manutenção", "🔧"],
    ["FAILURE", "Falha", "✖"],
  ])("shows %s as %s with its icon", (code, label, icon) => {
    render(<StatusIndicators latest={{ S04: status(code) }} />);
    const region = screen.getByRole("status", { name: "Status da máquina" });
    expect(region.getAttribute("aria-live")).toBe("polite");
    expect(region.textContent).toContain(label);
    expect(region.textContent).toContain(icon);
  });

  it("shows an unknown status as received", () => {
    render(<StatusIndicators latest={{ S04: status("OVERHEAT") }} />);
    expect(screen.getByText("OVERHEAT")).toBeTruthy();
  });

  it("shows the safety barrier active and inactive", () => {
    const { rerender } = render(<StatusIndicators latest={{ S06: barrier(true) }} />);
    let region = screen.getByRole("status", { name: "Barreira de segurança" });
    expect(region.textContent).toContain("Ativada");
    expect(region.textContent).toContain("✔");
    expect(region.className).not.toContain("indicator-emphasis");

    rerender(<StatusIndicators latest={{ S06: barrier(false) }} />);
    region = screen.getByRole("status", { name: "Barreira de segurança" });
    expect(region.textContent).toContain("Desativada");
    expect(region.textContent).toContain("✖");
    expect(region.className).toContain("indicator-emphasis");
  });

  it("shows 'Sem dados' when there are no readings", () => {
    render(<StatusIndicators latest={{}} />);
    expect(screen.getAllByText("Sem dados")).toHaveLength(2);
  });
});
