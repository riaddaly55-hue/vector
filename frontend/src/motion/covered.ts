/**
 * A full-screen workspace blurs and dims the home screen it lies over. What is under it (the Orb, the
 * waveform) then stands still: drawing it would take the time the workspace needs, which on a
 * computer without a graphics card is more than a whole processor core.
 */
export const isCovered = (): boolean => document.querySelector(".vx-ms") !== null;
