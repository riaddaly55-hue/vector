/** Static scenery behind the HUD: vignette, spotlight, glass frame and reflective floor. */
export function Backdrop() {
  return (
    <div className="vx-backdrop" aria-hidden>
      <div className="vx-bg-spot" />
      <div className="vx-bg-streaks" />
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
          <linearGradient id="vxFloor" x1="0" x2="1">
            <stop offset="0" stopColor="#cfe2ea" stopOpacity="0" />
            <stop offset=".12" stopColor="#cfe2ea" stopOpacity=".5" />
            <stop offset=".5" stopColor="#cfe2ea" stopOpacity=".12" />
            <stop offset=".88" stopColor="#cfe2ea" stopOpacity=".5" />
            <stop offset="1" stopColor="#cfe2ea" stopOpacity="0" />
          </linearGradient>
          <radialGradient id="vxPool" cx=".5" cy=".5" r=".5">
            <stop offset="0" stopColor="#a9d8e6" stopOpacity=".22" />
            <stop offset="1" stopColor="#a9d8e6" stopOpacity="0" />
          </radialGradient>
        </defs>
        {/* glass sweep and frame around the side rail: they follow the rail to the right edge in RTL */}
        <g className="vx-bg-rail">
          <path d="M 62 0 Q 30 70 18 160" stroke="#cfe0e6" strokeOpacity=".35" strokeWidth="1.2" fill="none" />
          <path d="M 112 118 Q 52 160 40 380 Q 34 560 92 690" stroke="url(#vxFrame)" strokeWidth="1.6" fill="none" />
          <path d="M 33 300 Q 28 360 31 420" stroke="url(#vxFrameCyan)" strokeWidth="3" fill="none" />
          <path d="M 126 120 Q 70 165 62 390 Q 58 560 108 676" stroke="#d7e6ec" strokeOpacity=".06" strokeWidth="1" fill="none" />
        </g>
        {/* stage floor */}
        <path d="M 0 705 Q 380 668 808 664 Q 1240 668 1600 705" stroke="url(#vxFloor)" strokeWidth="1.6" fill="none" />
        <path d="M 0 790 Q 400 738 808 732 Q 1220 738 1600 790" stroke="url(#vxFloor)" strokeWidth="1" fill="none" opacity=".6" />
        <path d="M 1140 650 Q 1420 660 1600 712" stroke="#d7e6ec" strokeOpacity=".22" strokeWidth="1.4" fill="none" />
        <ellipse cx="808" cy="735" rx="360" ry="34" fill="url(#vxPool)" />
        <path d="M 808 760 L 790 900" stroke="#cfe2ea" strokeOpacity=".08" strokeWidth="1" />
      </svg>
    </div>
  );
}
