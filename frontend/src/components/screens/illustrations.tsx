/*
 * Decorative illustrations of the design-sheet screens, drawn as SVG in window px (measured on
 * the sheet). They carry no data except where a prop says so; aria-hidden throughout.
 *
 * They are drawn in the V.E.C.T.O.R. identity (docs/design/vector-design-system.md): black glass, neutral
 * metal, and light in the accent, so they follow Settings > Appearance. Wherever a device shows the
 * application, its screen shows the official Orb art itself, translated and scaled uniformly (spec I-1,
 * I-2): there is no drawn or recoloured stand-in for the Orb anywhere.
 */
import { useId } from "react";
import { ORB_ART } from "../../orb/art";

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

/**
 * Box of the official Orb art with its centre at (cx, cy) and its r95 equal to r: a uniform scale and a
 * translation, nothing else (the same placement rule as the stage Orb and the core-states strip).
 */
export function orbArtBox(cx: number, cy: number, r: number) {
  const k = r / ORB_ART.radius;
  return { x: cx - ORB_ART.anchor.x * k, y: cy - ORB_ART.anchor.y * k, width: ORB_ART.width * k, height: ORB_ART.height * k };
}

/** The official Orb art inside an SVG illustration, clipped to the device screen it is shown on. */
function OrbOnScreen({ cx, cy, r, clip }: { cx: number; cy: number; r: number; clip: string }) {
  return <image href={ORB_ART.url} {...orbArtBox(cx, cy, r)} clipPath={`url(#${clip})`} />;
}

const slab = (cx: number, cy: number, a: number, b: number, t: number) => ({
  top: `M${cx} ${cy - b}L${cx + a} ${cy}L${cx} ${cy + b}L${cx - a} ${cy}Z`,
  left: `M${cx - a} ${cy}L${cx} ${cy + b}L${cx} ${cy + b + t}L${cx - a} ${cy + t}Z`,
  right: `M${cx} ${cy + b}L${cx + a} ${cy}L${cx + a} ${cy + t}L${cx} ${cy + b + t}Z`,
});

/** One glass plate: amber edges, a faint lit top and a bright rim. */
function Plate({ cx, cy, a, b, t, glow, inner }: { cx: number; cy: number; a: number; b: number; t: number; glow: string; inner?: boolean }) {
  const p = slab(cx, cy, a, b, t);
  const q = slab(cx, cy, a * 0.36, b * 0.36, 0);
  return (
    <g>
      <path d={p.left} fill="var(--vx-accent)" fillOpacity="0.5" />
      <path d={p.right} fill="var(--vx-accent)" fillOpacity="0.32" />
      <path d={p.top} fill="var(--vx-accent)" fillOpacity="0.16" stroke="var(--vx-accent-bright)" strokeWidth="1.1" filter={`url(#${glow})`} />
      {inner && <path d={q.top} fill="var(--vx-accent-bright)" fillOpacity="0.22" stroke="var(--vx-accent-hot)" strokeWidth="0.9" filter={`url(#${glow})`} />}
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
      <defs><Glow id={g} sd={1.7} /></defs>
      <Plate cx={cx} cy={67} a={31} b={11.5} t={3.5} glow={g} />
      <Plate cx={cx} cy={46} a={31} b={11.5} t={3.5} glow={g} />
      <g filter={`url(#${g})`} stroke="var(--vx-accent-bright)" strokeWidth="1.1">
        <path d={`M${cx - 21} 11v19L${cx} 38l21-8V11`} fill="var(--vx-accent)" fillOpacity="0.3" />
        <path d={`M${cx} 19v19`} />
        <path d={top.top} fill="var(--vx-accent-bright)" fillOpacity="0.4" />
      </g>
      <circle cx={cx} cy={11} r="2.4" fill="var(--vx-accent-hot)" filter={`url(#${g})`} />
    </svg>
  );
}

