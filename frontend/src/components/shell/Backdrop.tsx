/**
 * Dashboard chrome behind the side rail: a hairline glass sweep that frames the rail, warm white at low
 * alpha with one gold lit segment (the accent line of the V.E.C.T.O.R. design system). The background stays
 * pure black and nothing sits under the Orb (docs/orb-identity-and-motion-spec.md, I-3 and I-4).
 */
export function Backdrop() {
  return (
    <div className="vx-backdrop" aria-hidden>
      <svg className="vx-bg-lines" viewBox="0 0 1600 900" preserveAspectRatio="none">
        <defs>
          <linearGradient id="vxFrame" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#fff0dc" stopOpacity=".04" />
            <stop offset=".12" stopColor="#fff0dc" stopOpacity=".26" />
            <stop offset=".45" stopColor="#fff0dc" stopOpacity=".12" />
            <stop offset=".8" stopColor="#fff0dc" stopOpacity=".2" />
            <stop offset="1" stopColor="#fff0dc" stopOpacity="0" />
          </linearGradient>
          <linearGradient id="vxFrameLit" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" className="vx-bg-lit-clear" />
            <stop offset=".5" className="vx-bg-lit-core" />
            <stop offset="1" className="vx-bg-lit-clear" />
          </linearGradient>
        </defs>
        {/* glass sweep and frame around the side rail: they follow the rail to the right edge in RTL */}
        <g className="vx-bg-rail">
          <path d="M 62 0 Q 30 70 18 160" stroke="#fff0dc" strokeOpacity=".22" strokeWidth="1" fill="none" />
          <path d="M 112 118 Q 52 160 40 380 Q 34 560 92 690" stroke="url(#vxFrame)" strokeWidth="1.2" fill="none" />
          <path className="vx-bg-lit" d="M 33 300 Q 28 360 31 420" stroke="url(#vxFrameLit)" strokeWidth="2" fill="none" />
          <path d="M 126 120 Q 70 165 62 390 Q 58 560 108 676" stroke="#fff0dc" strokeOpacity=".05" strokeWidth="1" fill="none" />
        </g>
      </svg>
    </div>
  );
}
