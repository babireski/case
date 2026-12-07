import { describe, expect, it } from "vitest";
import type { Reading } from "../types";
import { filterReadings, formatValue, levelToClass, sortReadings } from "./readings";

const rows: Reading[] = [
  { identifier: "S01", value: 300.5, timestamp: "2025-01-01T10:00:00Z", level: "NORMAL" },
  { identifier: "S02", value: 200, timestamp: "2025-01-01T11:00:00Z", level: "CRITICAL" },
  { identifier: "S01", value: 900, timestamp: "2025-01-01T12:00:00Z", level: "WARNING" },
  { identifier: "S06", value: true, timestamp: "2025-01-01T13:00:00Z", level: "NORMAL" },
];

describe("levelToClass", () => {
  it("maps levels to theme classes", () => {
    expect(levelToClass("NORMAL")).toBe("badge-normal");
    expect(levelToClass("WARNING")).toBe("badge-warning");
    expect(levelToClass("CRITICAL")).toBe("badge-critical");
    expect(levelToClass("???")).toBe("badge-neutral");
  });
});

describe("filterReadings", () => {
  it("returns everything without filters", () => {
    expect(filterReadings(rows, {})).toEqual(rows);
  });

  it("filters by sensor and level", () => {
    expect(filterReadings(rows, { sensor: "S01" })).toHaveLength(2);
    expect(filterReadings(rows, { level: "NORMAL" })).toHaveLength(2);
    expect(filterReadings(rows, { sensor: "S01", level: "WARNING" })).toEqual([rows[2]]);
  });

  it("uses inclusive time bounds and compares instants", () => {
    const result = filterReadings(rows, {
      from: "2025-01-01T11:00:00Z",
      to: new Date("2025-01-01T12:00:00Z"),
    });
    expect(result).toEqual([rows[1], rows[2]]);
    // Same instant written with another offset.
    const tenUtc = "2025-01-01T07:00:00-03:00";
    expect(filterReadings(rows, { from: tenUtc, to: tenUtc })).toEqual([rows[0]]);
  });
});

describe("sortReadings", () => {
  it("sorts by timestamp in both directions without mutating", () => {
    const copy = [...rows];
    expect(sortReadings(rows, "timestamp", "descending")[0]).toBe(rows[3]);
    expect(sortReadings(rows, "timestamp", "ascending")[0]).toBe(rows[0]);
    expect(rows).toEqual(copy);
  });

  it("sorts levels NORMAL < WARNING < CRITICAL", () => {
    expect(sortReadings(rows, "level", "ascending").map((r) => r.level)).toEqual([
      "NORMAL",
      "NORMAL",
      "WARNING",
      "CRITICAL",
    ]);
  });

  it("is stable for equal keys, also when descending", () => {
    expect(sortReadings(rows, "level", "descending").filter((r) => r.level === "NORMAL")).toEqual([
      rows[0],
      rows[3],
    ]);
  });

  it("orders mixed value types: numbers and booleans before strings, lists by mean", () => {
    const mixed: Reading[] = [
      { identifier: "S04", value: "RUNNING", timestamp: "2025-01-01T10:00:00Z", level: "NORMAL" },
      { identifier: "S03", value: [0.5, 0.7], timestamp: "2025-01-01T10:00:00Z", level: "NORMAL" },
      { identifier: "S06", value: false, timestamp: "2025-01-01T10:00:00Z", level: "NORMAL" },
      { identifier: "S01", value: 0.2, timestamp: "2025-01-01T10:00:00Z", level: "NORMAL" },
    ];
    expect(sortReadings(mixed, "value", "ascending").map((r) => r.identifier)).toEqual([
      "S06",
      "S01",
      "S03",
      "S04",
    ]);
  });

  it("sorts by identifier", () => {
    expect(sortReadings(rows, "identifier", "descending")[0]?.identifier).toBe("S06");
  });
});

describe("formatValue", () => {
  it("formats by sensor", () => {
    expect(formatValue({ identifier: "S01", value: 300.55 })).toBe("300.6 °C");
    expect(formatValue({ identifier: "S09", value: 1800 })).toBe("1800 RPM");
    expect(formatValue({ identifier: "S03", value: [0.1234, 0.5] })).toBe("0.123, 0.500 RMS");
    expect(formatValue({ identifier: "S04", value: "MAINTENANCE" })).toBe("Manutenção");
    expect(formatValue({ identifier: "S04", value: "OTHER" })).toBe("OTHER");
    expect(formatValue({ identifier: "S06", value: true })).toBe("Ativada");
    expect(formatValue({ identifier: "S06", value: false })).toBe("Desativada");
  });
});
