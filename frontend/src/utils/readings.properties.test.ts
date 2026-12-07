import fc from "fast-check";
import { describe, expect, it } from "vitest";
import type { Level, Reading, ReadingValue } from "../types";
import { filterReadings, sortReadings } from "./readings";
import type { ReadingFilters, SortDirection, SortKey } from "./readings";
import { SENSOR_IDS } from "./sensors";

const NUM_RUNS = 200;
const BASE = Date.UTC(2025, 0, 1, 0, 0, 0);
const HOUR = 3_600_000;
const LEVELS: Level[] = ["NORMAL", "WARNING", "CRITICAL"];
const KEYS: SortKey[] = ["identifier", "timestamp", "value", "level"];
const DIRECTIONS: SortDirection[] = ["ascending", "descending"];

// ---------- Arbitraries ----------

/** Format an instant with a UTC offset (in hours), e.g. 2025-01-01T12:00:00.000+02:00. */
function withOffset(ms: number, offsetHours: number): string {
  if (offsetHours === 0) return new Date(ms).toISOString();
  const sign = offsetHours < 0 ? "-" : "+";
  const hh = String(Math.abs(offsetHours)).padStart(2, "0");
  return new Date(ms + offsetHours * HOUR).toISOString().replace("Z", `${sign}${hh}:00`);
}

// Few distinct hours so equal instants and ties are frequent.
const instantMs = fc.integer({ min: 0, max: 8 }).map((k) => BASE + k * HOUR);

const timestamp = fc.oneof(
  { weight: 12, arbitrary: fc.tuple(instantMs, fc.constantFrom(0, 2, -3)).map(([ms, off]) => withOffset(ms, off)) },
  { weight: 1, arbitrary: fc.constant("not-a-date") },
);

const number = fc.oneof(fc.integer({ min: -3, max: 3 }), fc.double({ min: -1000, max: 1000, noNaN: true }));
const vector = fc.tuple(number, number, number).map((t): number[] => [...t]);
const status = fc.constantFrom("RUNNING", "IDLE", "MAINTENANCE", "FAILURE");
const value: fc.Arbitrary<ReadingValue> = fc.oneof(number, vector, status, fc.boolean());

const readingArb: fc.Arbitrary<Reading> = fc.record({
  identifier: fc.constantFrom(...SENSOR_IDS),
  value,
  timestamp,
  level: fc.constantFrom(...LEVELS),
});

const readings = fc.array(readingArb, { maxLength: 30 });

/** A bound as Date, ISO string or an invalid string (which must be ignored). */
const bound = fc.oneof(
  instantMs.map((ms) => new Date(ms)),
  fc.tuple(instantMs, fc.constantFrom(0, 2, -3)).map(([ms, off]) => withOffset(ms, off)),
  fc.constant("garbage"),
);

const filters: fc.Arbitrary<ReadingFilters> = fc.record(
  {
    sensor: fc.constantFrom(...SENSOR_IDS),
    from: bound,
    to: bound,
    level: fc.constantFrom(...LEVELS),
  },
  { requiredKeys: [] },
);

// ---------- Reference implementations ----------

function time(value: Date | string): number {
  return value instanceof Date ? value.getTime() : Date.parse(value);
}

function matches(row: Reading, f: ReadingFilters): boolean {
  if (f.sensor !== undefined && row.identifier !== f.sensor) return false;
  if (f.level !== undefined && row.level !== f.level) return false;
  const from = f.from === undefined ? NaN : time(f.from);
  const to = f.to === undefined ? NaN : time(f.to);
  if (Number.isNaN(from) && Number.isNaN(to)) return true;
  const t = Date.parse(row.timestamp);
  if (Number.isNaN(t)) return false;
  if (!Number.isNaN(from) && t < from) return false;
  if (!Number.isNaN(to) && t > to) return false;
  return true;
}

function numeric(v: Exclude<ReadingValue, string>): number {
  if (Array.isArray(v)) return v.length === 0 ? 0 : v.reduce((a, b) => a + b, 0) / v.length;
  return Number(v);
}

function sign(n: number): number {
  return n < 0 ? -1 : n > 0 ? 1 : 0;
}

