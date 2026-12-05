import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// jsdom lacks a few browser APIs that Radix primitives use.
class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}
globalThis.ResizeObserver ??= ResizeObserverStub as unknown as typeof ResizeObserver;
const elementPrototype = Element.prototype as unknown as Record<string, unknown>;
elementPrototype.scrollIntoView ??= () => {};
elementPrototype.hasPointerCapture ??= () => false;
elementPrototype.releasePointerCapture ??= () => {};

afterEach(() => {
  cleanup();
});
