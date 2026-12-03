/* Line icons drawn to match the reference HUD (24×24 grid, 1.5 px stroke). */
import type { SVGProps } from "react";

type P = SVGProps<SVGSVGElement> & { size?: number };

function Svg({ size = 24, children, ...rest }: P) {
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
  <Svg {...p}><path d="M3.5 11 12 4l8.5 7" /><path d="M5.5 9.5V20h4.5v-5.5h4V20h4.5V9.5" /></Svg>
);
export const IconLayers = (p: P) => (
  <Svg {...p}><path d="M12 3.5 21 8l-9 4.5L3 8z" /><path d="m3 12 9 4.5 9-4.5" /><path d="m3 16 9 4.5 9-4.5" /></Svg>
);
export const IconNodes = (p: P) => (
  <Svg {...p}>
    <circle cx="12" cy="12" r="2" /><circle cx="5" cy="5" r="2" /><circle cx="19" cy="5" r="2" />
    <circle cx="5" cy="19" r="2" /><circle cx="19" cy="19" r="2" />
    <path d="m6.5 6.5 4 4M17.5 6.5l-4 4M6.5 17.5l4-4M17.5 17.5l-4-4" />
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
    <path d="M12 4.5v15" />
    <path d="M12 6.2A3 3 0 0 0 6.6 5 3 3 0 0 0 4 9.3a3.2 3.2 0 0 0 .3 5.3A3 3 0 0 0 7.2 19a2.8 2.8 0 0 0 4.8.5" />
    <path d="M12 6.2A3 3 0 0 1 17.4 5 3 3 0 0 1 20 9.3a3.2 3.2 0 0 1-.3 5.3 3 3 0 0 1-2.9 4.4 2.8 2.8 0 0 1-4.8.5" />
    <path d="M8 9.5h2M14 9.5h2M7.5 14h2.5M14 14h2.5" />
    <circle cx="7.5" cy="9.5" r=".6" /><circle cx="16.5" cy="9.5" r=".6" />
  </Svg>
);
export const IconAgents = (p: P) => (
  <Svg {...p}>
    <circle cx="12" cy="5" r="2.2" /><circle cx="5" cy="18.5" r="2.2" /><circle cx="19" cy="18.5" r="2.2" />
    <path d="m11 7-4.8 9.4M13 7l4.8 9.4M7.2 18.5h9.6" />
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
    <circle cx="12" cy="12" r="3" />
    <path d="M10.3 3h3.4l.5 2.3 1.6.9 2.2-.8 1.7 2.9-1.8 1.6v1.9l1.8 1.6-1.7 2.9-2.2-.8-1.6.9-.5 2.3h-3.4l-.5-2.3-1.6-.9-2.2.8-1.7-2.9 1.8-1.6v-1.9L3.6 8.3l1.7-2.9 2.2.8 1.6-.9z" />
  </Svg>
);
export const IconMic = (p: P) => (
  <Svg {...p}><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M9 21h6" /></Svg>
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
  <Svg {...p}>
    <path d="m4 20 7-7M14.5 9.5 20 4" /><path d="M13 4.5a3.5 3.5 0 0 0 4.6 4.6L20 11.5" />
    <path d="M4 4l3 1 4.5 4.5-2 2L5 7z" /><path d="m13 13 5.5 5.5a1.4 1.4 0 0 1-2 2L11 15" />
  </Svg>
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
