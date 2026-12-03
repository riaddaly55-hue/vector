/*
 * Decorative illustrations of the design-sheet screens, drawn as SVG in window px (measured on
 * the sheet). They carry no data except where a prop says so; aria-hidden throughout.
 */
import { useId } from "react";

const useUid = () => useId().replace(/:/g, "");

/** Soft glow filter (blur + merge with the source). */
function Glow({ id, sd = 1.2 }: { id: string; sd?: number }) {
  return (
    <filter id={id} x="-50%" y="-50%" width="200%" height="200%">
      <feGaussianBlur stdDeviation={sd} result="b" />
      <feMerge>
        <feMergeNode in="b" />
        <feMergeNode in="SourceGraphic" />
      </feMerge>
    </filter>
  );
}

const slab = (cx: number, cy: number, a: number, b: number, t: number) => ({
  top: `M${cx} ${cy - b}L${cx + a} ${cy}L${cx} ${cy + b}L${cx - a} ${cy}Z`,
  left: `M${cx - a} ${cy}L${cx} ${cy + b}L${cx} ${cy + b + t}L${cx - a} ${cy + t}Z`,
  right: `M${cx} ${cy + b}L${cx + a} ${cy}L${cx + a} ${cy + t}L${cx} ${cy + b + t}Z`,
});

function Plate({ cx, cy, a, b, t, glow, inner }: { cx: number; cy: number; a: number; b: number; t: number; glow: string; inner?: boolean }) {
  const p = slab(cx, cy, a, b, t);
  const q = slab(cx, cy, a * 0.36, b * 0.36, 0);
  return (
    <g>
      <path d={p.left} fill="rgba(50,200,235,0.5)" />
      <path d={p.right} fill="rgba(35,160,205,0.45)" />
      <path d={p.top} fill="rgba(80,220,250,0.32)" stroke="#bdfbff" strokeWidth="1.3" filter={`url(#${glow})`} />
      {inner && <path d={q.top} fill="rgba(120,235,255,0.2)" stroke="#bdfbff" strokeWidth="1.1" filter={`url(#${glow})`} />}
    </g>
  );
}

/** Models: a glowing cube above two stacked plates (65×85). */
export function LayerCube() {
  const g = useUid();
  const cx = 32.5;
  const top = slab(cx, 11, 21, 8, 0);
  return (
    <svg width="66" height="86" viewBox="0 0 66 86" aria-hidden className="vx-ill">
      <defs><Glow id={g} sd={2} /></defs>
      <Plate cx={cx} cy={67} a={31} b={11.5} t={3.5} glow={g} />
      <Plate cx={cx} cy={46} a={31} b={11.5} t={3.5} glow={g} />
      <g filter={`url(#${g})`} stroke="#bdfbff" strokeWidth="1.3">
        <path d={`M${cx - 21} 11v19L${cx} 38l21-8V11`} fill="rgba(50,200,235,0.35)" />
        <path d={`M${cx} 19v19`} />
        <path d={top.top} fill="rgba(90,225,250,0.45)" />
      </g>
      <circle cx={cx} cy={11} r="2.6" fill="#f2feff" filter={`url(#${g})`} />
    </svg>
  );
}

/** Memory: four stacked glass plates, the top one with an inset (60×83). */
export function MemoryStack() {
  const g = useUid();
  return (
    <svg width="62" height="84" viewBox="0 0 62 84" aria-hidden className="vx-ill">
      <defs><Glow id={g} sd={1.9} /></defs>
      {[70, 51, 32, 13].map((cy, i) => <Plate key={cy} cx={31} cy={cy} a={29} b={9} t={2.5} glow={g} inner={i === 3} />)}
    </svg>
  );
}

/** Planner "Plan" card: a tilted screen with one bar per roadmap phase (fractions 0..1). */
export function GanttCard({ bars }: { bars: number[] }) {
  const g = useUid();
  const rows = bars.slice(0, 6);
  return (
    <svg width="84" height="70" viewBox="0 0 84 70" aria-hidden className="vx-ill">
      <defs><Glow id={g} sd={1.6} /></defs>
      <g transform="skewY(4) translate(0 -3)">
        <rect x="3" y="3" width="77" height="60" rx="6" fill="rgba(14,52,66,0.75)" stroke="#8ff2ff" strokeWidth="1.6" filter={`url(#${g})`} />
        <rect x="8" y="8" width="10" height="2" rx="1" fill="rgba(150,230,245,0.6)" />
        <path d="M64 9h3M69 9h3M74 9h2" stroke="rgba(150,230,245,0.6)" strokeWidth="1.4" />
        {[22, 35, 48].map((x) => <path key={x} d={`M${x} 14v44`} stroke="rgba(120,200,220,0.14)" strokeWidth="0.6" />)}
        {rows.map((f, i) => {
          const x = 10 + i * 9;
          const w = 8 + Math.max(0, Math.min(1, f)) * 26;
          return <rect key={i} x={x} y={17 + i * 7} width={w} height="3" rx="1.5" fill="var(--vx-accent)" opacity={0.45 + 0.55 * Math.min(1, f + 0.2)} filter={`url(#${g})`} />;
        })}
      </g>
    </svg>
  );
}

