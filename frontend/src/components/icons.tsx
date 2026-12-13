/* Line icons drawn to match the reference HUD (24×24 grid). Rendered size and stroke per use are
   design tokens measured on the reference with scripts/visual_qa/fit_icons.cjs (see ICON in tokens.ts). */
import type { SVGProps } from "react";

export type P = SVGProps<SVGSVGElement> & { size?: number };

export function Svg({ size = 24, children, ...rest }: P) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.5}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
      {...rest}
    >
      {children}
    </svg>
  );
}

export const IconHome = (p: P) => (
  <Svg {...p}><path d="M5.2 11.6H2.8L12 3.4l9.2 8.2h-2.4" /><path d="M5.2 11.6v8.9h4.6v-6h4.4v6h4.6v-8.9" /></Svg>
);
export const IconLayers = (p: P) => (
  <Svg {...p}><path d="M12 3.5 21 8l-9 4.5L3 8z" /><path d="m3 12 9 4.5 9-4.5" /><path d="m3 16 9 4.5 9-4.5" /></Svg>
);
export const IconNodes = (p: P) => (
  <Svg {...p}>
    <path d="M12 10.3 13.7 12 12 13.7 10.3 12z" /><circle cx="5" cy="5" r="2.2" /><circle cx="19" cy="5" r="2.2" />
    <circle cx="5" cy="19" r="2.2" /><circle cx="19" cy="19" r="2.2" />
    <path d="m6.6 6.6 3.1 3.1M17.4 6.6l-3.1 3.1M6.6 17.4l3.1-3.1M17.4 17.4l-3.1-3.1" />
  </Svg>
);
export const IconTerminal = (p: P) => (
  <Svg {...p}><path d="m3 6 6 6-6 6" /><path d="M12 5h9M12 19h9M21 5v3M21 19v-3" /></Svg>
);
export const IconFolder = (p: P) => (
  <Svg {...p}><path d="M3 6.5A1.5 1.5 0 0 1 4.5 5H9l2 2.5h8.5A1.5 1.5 0 0 1 21 9v9.5a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18.5z" /><path d="M3 10h18" /></Svg>
);
export const IconDatabase = (p: P) => (
  <Svg {...p}>
    <ellipse cx="12" cy="5.5" rx="7.5" ry="2.5" />
    <path d="M4.5 5.5v13c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5v-13" />
    <path d="M4.5 9.8c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5M4.5 14.2c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5" />
  </Svg>
);
export const IconBrain = (p: P) => (
  <Svg {...p}>
    <path d="M11 4.4c-1-1-2.9-.9-3.7.4-1.6 0-2.8 1.4-2.5 3-1.3.7-1.7 2.5-.8 3.7-.8 1.2-.6 2.9.6 3.7-.1 1.7 1.2 3.1 2.8 3 .7 1.4 2.6 2 3.6 1z" />
    <path d="M13 4.4c1-1 2.9-.9 3.7.4 1.6 0 2.8 1.4 2.5 3 1.3.7 1.7 2.5.8 3.7.8 1.2.6 2.9-.6 3.7.1 1.7-1.2 3.1-2.8 3-.7 1.4-2.6 2-3.6 1z" />
    <path d="M11 9.2H8.6l-1-1M11 13H7.4M11 16.4H9.2l-.9.9M13 9.2h2.4l1-1M13 13h3.6M13 16.4h1.8l.9.9" />
  </Svg>
);
export const IconAgents = (p: P) => (
  <Svg {...p}>
    <circle cx="12" cy="4.6" r="2.2" /><circle cx="12" cy="9.4" r="1.3" /><circle cx="5" cy="18.6" r="2.2" /><circle cx="19" cy="18.6" r="2.2" />
    <path d="m11.2 10.5-4.9 6.3M12.8 10.5l4.9 6.3M10.2 18.6h3.6" />
  </Svg>
);
/** Top-bar network glyph: one node forking to two (no base edge). */
export const IconHierarchy = (p: P) => (
  <Svg {...p}>
    <circle cx="12" cy="5" r="2.3" /><circle cx="5" cy="18.5" r="2.3" /><circle cx="19" cy="18.5" r="2.3" />
    <path d="M12 7.3v3.2M12 10.5l-5.7 6.1M12 10.5l5.7 6.1" />
  </Svg>
);
export const IconCube = (p: P) => (
  <Svg {...p}><path d="M12 3 20 7.5v9L12 21l-8-4.5v-9z" /><path d="m4 7.5 8 4.5 8-4.5M12 12v9" /></Svg>
);
export const IconBell = (p: P) => (
  <Svg {...p}><path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 2h-15z" /><path d="M10 20.5a2 2 0 0 0 4 0" /><path d="M12 3v2" /></Svg>
);
export const IconGear = (p: P) => (
  <Svg {...p}>
    <circle cx="12" cy="12" r="3.1" />
    <path d="M12.00 4.35 12.51 4.23 13.07 3.87 13.72 3.36 14.37 3.15 14.98 3.23 15.56 3.41 16.10 3.69 16.58 4.07 16.89 4.68 16.99 5.49 17.13 6.15 17.41 6.59 17.85 6.87 18.51 7.01 19.32 7.11 19.93 7.42 20.31 7.90 20.59 8.44 20.77 9.02 20.85 9.63 20.64 10.28 20.13 10.93 19.77 11.49 19.65 12.00 19.77 12.51 20.13 13.07 20.64 13.72 20.85 14.37 20.77 14.98 20.59 15.56 20.31 16.10 19.93 16.58 19.32 16.89 18.51 16.99 17.85 17.13 17.41 17.41 17.13 17.85 16.99 18.51 16.89 19.32 16.58 19.93 16.10 20.31 15.56 20.59 14.98 20.77 14.37 20.85 13.72 20.64 13.07 20.13 12.51 19.77 12.00 19.65 11.49 19.77 10.93 20.13 10.28 20.64 9.63 20.85 9.02 20.77 8.44 20.59 7.90 20.31 7.42 19.93 7.11 19.32 7.01 18.51 6.87 17.85 6.59 17.41 6.15 17.13 5.49 16.99 4.68 16.89 4.07 16.58 3.69 16.10 3.41 15.56 3.23 14.98 3.15 14.37 3.36 13.72 3.87 13.07 4.23 12.51 4.35 12.00 4.23 11.49 3.87 10.93 3.36 10.28 3.15 9.63 3.23 9.02 3.41 8.44 3.69 7.90 4.07 7.42 4.68 7.11 5.49 7.01 6.15 6.87 6.59 6.59 6.87 6.15 7.01 5.49 7.11 4.68 7.42 4.07 7.90 3.69 8.44 3.41 9.02 3.23 9.63 3.15 10.28 3.36 10.93 3.87 11.49 4.23z" />
  </Svg>
);
export const IconMic = (p: P) => (
  <Svg {...p}><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M9 21h6" /></Svg>
);
/** the microphone, struck through: shown only on the mute control while voice is live */
export const IconMicOff = (p: P) => (
  <Svg {...p}><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M9 21h6M4 4l16 16" /></Svg>
);
export const IconSend = (p: P) => (
  <Svg {...p}><path d="M3.5 4 21 12 3.5 20l3-8z" /><path d="M6.5 12H21" /></Svg>
);
export const IconGrid = (p: P) => (
  <Svg {...p}><rect x="4" y="4" width="6.5" height="6.5" rx="1" /><rect x="13.5" y="4" width="6.5" height="6.5" rx="1" /><rect x="4" y="13.5" width="6.5" height="6.5" rx="1" /><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1" /></Svg>
);
export const IconBox = (p: P) => (
  <Svg {...p}><path d="M12 3.5 19.5 7.5v9L12 20.5l-7.5-4v-9z" /><path d="m4.5 7.5 7.5 4 7.5-4M12 11.5v9" /></Svg>
);
export const IconEye = (p: P) => (
  <Svg {...p}><path d="M2.5 12S6 6 12 6s9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6z" /><circle cx="12" cy="12" r="2.6" /></Svg>
);
export const IconTools = (p: P) => (
  <Svg {...p}><path d="M6.60 3.82A2.5 2.5 0 1 1 3.82 6.60M8.07 8.07L14.60 14.6M13.72 15.48L18.02 19.78A1.25 1.25 0 0 0 19.78 18.02L15.48 13.72ZM17.40 3.82A2.5 2.5 0 1 0 20.18 6.60M15.93 8.07L9.40 14.6M10.28 15.48L5.98 19.78A1.25 1.25 0 0 1 4.22 18.02L8.52 13.72Z" /></Svg>
);
export const IconExpand = (p: P) => (
  <Svg {...p}><path d="M14 4h6v6M10 20H4v-6M20 4l-7 7M4 20l7-7" /></Svg>
);
export const IconCheck = (p: P) => (
  <Svg {...p}><path d="m7 12.5 3.2 3L17 9" /></Svg>
);
export const IconShieldCheck = (p: P) => (
  <Svg {...p}><path d="M12 3 4.5 6v5.5c0 4.6 3.1 8 7.5 9.5 4.4-1.5 7.5-4.9 7.5-9.5V6z" /><path d="m8.6 12.2 2.4 2.3 4.4-4.6" /></Svg>
);
export const IconClose = (p: P) => (
  <Svg {...p}><path d="M6 6l12 12M18 6 6 18" /></Svg>
);
