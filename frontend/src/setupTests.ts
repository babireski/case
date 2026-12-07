import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Globals are disabled, so RTL cannot register its own cleanup.
afterEach(() => {
  cleanup();
});