/** Device: a laptop in three-quarter view inside a framed panel (171×104). `caption` is real host data. */
export function Laptop({ caption }: { caption: string }) {
  const g = useUid();
  const w = useUid();
  return (
    <svg width="171" height="104" viewBox="0 0 171 104" aria-hidden className="vx-ill">
      <defs>
        <Glow id={g} sd={1.2} />
        <linearGradient id={w} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#0a1a3a" />
          <stop offset="0.55" stopColor="#0d2a6e" />
          <stop offset="1" stopColor="#06102a" />
        </linearGradient>
      </defs>
      <path d="M41 15L160 8L154 82L43 87Z" fill="#0b1420" stroke="rgba(170,190,205,0.75)" strokeWidth="1.2" />
      <path d="M45 19L156 12.5L150.5 78.5L47 83Z" fill={`url(#${w})`} />
      <g fill="none" strokeLinecap="round" filter={`url(#${g})`}>
        <path d="M70 70c8-22 22-36 44-40 10-2 22 2 30 10" stroke="#2f7dff" strokeWidth="5" opacity="0.75" />
        <path d="M78 72c6-16 18-27 36-31 9-2 19 1 26 8" stroke="#4aa2ff" strokeWidth="3.5" opacity="0.8" />
        <path d="M88 74c5-11 14-19 27-22 7-1 14 1 20 6" stroke="#8cc8ff" strokeWidth="2" opacity="0.85" />
        <path d="M62 66c10-28 30-44 58-47" stroke="#1d5bd6" strokeWidth="7" opacity="0.45" />
      </g>
      <text x="98" y="31" textAnchor="middle" className="vx-ill-caption">{caption}</text>
      <path d="M43 87L154 82L168 96L4 96Z" fill="#7f8b98" stroke="rgba(220,230,240,0.8)" strokeWidth="0.8" />
      <path d="M20 90.5L150 86.5M17 93L157 89" stroke="rgba(30,40,52,0.55)" strokeWidth="1.2" />
      <path d="M4 96L168 96L167 98.5L6 99Z" fill="#a8b4c0" />
    </svg>
  );
}

/** Silk orb: a glass sphere with crossing light filaments (theme and core-style swatches, device screens). */
export function SilkOrb({ r, color, lines = 3, dim = false }: { r: number; color: string; lines?: number; dim?: boolean }) {
  const g = useUid();
  const fill = useUid();
  const clip = useUid();
  const s = r * 2 + 8;
  const c = s / 2;
  const curves = [
    `M${c - r} ${c + r * 0.25}C${c - r * 0.3} ${c - r * 0.95} ${c + r * 0.45} ${c + r * 0.85} ${c + r} ${c - r * 0.3}`,
    `M${c - r * 0.6} ${c - r * 0.85}C${c - r * 0.1} ${c - r * 0.1} ${c + r * 0.05} ${c + r * 0.35} ${c + r * 0.5} ${c + r}`,
    `M${c - r} ${c - r * 0.15}C${c - r * 0.2} ${c + r * 0.55} ${c + r * 0.5} ${c - r * 0.65} ${c + r} ${c + r * 0.1}`,
    `M${c - r * 0.25} ${c + r}C${c - r * 0.45} ${c + r * 0.2} ${c + r * 0.25} ${c - r * 0.45} ${c + r * 0.2} ${c - r}`,
    `M${c - r * 0.9} ${c + r * 0.55}C${c - r * 0.2} ${c + r * 0.05} ${c + r * 0.35} ${c + r * 0.4} ${c + r * 0.95} ${c + r * 0.45}`,
  ];
  return (
    <svg width={s} height={s} viewBox={`0 0 ${s} ${s}`} aria-hidden className="vx-ill">
      <defs>
        <Glow id={g} sd={Math.max(0.8, r * 0.06)} />
        <radialGradient id={fill} cx="0.45" cy="0.4" r="0.65">
          <stop offset="0" stopColor={color} stopOpacity={dim ? 0.05 : 0.12} />
          <stop offset="0.75" stopColor={color} stopOpacity={dim ? 0.08 : 0.18} />
          <stop offset="1" stopColor={color} stopOpacity={dim ? 0.3 : 0.55} />
        </radialGradient>
        <clipPath id={clip}><circle cx={c} cy={c} r={r} /></clipPath>
      </defs>
      <circle cx={c} cy={c} r={r} fill={`url(#${fill})`} stroke={color} strokeWidth={Math.max(0.8, r * 0.05)} filter={`url(#${g})`} opacity={dim ? 0.7 : 1} />
      <g clipPath={`url(#${clip})`} fill="none" stroke={color} strokeWidth={Math.max(0.5, r * 0.035)} opacity={dim ? 0.5 : 0.85} filter={`url(#${g})`}>
        {curves.slice(0, lines).map((d) => <path key={d} d={d} />)}
      </g>
    </svg>
  );
}