/** Ascending comparison of two readings on a key, written from the documented rules. */
function reference(key: SortKey, a: Reading, b: Reading): number {
  switch (key) {
    case "identifier":
      return sign(a.identifier.localeCompare(b.identifier));
    case "level":
      return sign(LEVELS.indexOf(a.level) - LEVELS.indexOf(b.level));
    case "timestamp": {
      const x = Date.parse(a.timestamp);
      const y = Date.parse(b.timestamp);
      const lx = Number.isNaN(x) ? -Infinity : x;
      const ly = Number.isNaN(y) ? -Infinity : y;
      return lx === ly ? 0 : lx < ly ? -1 : 1;
    }
    case "value": {
      const sa = typeof a.value === "string";
      const sb = typeof b.value === "string";
      if (sa && sb) return sign((a.value as string).localeCompare(b.value as string));
      if (sa) return 1;
      if (sb) return -1;
      const x = numeric(a.value as Exclude<ReadingValue, string>);
      const y = numeric(b.value as Exclude<ReadingValue, string>);
      return x === y ? 0 : x < y ? -1 : 1;
    }
  }
}

const canonical = (rows: readonly Reading[]) => rows.map((r) => JSON.stringify(r)).sort();

// ---------- Properties ----------

describe("filterReadings properties", () => {
  it("returns exactly the readings that satisfy every filter, in input order", () => {
    fc.assert(
      fc.property(readings, filters, (rows, f) => {
        const result = filterReadings(rows, f);
        // Soundness
        expect(result.every((r) => matches(r, f))).toBe(true);
        // Completeness and order: equals the reference filter by identity.
        expect(result).toEqual(rows.filter((r) => matches(r, f)));
        // Subsequence of the input
        let cursor = 0;
        for (const r of result) {
          const next = rows.indexOf(r, cursor);
          expect(next).toBeGreaterThanOrEqual(cursor);
          cursor = next + 1;
        }
      }),
      { numRuns: NUM_RUNS },
    );
  });

  it("returns every reading when there are no filters", () => {
    fc.assert(
      fc.property(readings, (rows) => {
        expect(filterReadings(rows, {})).toEqual(rows);
        expect(filterReadings(rows)).toEqual(rows);
      }),
      { numRuns: NUM_RUNS },
    );
  });

  it("includes readings exactly on the bounds", () => {
    fc.assert(
      fc.property(readings, instantMs, instantMs, (rows, a, b) => {
        const [from, to] = a <= b ? [a, b] : [b, a];
        const result = filterReadings(rows, { from: new Date(from), to: new Date(to) });
        const expected = rows.filter((r) => {
          const t = Date.parse(r.timestamp);
          return t >= from && t <= to;
        });
        expect(result).toEqual(expected);
      }),
      { numRuns: NUM_RUNS },
    );
  });

  it("does not modify its input", () => {
    fc.assert(
      fc.property(readings, filters, (rows, f) => {
        const before = JSON.stringify(rows);
        filterReadings(rows, f);
        expect(JSON.stringify(rows)).toBe(before);
      }),
      { numRuns: NUM_RUNS },
    );
  });
});

describe("sortReadings properties", () => {
  const keyArb = fc.constantFrom(...KEYS);
  const directionArb = fc.constantFrom(...DIRECTIONS);

  it("returns a permutation of the input", () => {
    fc.assert(
      fc.property(readings, keyArb, directionArb, (rows, key, direction) => {
        const result = sortReadings(rows, key, direction);
        expect(result).toHaveLength(rows.length);
        expect(canonical(result)).toEqual(canonical(rows));
      }),
      { numRuns: NUM_RUNS },
    );
  });

  it("orders adjacent pairs by key and direction", () => {
    fc.assert(
      fc.property(readings, keyArb, directionArb, (rows, key, direction) => {
        const result = sortReadings(rows, key, direction);
        const dir = direction === "ascending" ? 1 : -1;
        for (let i = 1; i < result.length; i++) {
          const order = dir * reference(key, result[i - 1] as Reading, result[i] as Reading);
          expect(order).toBeLessThanOrEqual(0);
        }
      }),
      { numRuns: NUM_RUNS },
    );
  });

  it("is stable: rows with equal keys keep their input order", () => {
    fc.assert(
      fc.property(readings, keyArb, directionArb, (rows, key, direction) => {
        const index = new Map(rows.map((r, i) => [r, i]));
        const result = sortReadings(rows, key, direction);
        for (let i = 1; i < result.length; i++) {
          const a = result[i - 1] as Reading;
          const b = result[i] as Reading;
          if (reference(key, a, b) === 0) {
            expect(index.get(a) as number).toBeLessThan(index.get(b) as number);
          }
        }
      }),
      { numRuns: NUM_RUNS },
    );
  });

  it("does not modify its input", () => {
    fc.assert(
      fc.property(readings, keyArb, directionArb, (rows, key, direction) => {
        const copy = [...rows];
        const before = JSON.stringify(rows);
        const result = sortReadings(rows, key, direction);
        expect(result).not.toBe(rows);
        expect(rows).toEqual(copy);
        expect(JSON.stringify(rows)).toBe(before);
      }),
      { numRuns: NUM_RUNS },
    );
  });
});