/** Memory: four stacked glass plates, the top one with an inset (60×83). */
export function MemoryStack() {
  const g = useUid();
  return (
    <svg width="62" height="84" viewBox="0 0 62 84" aria-hidden className="vx-ill">
      <defs><Glow id={g} sd={1.6} /></defs>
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
      <defs><Glow id={g} sd={1.4} /></defs>
      <g transform="skewY(4) translate(0 -3)">
        <rect x="3" y="3" width="77" height="60" rx="3" fill="#000" fillOpacity="0.6" stroke="var(--vx-accent-bright)" strokeWidth="1.1" filter={`url(#${g})`} />
        <rect x="8" y="8" width="10" height="2" rx="1" fill="var(--vx-grey-300)" fillOpacity="0.7" />
        <path d="M64 9h3M69 9h3M74 9h2" stroke="var(--vx-grey-300)" strokeOpacity="0.7" strokeWidth="1.4" />
        {[22, 35, 48].map((x) => <path key={x} d={`M${x} 14v44`} stroke="var(--vx-grey-50)" strokeOpacity="0.12" strokeWidth="0.6" />)}
        {rows.map((f, i) => {
          const x = 10 + i * 9;
          const w = 8 + Math.max(0, Math.min(1, f)) * 26;
          return <rect key={i} x={x} y={17 + i * 7} width={w} height="3" rx="1.5" fill="var(--vx-accent)" opacity={0.45 + 0.55 * Math.min(1, f + 0.2)} filter={`url(#${g})`} />;
        })}
      </g>
    </svg>
  );
}

/** Device: a laptop in three-quarter view running the client (171×104). `caption` is real host data. */
export function Laptop({ caption }: { caption: string }) {
  const clip = useUid();
  return (
    <svg width="171" height="104" viewBox="0 0 171 104" aria-hidden className="vx-ill">
      <defs>
        <clipPath id={clip}><path d="M45 19L156 12.5L150.5 78.5L47 83Z" /></clipPath>
      </defs>
      <path d="M41 15L160 8L154 82L43 87Z" fill="var(--vx-grey-900)" stroke="var(--vx-grey-400)" strokeWidth="1" />
      <path d="M45 19L156 12.5L150.5 78.5L47 83Z" fill="#000" />
      <OrbOnScreen cx={99} cy={52} r={15} clip={clip} />
      <text x="98" y="27" textAnchor="middle" className="vx-ill-caption">{caption}</text>
      <path d="M43 87L154 82L168 96L4 96Z" fill="var(--vx-grey-600)" stroke="var(--vx-grey-300)" strokeWidth="0.7" />
      <path d="M20 90.5L150 86.5M17 93L157 89" stroke="#000" strokeOpacity="0.5" strokeWidth="1.2" />
      <path d="M4 96L168 96L167 98.5L6 99Z" fill="var(--vx-grey-400)" />
    </svg>
  );
}

/** Screens of the device family (x, y, w, h, corner radius), tile px. */
const SCREENS: [number, number, number, number, number][] = [
  [54, 42.5, 115, 83, 0], [178, 63, 87, 62, 0], [278.5, 76, 35, 66, 1.5], [320.5, 104, 20, 40, 1.5],
];
/** The Orb on each screen: centre and r95, tile px. */
const DEVICE_ORBS: [number, number, number][] = [[111.5, 76, 22], [221.5, 88, 17], [296, 105, 10.5], [330.5, 120, 7]];

/** Platforms: monitor, laptop, tablet and phone running the client (tile px, 300×114 from x 48, y 36). */
export function DeviceFamily() {
  const base = useUid();
  return (
    <svg width="300" height="116" viewBox="48 36 300 116" aria-hidden className="vx-ill vx-devices">
      <defs>
        {SCREENS.map(([x, y, w, h, rx], i) => (
          <clipPath key={i} id={`${base}s${i}`}><rect x={x} y={y} width={w} height={h} rx={rx} /></clipPath>
        ))}
      </defs>
      {/* monitor */}
      <rect x="50" y="38.5" width="123" height="91" rx="3" className="vx-device-body" strokeWidth="1" />
      <path d="M103 129.5h18l2 9h-22z" fill="var(--vx-grey-600)" />
      <ellipse cx="112" cy="141.5" rx="24" ry="3.2" fill="var(--vx-grey-500)" />
      {/* laptop */}
      <rect x="174" y="59" width="95" height="70" rx="3" className="vx-device-body" strokeWidth="1" />
      <path d="M150 131h144l-4 15H156z" fill="var(--vx-grey-600)" stroke="var(--vx-grey-300)" strokeWidth="0.6" />
      <path d="M160 135h124M162 139h120" stroke="#000" strokeOpacity="0.55" strokeWidth="1.3" />
      {/* tablet + phone */}
      <rect x="275.5" y="71.5" width="41" height="75" rx="4" className="vx-device-body" strokeWidth="1" />
      <rect x="318" y="100.5" width="25" height="47" rx="3.5" className="vx-device-body" strokeWidth="0.9" />
      {/* black screens, each running the client: the official Orb and the wordmark */}
      {SCREENS.map(([x, y, w, h, rx], i) => <rect key={i} x={x} y={y} width={w} height={h} rx={rx} fill="#000" />)}
      {DEVICE_ORBS.map(([x, y, r], i) => <OrbOnScreen key={i} cx={x} cy={y} r={r} clip={`${base}s${i}`} />)}
      <text x="111.5" y="120" textAnchor="middle" className="vx-ill-mark" fontSize="6.3">V.E.C.T.O.R.</text>
      <text x="221.5" y="120.5" textAnchor="middle" className="vx-ill-mark" fontSize="4.6">V.E.C.T.O.R.</text>
      <path d="M287 135h3M292 135h3M297 135h3M302 135h3" stroke="var(--vx-accent)" strokeOpacity="0.8" strokeWidth="1.2" />
      <path d="M325 140h2M329 140h2M333 140h2" stroke="var(--vx-accent)" strokeOpacity="0.8" strokeWidth="1" />
    </svg>
  );
}

