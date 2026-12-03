import "@testing-library/jest-dom/vitest";
import { afterEach, vi } from "vitest";
import { cleanup } from "@testing-library/react";

afterEach(() => {
  cleanup();
  sessionStorage.clear();
  localStorage.clear();
  vi.restoreAllMocks();
});

// jsdom has no WebSocket server; a no-op stub keeps components inert in tests.
class FakeWebSocket {
  onmessage: ((e: MessageEvent) => void) | null = null;
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  constructor(public url: string, public protocols?: string | string[]) {
    FakeWebSocket.instances.push(this);
  }
  close() {}
  static instances: FakeWebSocket[] = [];
}
vi.stubGlobal("WebSocket", FakeWebSocket);
export { FakeWebSocket };