const DEVICE_ORBS: [number, number, number][] = [[111.5, 76, 22], [221.5, 88, 17], [296, 105, 10.5], [330.5, 120, 7]];

/** Platforms: monitor, laptop, tablet and phone running the client (tile px, 300×114 from x 48, y 36). */
export function DeviceFamily() {
  const g = useUid();
  const scr = useUid();
  return (
    <svg width="300" height="116" viewBox="48 36 300 116" aria-hidden className="vx-ill">
      <defs>
        <Glow id={g} sd={1.3} />
        <linearGradient id={scr} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#050c14" />
          <stop offset="1" stopColor="#0b1a26" />
        </linearGradient>
      </defs>
      {/* monitor */}
      <rect x="50" y="38.5" width="123" height="91" rx="3" fill="#0c141c" stroke="rgba(170,195,210,0.8)" strokeWidth="1.2" />
      <rect x="54" y="42.5" width="115" height="83" fill={`url(#${scr})`} />
      <path d="M103 129.5h18l2 9h-22z" fill="#5d6b78" />
      <ellipse cx="112" cy="141.5" rx="24" ry="3.2" fill="#8794a1" />
      {/* laptop */}
      <rect x="174" y="59" width="95" height="70" rx="3" fill="#0c141c" stroke="rgba(170,195,210,0.8)" strokeWidth="1.1" />
      <rect x="178" y="63" width="87" height="62" fill={`url(#${scr})`} />
      <path d="M150 131h144l-4 15H156z" fill="#7d8996" stroke="rgba(220,230,240,0.75)" strokeWidth="0.7" />
      <path d="M160 135h124M162 139h120" stroke="rgba(25,35,45,0.6)" strokeWidth="1.3" />
      {/* tablet + phone */}
      <rect x="275.5" y="71.5" width="41" height="75" rx="4" fill="#0c141c" stroke="rgba(170,195,210,0.8)" strokeWidth="1.1" />
      <rect x="278.5" y="76" width="35" height="66" rx="1.5" fill={`url(#${scr})`} />
      <rect x="318" y="100.5" width="25" height="47" rx="3.5" fill="#0c141c" stroke="rgba(170,195,210,0.8)" strokeWidth="1" />
      <rect x="320.5" y="104" width="20" height="40" rx="1.5" fill={`url(#${scr})`} />
      {/* orbs and wordmarks */}
      <g fill="none" stroke="var(--vx-accent)" filter={`url(#${g})`}>
        {DEVICE_ORBS.map(([x, y, r]) => (
          <g key={x}>
            <circle cx={x} cy={y} r={r} strokeWidth={0.9} opacity="0.9" />
            <path d={`M${x - r} ${y + r * 0.2}C${x - r * 0.3} ${y - r} ${x + r * 0.4} ${y + r * 0.8} ${x + r} ${y - r * 0.3}`} strokeWidth={0.8} />
            <path d={`M${x - r * 0.7} ${y - r * 0.6}C${x} ${y - r * 0.1} ${x + r * 0.2} ${y + r * 0.3} ${x + r * 0.6} ${y + r * 0.8}`} strokeWidth={0.6} opacity="0.7" />
          </g>
        ))}
      </g>
      <text x="111.5" y="120" textAnchor="middle" className="vx-ill-mark" fontSize="6.3">V.E.C.T.O.R.</text>
      <text x="221.5" y="123" textAnchor="middle" className="vx-ill-mark" fontSize="4.6">V.E.C.T.O.R.</text>
      <path d="M287 135h3M292 135h3M297 135h3M302 135h3" stroke="rgba(150,220,235,0.7)" strokeWidth="1.2" />
      <path d="M325 140h2M329 140h2M333 140h2" stroke="rgba(150,220,235,0.7)" strokeWidth="1" />
    </svg>
  );
}

