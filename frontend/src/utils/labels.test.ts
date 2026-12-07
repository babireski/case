import { describe, expect, it } from "vitest";
import { LEVEL_LABELS, STATUS_LABELS, levelLabel, statusLabel } from "./labels";

describe("labels", () => {
  it("translates alert levels", () => {
    expect(LEVEL_LABELS).toEqual({ NORMAL: "Normal", WARNING: "Atenção", CRITICAL: "Crítico" });
    expect(levelLabel("WARNING")).toBe("Atenção");
  });

  it("translates machine statuses", () => {
    expect(STATUS_LABELS).toEqual({
      RUNNING: "Operando",
      IDLE: "Aguardando",
      MAINTENANCE: "Manutenção",
      FAILURE: "Falha",
    });
    expect(statusLabel("FAILURE")).toBe("Falha");
  });

  it("shows unknown codes as received", () => {
    expect(levelLabel("SEVERE")).toBe("SEVERE");
    expect(statusLabel("OFFLINE")).toBe("OFFLINE");
    expect(statusLabel("toString")).toBe("toString");
  });
});
