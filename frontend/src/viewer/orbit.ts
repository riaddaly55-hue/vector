/**
 * Turning, zooming and framing for any view with OrbitControls: `remote(controls)` once, where they are made.
 * The camera moves (the same movement as a drag with the mouse), smoothly, and the view redraws through its
 * own "change" listener.
 */
import * as THREE from "three";
import type { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { viewers, type ViewerHandle } from "./control";

const MOVE_MS = 450;
const SPIN_DEG_S = 24;

export function remote(controls: OrbitControls, more: ViewerHandle = {}): () => void {
  const camera = controls.object as THREE.PerspectiveCamera | THREE.OrthographicCamera, dom = controls.domElement as HTMLElement | null;
  let start: { p: THREE.Vector3; t: THREE.Vector3; z: number } | null = null;
  let raf = 0, spinning = false;
  /** the view as it was before the first command, for "show all of it" */
  const remember = () => { start ??= { p: camera.position.clone(), t: controls.target.clone(), z: camera.zoom }; };
  const off = () => camera.position.clone().sub(controls.target);
  const turn = (x: number, y: number) => {
    const up = camera.up.clone().normalize(), v = off();
    v.applyAxisAngle(up, THREE.MathUtils.degToRad(-y));
    const side = new THREE.Vector3().crossVectors(up, v).normalize();
    const polar = v.angleTo(up), wanted = polar - THREE.MathUtils.degToRad(x);
    const to = Math.min(Math.min(Math.PI - 0.03, controls.maxPolarAngle), Math.max(Math.max(0.03, controls.minPolarAngle), wanted));
    v.applyAxisAngle(side, to - polar);
    camera.position.copy(controls.target).add(v);
    camera.lookAt(controls.target);
  };
  const draw = () => {
    controls.update();
    controls.dispatchEvent({ type: "change" } as never);
  };
  /** `step` gets the share of the movement of each picture; together they are 1 */
  const glide = (step: (share: number) => void) => {
    cancelAnimationFrame(raf);
    spinning = false;
    const t0 = performance.now();
    let done = 0;
    const tick = () => {
      if (!alive()) return;
      const k = Math.min(1, (performance.now() - t0) / MOVE_MS), eased = k * k * (3 - 2 * k);
      step(eased - done);
      done = eased;
      draw();
      if (k < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
  };
  const alive = () => dom === null || dom.isConnected;
  const zoom = (factor: number) => {
    remember();
    if (camera instanceof THREE.OrthographicCamera) {
      const from = camera.zoom, goal = from * factor;
      glide((s) => { camera.zoom += (goal - from) * s; camera.updateProjectionMatrix(); });
      return;
    }
    const from = off().length(), goal = Math.min(controls.maxDistance, Math.max(controls.minDistance, from / factor));
    glide((s) => { const v = off(); camera.position.copy(controls.target).add(v.setLength(v.length() + (goal - from) * s)); });
  };
  const release = viewers.register({
    alive,
    rotate: (x, y) => { remember(); glide((s) => turn(x * s, y * s)); },
    zoom,
    spin: (on) => {
      remember();
      cancelAnimationFrame(raf);
      spinning = on;
      let last = performance.now();
      const tick = () => {
        if (!spinning || !alive()) return;
        const now = performance.now();
        turn(0, (SPIN_DEG_S * Math.min(now - last, 200)) / 1000);
        last = now;
        draw();
        raf = requestAnimationFrame(tick);
      };
      if (on) raf = requestAnimationFrame(tick);
    },
    fit: () => {
      if (!start) return;
      const s0 = start, p = camera.position.clone(), t = controls.target.clone(), z = camera.zoom;
      glide((s) => {
        camera.position.addScaledVector(s0.p.clone().sub(p), s);
        controls.target.addScaledVector(s0.t.clone().sub(t), s);
        camera.zoom += (s0.z - z) * s;
        camera.updateProjectionMatrix();
      });
    },
    ...more,
  });
  return () => { cancelAnimationFrame(raf); spinning = false; release(); };
}
