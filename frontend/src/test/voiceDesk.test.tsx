import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { App } from "../App";
import { ChatStore } from "../chat/store";
import { caps, mockFetch, status, TOKEN } from "./fixtures";
import { Viewers, viewers as page } from "../viewer/control";
import { remote } from "../viewer/orbit";
import { best } from "../viewer/results";
import { followResults } from "../workspaces/results";
import { Workspaces } from "../workspaces/store";
import { VoiceDesk } from "../voice/desk";

function desk() {
  const chat = new ChatStore({ schedule: (cb) => cb() }), ws = new Workspaces(), viewers = new Viewers();
  const client = { sendContext: vi.fn(), unable: vi.fn(), stopAfterSpeech: vi.fn(), decided: vi.fn() };
  const power = vi.fn();
  const d = new VoiceDesk(chat, ws, () => client, viewers, power);
  const undo = followResults(chat, ws, async (id) => `job-of-${id}`);
  const say = (command: string, args: object = {}) => d.onEvent({ type: "ui.command", command, args });
  return { chat, ws, viewers, client, power, d, say, undo };
}

describe("workspaces", () => {
  it("what voice opened from the Orb closes back to the Orb; the dashboard stays when it was open", () => {
    const { ws, say } = desk();
    say("open", { view: "studio" });
    expect(ws.state).toMatchObject({ shown: true, by: "voice" });
    say("close");
    expect(ws.state.shown).toBe(false);
    ws.wake("pointer");
    say("open", { view: "flight" });
    say("open", { view: "studio" });
    say("open", { view: "flight" });
    expect(ws.state.stack.map((v) => v.view)).toEqual(["studio", "flight"]); // brought to the front, not twice
    say("back");
    expect(ws.top?.view).toBe("studio");
    say("back");
    expect(ws.state).toMatchObject({ shown: true, stack: [] });
    say("open", { screen: "memory" });
    expect(ws.state.screen).toBe("memory");
    say("text.show");
    expect(ws.state.chat).toBe(true);
    say("back");
    expect(ws.state).toMatchObject({ chat: false, screen: "memory" });
    say("home");
    expect(ws.state).toMatchObject({ shown: false, screen: null, stack: [] });
  });
});

describe("spoken commands on the open model", () => {
  it("go to the newest view that can do them, and VECTOR is told when nothing can", () => {
    const { viewers, client, say } = desk();
    say("view.rotate", { x: 0, y: 45 });
    expect(client.unable).toHaveBeenCalledTimes(1);
    const under = { rotate: vi.fn(), play: vi.fn() }, top = { rotate: vi.fn() };
    viewers.register(under);
    const off = viewers.register(top);
    say("view.rotate", { x: 0, y: 45 });
    expect(top.rotate).toHaveBeenCalledWith(0, 45);
    expect(under.rotate).not.toHaveBeenCalled();
    say("motion.play");
    expect(under.play).toHaveBeenCalledTimes(1);
    off();
    say("view.rotate", { x: 10, y: 0 });
    expect(under.rotate).toHaveBeenCalledWith(10, 0);
    say("view.explode", { amount: 1 });
    expect(client.unable).toHaveBeenCalledTimes(2);
  });

  it("turns, zooms and frames a real camera, and forgets a view that left the page", async () => {
    const el = document.body.appendChild(document.createElement("canvas"));
    const camera = new THREE.PerspectiveCamera(40, 1, 0.1, 100);
    camera.position.set(0, 0, 10);
    const controls = new OrbitControls(camera, el);
    const drawn = vi.fn();
    controls.addEventListener("change", drawn);
    const off = remote(controls);
    expect(page.open).toBe(true);
    page.run("view.rotate", { x: 0, y: 90 });
    // the front turns to the right when the camera goes round to the left
    await waitFor(() => expect(camera.position.x).toBeCloseTo(-10, 1), { timeout: 3000 });
    expect(drawn).toHaveBeenCalled();
    page.run("view.zoom", { factor: 2 });
    await waitFor(() => expect(camera.position.length()).toBeCloseTo(5, 1), { timeout: 3000 });
    page.run("view.rotate", { x: 80, y: 0 });
    await waitFor(() => expect(camera.position.y).toBeGreaterThan(4.8), { timeout: 3000 }); // seen from above
    page.run("view.fit");
    await waitFor(() => expect(camera.position.z).toBeCloseTo(10, 1), { timeout: 3000 });
    el.remove();
    expect(page.open).toBe(false);
    off();
  });

  it("light mode, sleep and the open model's data", () => {
    const { chat, client, power, say, d } = desk();
    say("power.set", { mode: "light" });
    expect(power).toHaveBeenCalledWith("light");
    say("session.sleep");
    expect(client.stopAfterSpeech).toHaveBeenCalled();
    chat.studio = () => ({ design: "arm6" }) as never;
    d.onEvent({ type: "vad.start" });
    expect(client.sendContext).toHaveBeenCalledWith({ model_open: false, studio: { design: "arm6" } });
  });
});

