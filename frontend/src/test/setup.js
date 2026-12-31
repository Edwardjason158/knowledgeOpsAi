import "@testing-library/jest-dom/vitest";
import { cloneElement } from "react";
import { vi } from "vitest";

// jsdom has no layout, so Recharts' ResponsiveContainer would measure 0x0: give charts a fixed size in tests.
vi.mock("recharts", async (importOriginal) => {
  const actual = await importOriginal();
  return { ...actual, ResponsiveContainer: ({ children }) => cloneElement(children, { width: 600, height: 300 }) };
});

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver = ResizeObserverStub;
window.HTMLElement.prototype.scrollIntoView = vi.fn();
window.confirm = vi.fn(() => true);
