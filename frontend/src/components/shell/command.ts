/**
 * Local navigation commands typed in the command bar ("Vector, open Research", «فيكتور، افتح البحث»). They
 * are recognised in the browser, need no model and no network, and only ever open or close views: a command
 * can never start a tool, approve anything or switch on a microphone or camera. Anything else goes to the
 * conversation (when the profile offers it). The future voice path will hand its transcript to the same
 * parser, so speaking and typing behave the same way.
 */
import type { MessageKey } from "../../i18n/messages";
import type { ScreenId } from "../screens/types";

export type NavCommand =
  | { kind: "open"; screen: ScreenId; label: MessageKey }
  | { kind: "dashboard" }
  /** the modelling workspace (Reality Engine): its own layer, not a design-sheet screen */
  | { kind: "modeling" }
  /** the spatial intelligence workspace (camera perception); opening it never starts the camera */
  | { kind: "spatial" }
  /** the missions workspace (Mission Engine v0) */
  | { kind: "missions" }
  /** the research workspace: start, approve and read research runs */
  | { kind: "researchLab" }
  /** the integrated preview: every capability domain with a real operation to try */
  | { kind: "preview" }
  /** the Earth digital twin: globe, open data layers and Earth models */
  | { kind: "earth" }
  /** the engineering studio: a detailed design from the CAD engine, edited directly */
  | { kind: "studio" }
  /** the fiction-to-feasibility analyzer */
  | { kind: "feasibility" }
  /** the propulsion and flight workspace */
  | { kind: "flight" }
  /** the actuators and mechanisms workspace */
  | { kind: "actuators" }
  /** the robotics workspace: assembly cells, motion planning, kinematics */
  | { kind: "robotics" }
  /** the sensors workspace: fields of view, cameras, inertial units, calibration */
  | { kind: "sensors" }
  /** the headset workspace: display optics, overlay, head tracking, audio, radio, fit */
  | { kind: "headset" }
  /** the light lab: LEDs, drivers, cooling, diffusers, light guides, rooms */
  | { kind: "lighting" }
  /** the protection lab: cushions, impact, laminates, insulation, spacing, seals */
  | { kind: "protection" }
  /** the materials test lab: tensile, viscosity, spinning, joints, ageing, experiment plans */
  | { kind: "testlab" }
  | { kind: "machine" }
  | { kind: "electronics" }
  | { kind: "telemetry" }
  /** long projects: board, plan, decisions */
  | { kind: "projects" }
  | { kind: "vlab" }
  | { kind: "close" }
  | { kind: "home" };

type Target = { screen: ScreenId; label: MessageKey } | "dashboard" | "home" | "modeling" | "spatial" | "missions" | "researchLab" | "preview" | "earth" | "studio" | "feasibility" | "flight" | "actuators" | "robotics" | "sensors" | "headset" | "lighting" | "protection" | "testlab" | "machine" | "electronics" | "telemetry" | "projects" | "vlab";

// every name a workspace answers to, lower case; Arabic names with and without the article
const TARGETS: [string[], Target][] = [
  [["research", "البحث", "بحث"], { screen: "research", label: "dock.research" }],
  [["agents", "agent", "الوكلاء", "وكلاء"], { screen: "agents", label: "dock.agents" }],
  [["memory", "memories", "الذاكرة", "ذاكرة"], { screen: "memory", label: "dock.memory" }],
  [["projects", "project", "project board", "project plan", "المشاريع", "مشاريع", "لوحة المشروع"], "projects"],
  [["planner", "plans", "المخطط"], { screen: "planner", label: "dock.projects" }],
  [["tools", "tool", "device", "devices", "الأدوات", "أدوات", "الأجهزة"], { screen: "device", label: "dock.tools" }],
  [["models", "model", "intelligence", "brain", "النماذج", "نماذج", "الذكاء"], { screen: "models", label: "rail.brain" }],
  [["settings", "preferences", "الإعدادات", "إعدادات"], { screen: "settings", label: "top.settings" }],
  [["performance", "الأداء", "أداء"], { screen: "performance", label: "scr.performance.title" }],
  [["notifications", "proactive", "alerts", "الإشعارات", "إشعارات", "التنبيهات"], { screen: "proactive", label: "scr.proactive.title" }],
  [["platforms", "المنصات", "منصات"], { screen: "platforms", label: "scr.platforms.title" }],
  [["perception", "vision", "الإدراك", "إدراك"], { screen: "perception", label: "scr.perception.title" }],
  [["3d", "explain 3d", "explain", "ثلاثي الأبعاد"], { screen: "explain3d", label: "top.explain3d" }],
  [["core", "core states", "orb", "النواة", "نواة"], { screen: "core", label: "scr.core.title" }],
  [["modeling", "modelling", "modeler", "reality", "reality engine", "النمذجة", "نمذجة", "مساحة النمذجة"], "modeling"],
  [["spatial", "spatial intelligence", "spatial workspace", "الذكاء المكاني", "المساحة المكانية"], "spatial"],
  [["missions", "mission control", "mission workspace", "المهام", "مساحة المهام"], "missions"],
  [["research lab", "investigations", "investigation", "مختبر البحث", "التحقيقات"], "researchLab"],
  [["preview", "integrated preview", "capability preview", "المعاينة", "معاينة", "المعاينة المتكاملة"], "preview"],
  [["earth", "earth twin", "globe", "planet", "الأرض", "التوأم الرقمي للأرض", "الكرة الأرضية"], "earth"],
  [["studio", "engineering studio", "design studio", "cad studio", "الاستوديو", "الاستوديو الهندسي", "استوديو التصميم"], "studio"],
  [["feasibility", "fiction to feasibility", "feasibility lab", "feasibility analyzer", "الجدوى", "من الخيال إلى الجدوى", "تحليل الجدوى"], "feasibility"],
  [["flight", "flight lab", "propulsion", "propulsion and flight", "الطيران", "الدفع والطيران", "مختبر الطيران"], "flight"],
  [["actuators", "actuator", "actuator lab", "mechanisms", "gears", "gear lab", "drives", "المشغلات", "المشغّلات", "الآليات", "التروس", "المشغّلات والآليات"], "actuators"],
  [["robotics", "robots", "robot", "robot lab", "assembly cell", "robot cell", "الروبوتات", "الروبوت", "خلية التجميع"], "robotics"],
  [["sensors", "sensor", "sensor lab", "sensing", "المستشعرات", "المستشعر", "الحساسات"], "sensors"],
  [["headset", "headset lab", "head display", "head-mounted display", "optics lab", "audio lab", "سماعة الرأس", "شاشة الرأس", "مختبر البصريات"], "headset"],
  [["light lab", "lighting", "lighting lab", "led lab", "lamps", "مختبر الإضاءة", "الإضاءة"], "lighting"],
  [["protection lab", "protection", "impact lab", "insulation", "seals", "laminates", "مختبر الحماية", "الحماية"], "protection"],
  [["machine lab", "machine design", "machines", "systems lab", "robot arm design", "مختبر الآلات", "تصميم الآلات"], "machine"],
  [["live telemetry", "telemetry", "live readings", "sensor stream", "القياس عن بعد", "القراءات الحية"], "telemetry"],
  [["electronics lab", "electronics", "circuit lab", "circuits", "circuit board", "pcb", "firmware", "مختبر الإلكترونيات", "الإلكترونيات", "الدوائر", "لوحة مطبوعة"], "electronics"],
  [["materials test lab", "test lab", "testlab", "materials lab", "polymer lab", "experiment plan", "مختبر المواد", "مختبر اختبار المواد"], "testlab"],
  [["virtual laboratory", "virtual lab", "vlab", "laboratory", "experiments", "investigations", "benchmarks", "المختبر الافتراضي", "المختبر", "التجارب", "التحقيقات"], "vlab"],
  [["dashboard", "dash", "workspaces", "workspace", "اللوحة", "لوحة التحكم"], "dashboard"],
  [["home", "الرئيسية", "الشاشة الرئيسية"], "home"],
];

