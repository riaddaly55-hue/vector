/**
 * Third-party telemetry that the build removes (see `noMediapipeTelemetry` in vite.config.ts).
 *
 * MediaPipe Tasks Vision 1.4.0 builds a usage logger that POSTs task names, running modes and latency
 * statistics to odml.pa.googleapis.com every 60 s, with no option to turn it off. These replacements stop it:
 * no timer is created and its queue is dropped without a request. Each pattern must occur exactly once.
 */
export const MEDIAPIPE_LOGGER: readonly (readonly [string, string])[] = [
  ["this.h=setInterval(()=>{this.flush()},6e4)", "this.h=void 0"],
  ["flush(t,e){if(this.error)", "flush(t,e){this.i=[];t?.();return;if(this.error)"],
];