/** Platforms: cloud sync ring (70×70 around its centre). */
export function CloudSync() {
  const g = useUid();
  return (
    <svg width="72" height="72" viewBox="0 0 72 72" aria-hidden className="vx-ill">
      <defs><Glow id={g} sd={1.5} /></defs>
      <circle cx="36" cy="36" r="34" fill="var(--vx-accent-faint)" stroke="var(--vx-accent)" strokeWidth="1" filter={`url(#${g})`} />
      <g fill="none" stroke="var(--vx-accent-bright)" strokeWidth="1.2" strokeLinecap="round" filter={`url(#${g})`}>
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
      <defs><Glow id={g} sd={1.5} /></defs>
      <g transform="rotate(4 34 40)" fill="none" stroke="var(--vx-accent-bright)" strokeLinecap="round" strokeLinejoin="round" filter={`url(#${g})`}>
        <rect x="5" y="12" width="56" height="62" rx="6" fill="var(--vx-accent-faint)" strokeWidth="1.8" />
        <path d="M5 28h56" strokeWidth="1.3" />
        <path d="M21 5v13M45 5v13" strokeWidth="3.4" />
        <path d="M22 50l9 9 16-18" strokeWidth="2.8" />
      </g>
    </svg>
  );
}

/** 3D explain: the projection rings of the (not yet built) viewer (378×227 viewer area). */
export function HoloStand() {
  const g = useUid();
  const beam = useUid();
  return (
    <svg width="378" height="227" viewBox="0 0 378 227" aria-hidden className="vx-ill">
      <defs>
        <Glow id={g} sd={1.6} />
        <linearGradient id={beam} x1="0" y1="1" x2="0" y2="0">
          <stop offset="0" className="vx-holo-beam-in" />
          <stop offset="1" className="vx-holo-beam-out" />
        </linearGradient>
      </defs>
      <path d="M150 200L170 60h38l20 140z" fill={`url(#${beam})`} />
      <g fill="none" filter={`url(#${g})`}>
        <ellipse cx="189" cy="203" rx="146" ry="19" className="vx-holo-ring" strokeOpacity="0.35" strokeWidth="1" />
        <ellipse cx="189" cy="201" rx="118" ry="14" className="vx-holo-ring" strokeOpacity="0.8" strokeWidth="1.5" />
        <ellipse cx="189" cy="200" rx="84" ry="9.5" stroke="var(--vx-accent-bright)" strokeWidth="1" />
        <ellipse cx="189" cy="199.5" rx="48" ry="5.5" stroke="var(--vx-accent-hot)" strokeWidth="0.9" />
      </g>
    </svg>
  );
}

/** Perception: image frame corner brackets (156×102). */
export function FrameBrackets() {
  return (
    <svg width="156" height="102" viewBox="0 0 156 102" aria-hidden className="vx-ill">
      <g fill="none" stroke="var(--vx-accent)" strokeWidth="1.3" strokeLinecap="square">
        <path d="M8 18V8h10M138 8h10v10M148 84v10h-10M18 94H8V84" />
      </g>
    </svg>
  );
}