// longer phrases first: "show me" must not stop at "show"
const OPEN = /^(?:show me|open up|open|show|go to|switch to|launch|bring up|افتح|اعرض|اذهب إلى|اذهب الى|انتقل إلى|انتقل الى)\s+/u;
const CLOSE = /^(?:close|close it|close this|close window|dismiss|أغلق|اغلق|أغلقها|اغلقها|أغلق النافذة)$/u;
const HOME = /^(?:go home|go back home|back home|return home|home|sleep|ارجع للرئيسية|ارجع إلى الرئيسية|ارجع الى الرئيسية|عد إلى الرئيسية|عد الى الرئيسية|الرئيسية)$/u;
const WAKE = /^(?:(?:hey|ok|okay)\s+)?(?:vector|v\.e\.c\.t\.o\.r\.?|فيكتور)\s*[,،:]?\s*/u;
const FILLER = /^(?:the|my|ال)\s+/u;
const SUFFIX = /\s+(?:workspace|screen|window|panel|page|tab|please)$/u;

/** The navigation command in `text`, or null when it is not one (then it is a message for the conversation). */
export function parseCommand(text: string): NavCommand | null {
  let s = text.trim().toLowerCase().replace(/[.!؟?]+$/u, "").replace(/\s+/gu, " ");
  s = s.replace(WAKE, "");
  if (CLOSE.test(s)) return { kind: "close" };
  if (HOME.test(s)) return { kind: "home" };
  const m = OPEN.exec(s);
  if (!m) return null;
  let rest = s.slice(m[0].length).replace(FILLER, "");
  while (SUFFIX.test(rest)) rest = rest.replace(SUFFIX, "");
  for (const [names, target] of TARGETS) {
    if (!names.includes(rest)) continue;
    if (target === "dashboard") return { kind: "dashboard" };
    if (target === "home") return { kind: "home" };
    if (target === "modeling") return { kind: "modeling" };
    if (target === "spatial") return { kind: "spatial" };
    if (target === "missions") return { kind: "missions" };
    if (target === "researchLab") return { kind: "researchLab" };
    if (target === "preview") return { kind: "preview" };
    if (target === "earth") return { kind: "earth" };
    if (target === "studio") return { kind: "studio" };
    if (target === "feasibility") return { kind: "feasibility" };
    if (target === "flight") return { kind: "flight" };
    if (target === "actuators") return { kind: "actuators" };
    if (target === "robotics") return { kind: "robotics" };
    if (target === "sensors") return { kind: "sensors" };
    if (target === "headset") return { kind: "headset" };
    if (target === "lighting") return { kind: "lighting" };
    if (target === "protection") return { kind: "protection" };
    if (target === "machine") return { kind: "machine" };
    if (target === "electronics") return { kind: "electronics" };
    if (target === "projects") return { kind: "projects" };
    if (target === "telemetry") return { kind: "telemetry" };
    if (target === "testlab") return { kind: "testlab" };
    if (target === "vlab") return { kind: "vlab" };
    return { kind: "open", ...target };
  }
  return null;
}
