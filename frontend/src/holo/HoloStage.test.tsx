import { StrictMode } from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { I18nProvider } from "../i18n/I18n";
import { camera } from "../perception/camera";
import type { DesignResult } from "../studio/StudioWorkspace";
import HoloStage from "./HoloStage";

const scenes: { host: HTMLElement; gone: boolean }[] = [];
vi.mock("./HoloScene", () => ({
  HoloScene: class {
    me: { host: HTMLElement; gone: boolean };
    canvas = document.createElement("canvas");
    software = true;
    triangles = 1;
    constructor(host: HTMLElement) {
      host.appendChild(this.canvas);
      scenes.push((this.me = { host, gone: false }));
    }
    load = () => Promise.resolve();
    size() {}
    draw() { if (this.me.gone) throw new Error("drawn after its end"); }
    select = () => "wrist_cover_1";
    turn() {}
    dispose() { this.me.gone = true; this.canvas.remove(); }
  },
}));
vi.mock("../perception/api", () => ({ perceptionApi: { event: vi.fn(() => Promise.resolve({})) }, fetchModel: vi.fn() }));

const result = { name: "Box", links: [], joints: [], coupled_limits: [], struts: [], feet: [], motions: [] } as unknown as DesignResult;
const names = new Map<string, string>(), angles = {}, glb = new ArrayBuffer(8);
const ui = (onClose = () => {}) =>
  render(<StrictMode><I18nProvider><HoloStage glb={glb} linkOf={names} result={result} angles={angles} onClose={onClose} /></I18nProvider></StrictMode>);

describe("hologram view", () => {
  beforeEach(() => {
    scenes.length = 0;
    vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
    HTMLElement.prototype.setPointerCapture = () => {};
  });
  afterEach(() => {
    camera.revokeConsent();
    vi.unstubAllGlobals();
  });

  it("survives React mounting it twice, each time with a canvas of its own", async () => {
    ui();
    await act(async () => {});
    expect(scenes.map((s) => s.gone)).toEqual([true, false]);
    expect(document.querySelectorAll(".vx-holo-canvas canvas")).toHaveLength(1);
    expect(screen.getByTestId("holo-hint").textContent).not.toContain("could not");
  });

  it("starts no camera by itself and names a clicked part in words", async () => {
    ui();
    await act(async () => {});
    expect(camera.getSnapshot().consent).toBe(false);
    fireEvent.click(screen.getByTestId("holo-mouse"));
    const view = document.querySelector(".vx-holo-canvas")!;
    fireEvent.pointerDown(view, { clientX: 5, clientY: 5 });
    fireEvent.pointerUp(view, { clientX: 5, clientY: 5 });
    expect(screen.getByTestId("holo-part").textContent).toBe("wrist cover 1");
  });

  it("keeps consent for itself: another view has to ask again", async () => {
    const start = vi.spyOn(camera, "start").mockResolvedValue(false);
    const onClose = vi.fn();
    ui(onClose);
    await act(async () => {});
    await act(async () => { fireEvent.click(screen.getByTestId("holo-allow")); });
    expect(start).toHaveBeenCalledOnce();
    expect(camera.getSnapshot().consent).toBe(true);
    fireEvent.click(screen.getByTestId("holo-close"));
    expect(onClose).toHaveBeenCalledOnce();
    expect(camera.getSnapshot().consent).toBe(false);
  });
});
