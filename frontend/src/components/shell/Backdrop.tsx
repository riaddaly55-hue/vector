/**
 * Dashboard chrome behind the side rail: the glass sweep and frame lines of the (superseded, cyan) design
 * sheet, kept until the workspaces are restyled. The spotlight, beams, floor lines and the light pool under
 * the old core were removed on 2026-12-10: the background is pure black and nothing may sit under the Orb
 * (docs/orb-identity-and-motion-spec.md, I-3 and I-4).
 */
export function Backdrop() {
  return (
    <div className="vx-backdrop" aria-hidden>
      <svg className="vx-bg-lines" viewBox="0 0 1600 900" preserveAspectRatio="none">
        <defs>
          <linearGradient id="vxFrame" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#d7e6ec" stopOpacity=".05" />
            <stop offset=".12" stopColor="#d7e6ec" stopOpacity=".35" />
            <stop offset=".45" stopColor="#d7e6ec" stopOpacity=".18" />
            <stop offset=".8" stopColor="#d7e6ec" stopOpacity=".28" />
            <stop offset="1" stopColor="#d7e6ec" stopOpacity="0" />
          </linearGradient>
          <linearGradient id="vxFrameCyan" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#5ff0f8" stopOpacity="0" />
            <stop offset=".5" stopColor="#7ff6ff" stopOpacity=".95" />
            <stop offset="1" stopColor="#5ff0f8" stopOpacity="0" />
          </linearGradient>
        </defs>
        {/* glass sweep and frame around the side rail: they follow the rail to the right edge in RTL */}
        <g className="vx-bg-rail">
          <path d="M 62 0 Q 30 70 18 160" stroke="#cfe0e6" strokeOpacity=".35" strokeWidth="1.2" fill="none" />
          <path d="M 112 118 Q 52 160 40 380 Q 34 560 92 690" stroke="url(#vxFrame)" strokeWidth="1.6" fill="none" />
          <path d="M 33 300 Q 28 360 31 420" stroke="url(#vxFrameCyan)" strokeWidth="3" fill="none" />
          <path d="M 126 120 Q 70 165 62 390 Q 58 560 108 676" stroke="#d7e6ec" strokeOpacity=".06" strokeWidth="1" fill="none" />
        </g>
      </svg>
    </div>
  );
}