describe("spoken requests", () => {
  const turn = (d: VoiceDesk, id: string, events: object[]) => {
    d.onEvent({ type: "turn.started", request_id: id, text: "design an arm" });
    for (const e of events) d.onEvent({ source: "voice", request_id: id, ...e } as never);
  };

  it("are followed like typed ones and their result opens by itself", async () => {
    mockFetch({});
    const { chat, ws, d } = desk();
    turn(d, "v1", [
      { type: "engine.result", tool_id: "forge.fea", execution_id: "ex1", job: "fj_0" },
      { type: "chat.delta", text: "The bracket holds." },
    ]);
    expect(chat.getState().live[0]).toMatchObject({ content: "design an arm", spoken: true, text: "The bracket holds." });
    expect(ws.state.shown).toBe(false); // nothing opens before the request has finished
    d.onEvent({ type: "chat.complete", source: "voice", request_id: "v1" });
    expect(ws.top).toEqual({ view: "result", args: { toolId: "forge.fea", executionId: "ex1" } });
    d.onEvent({ type: "turn.started", request_id: "v2", text: "another" });
    d.onEvent({ type: "engine.result", source: "voice", request_id: "v2", tool_id: "forge.design", execution_id: "ex2", job: "fj_1111111111111111" });
    expect(ws.top).toMatchObject({ view: "studio", args: { job: "fj_1111111111111111", asked: "another" } });
    d.onEvent({ type: "chat.complete", source: "voice", request_id: "v2" });
    expect(ws.state.stack.map((v) => v.view)).toEqual(["result", "studio"]);
    chat.dispose();
  });

  it("a plan shows its most telling step", async () => {
    expect(best([{ toolId: "forge.drawing", executionId: "a" }, { toolId: "forge.fea", executionId: "b" }, { toolId: "math.solve", executionId: "c" }])?.executionId).toBe("b");
    expect(best([{ toolId: "math.solve", executionId: "c" }])).toBeNull();
  });

  it("end with the voice connection, without pretending to have finished", () => {
    mockFetch({});
    const { chat, d } = desk();
    d.onEvent({ type: "turn.started", request_id: "v3", text: "long work" });
    d.onClosed();
    expect(chat.getState().live[0]).toMatchObject({ outcome: "cancelled" });
    chat.dispose();
  });
});

describe("the voice screen", () => {
  it("a click on the Orb asks for the microphone; Ctrl+K opens the text", async () => {
    const getUserMedia = vi.fn().mockRejectedValue(Object.assign(new Error("denied"), { name: "NotAllowedError" }));
    Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia } });
    vi.stubGlobal("AudioWorkletNode", class {});
    vi.stubGlobal("AudioContext", class { state = "running"; resume() { return Promise.resolve(); } close() { return Promise.resolve(); } });
    sessionStorage.setItem("vector.token", TOKEN);
    mockFetch({
      "/api/v1/system/status": { ...status, chat_enabled: true }, "/api/v1/capabilities": caps, "/api/v1/guardian/approvals": { items: [] },
      "/api/v1/voice/status": { enabled: true, ready: true },
    });
    render(<App />);
    const orb = await screen.findByRole("button", { name: /^Talk to/ });
    expect(getUserMedia).not.toHaveBeenCalled();
    fireEvent.click(orb);
    await waitFor(() => expect(getUserMedia).toHaveBeenCalledTimes(1));
    expect(await screen.findByTestId("voice-bar")).toHaveTextContent("Microphone permission was denied");
    expect(screen.queryByTestId("core-load")).toBeNull(); // still the Orb
    act(() => void fireEvent.keyDown(window, { key: "k", ctrlKey: true }));
    expect(await screen.findByTestId("core-load")).toBeInTheDocument();
    expect(await screen.findByRole("dialog", { name: /conversation/i })).toBeInTheDocument();
    vi.unstubAllGlobals();
  });
});