/** Platforms: cloud sync ring (70×70 around its centre). */
export function CloudSync() {
  const g = useUid();
  return (
    <svg width="72" height="72" viewBox="0 0 72 72" aria-hidden className="vx-ill">
      <defs><Glow id={g} sd={1.8} /></defs>
      <circle cx="36" cy="36" r="34" fill="rgba(20,120,160,0.12)" stroke="var(--vx-accent)" strokeWidth="1.2" filter={`url(#${g})`} />
      <g fill="none" stroke="var(--vx-accent-bright)" strokeWidth="1.3" strokeLinecap="round" filter={`url(#${g})`}>
        <path d="M14 30a23 23 0 0 1 38-12" />
        <path d="M49 13l3.5 5.5-6 1.2" />
        <path d="M58 42a23 23 0 0 1-38 12" />
        <path d="M23 59l-3.5-5.5 6-1.2" />
        <path d="M27 45a6.5 6.5 0 0 1-.8-12.9 9 9 0 0 1 17.3 2.4A5.3 5.3 0 0 1 44 45z" />
        <path d="M36 37v12M33 46l3 3 3-3" />
      </g>
    </svg>
  );
}

/** Proactive: calendar with a check mark (66×78). */
export function CalendarCheck() {
  const g = useUid();
  return (
    <svg width="68" height="80" viewBox="0 0 68 80" aria-hidden className="vx-ill">
      <defs><Glow id={g} sd={1.8} /></defs>
      <g transform="rotate(4 34 40)" fill="none" stroke="var(--vx-accent-bright)" strokeLinecap="round" strokeLinejoin="round" filter={`url(#${g})`}>
        <rect x="5" y="12" width="56" height="62" rx="9" fill="rgba(10,60,80,0.45)" strokeWidth="2.2" />
        <path d="M5 28h56" strokeWidth="1.6" />
        <path d="M21 5v13M45 5v13" strokeWidth="4" />
        <path d="M22 50l9 9 16-18" strokeWidth="3.2" />
      </g>
    </svg>
  );
}

/** 3D explain: the holographic stand of the (not yet built) viewer (378×227 viewer area). */
export function HoloStand() {
  const g = useUid();
  const beam = useUid();
  return (
    <svg width="378" height="227" viewBox="0 0 378 227" aria-hidden className="vx-ill">
      <defs>
        <Glow id={g} sd={2} />
        <linearGradient id={beam} x1="0" y1="1" x2="0" y2="0">
          <stop offset="0" stopColor="#57b8ff" stopOpacity="0.35" />
          <stop offset="1" stopColor="#57b8ff" stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d="M150 200L170 60h38l20 140z" fill={`url(#${beam})`} />
      <g fill="none" filter={`url(#${g})`}>
        <ellipse cx="189" cy="203" rx="146" ry="19" stroke="rgba(90,170,255,0.45)" strokeWidth="1.2" />
        <ellipse cx="189" cy="201" rx="118" ry="14" stroke="#58b6ff" strokeWidth="2" />
        <ellipse cx="189" cy="200" rx="84" ry="9.5" stroke="#8fd3ff" strokeWidth="1.2" />
        <ellipse cx="189" cy="199.5" rx="48" ry="5.5" stroke="#cdeeff" strokeWidth="1" />
      </g>
      <path d="M70 203c40 10 200 10 238 0" stroke="rgba(60,120,220,0.4)" strokeWidth="5" fill="none" filter={`url(#${g})`} />
    </svg>
  );
}

/** Perception: image frame corner brackets (156×102). */
export function FrameBrackets() {
  return (
    <svg width="156" height="102" viewBox="0 0 156 102" aria-hidden className="vx-ill">
      <g fill="none" stroke="var(--vx-accent)" strokeWidth="1.6" strokeLinecap="round">
        <path d="M8 18V8h10M138 8h10v10M148 84v10h-10M18 94H8V84" />
      </g>
    </svg>
  );
}
