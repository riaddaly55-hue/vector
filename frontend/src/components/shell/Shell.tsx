import { STUDIO_EVENT, STUDIO_TOOLS } from "../chat/View3D";
import type { StudioAsk } from "../chat/studioEvent";
import type { Lamp } from "../../render3d/lamps";
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore, type ComponentType, type FormEvent } from "react";
import { useLatestEvent, usePolling } from "../../api/hooks";
import type { ApprovalItem, CapabilitiesResponse, SystemStatus } from "../../api/types";
import { useI18n } from "../../i18n/I18n";
import type { MessageKey } from "../../i18n/messages";
import { chatCoreState, recentExpiry } from "../../chat/energy";
import type { ChatStore } from "../../chat/store";
import { ChatContext } from "../../chat/useChat";
import { ConversationDrawer } from "../chat/ConversationDrawer";
import {
  IconAgents, IconBell, IconBrain, IconCube, IconHierarchy, IconDatabase, IconFolder, IconGear, IconGrid,
  IconHome, IconLayers, IconMic, IconMicOff, IconNodes, IconSend, IconTerminal,
} from "../icons";
import { ActivityPanel } from "../panels/ActivityPanel";
import { Drawer, KV } from "../panels/Drawer";
import { IntelligencePanel } from "../panels/IntelligencePanel";
import { GraphSvg, KnowledgeGraphPanel } from "../panels/KnowledgeGraphPanel";
import { layoutCapabilityGraph } from "../panels/graphLayout";
import { maturityKey, ModulesPanel } from "../panels/ModulesPanel";
import { SystemPanel } from "../panels/SystemPanel";
import { ICON } from "../../theme/tokens";
import { TasksPanel } from "../panels/TasksPanel";
import { ScreenHost } from "../screens/ScreenHost";
import type { ScreenActions, ScreenData, ScreenId } from "../screens/types";
import { applyAccent, isOfferedAccent, saveCoreTier, storedAccent, storedCoreTier, type CoreTierSetting } from "../../theme/accent";
import { toCoreState, type CoreState } from "../../orb/states";
import { Frame } from "../ui/Frame";
import { Wordmark } from "../ui/Wordmark";
import { motion } from "../../motion/controller";
import { Presence } from "../../motion/Presence";
import { useGlide } from "../../motion/useGlide";
import { Backdrop } from "./Backdrop";
import { parseCommand } from "./command";
import { CoreSlot } from "./CoreSlot";
import { MissionTheater } from "./MissionTheater";
import { stageStyle, type StageFit } from "./stage";
import { useVoice } from "../../voice/useVoice";
import { useBrowserVoice } from "../../voice/useBrowserVoice";
import { perceptionApi } from "../../perception/api";
import { camera } from "../../perception/camera";
import "../../perception/perception.css";

type Icon = ComponentType<{ size?: number; strokeWidth?: number }>;

// The modelling workspace and three.js load only when it is opened (a separate chunk).
const ModelingWorkspace = lazy(() => import("../../reality/ModelingWorkspace"));
const PerceptionWorkspace = lazy(() => import("../../perception/PerceptionWorkspace"));
const EarthWorkspace = lazy(() => import("../../earth/EarthWorkspace"));
const ActuatorWorkspace = lazy(() => import("../../actuators/ActuatorWorkspace"));
const RoboticsWorkspace = lazy(() => import("../../robotics/RoboticsWorkspace"));
const SensorWorkspace = lazy(() => import("../../sensors/SensorWorkspace"));
const HeadsetWorkspace = lazy(() => import("../../headset/HeadsetWorkspace"));
const LightWorkspace = lazy(() => import("../../lighting/LightWorkspace"));
const ProtectWorkspace = lazy(() => import("../../protection/ProtectWorkspace"));
const ElectronicsWorkspace = lazy(() => import("../../electronics/ElectronicsWorkspace"));
const ProjectsWorkspace = lazy(() => import("../../projects/ProjectsWorkspace"));
const TelemetryWorkspace = lazy(() => import("../../telemetry/TelemetryWorkspace"));
const MachineWorkspace = lazy(() => import("../../machine/MachineWorkspace"));
const TestlabWorkspace = lazy(() => import("../../testlab/TestlabWorkspace"));
const VlabWorkspace = lazy(() => import("../../vlab/VlabWorkspace"));
const FlightWorkspace = lazy(() => import("../../flight/FlightWorkspace"));
const FeasibilityWorkspace = lazy(() => import("../../feasibility/FeasibilityWorkspace"));
const StudioWorkspace = lazy(() => import("../../studio/StudioWorkspace"));
const MissionWorkspace = lazy(() => import("../../missions/MissionWorkspace"));
const ResearchWorkspace = lazy(() => import("../../research/ResearchWorkspace"));
const PreviewWorkspace = lazy(() => import("../../preview/PreviewWorkspace"));

const voiceProblemKeys: Record<string, true> = Object.fromEntries(
  ["mic_denied", "mic_no_device", "mic_unsupported", "mic_failed", "socket_closed", "unavailable_tts", "unavailable_stt", "unavailable_vad"].map((k) => [`voice.problem.${k}`, true]),
);

// `to`: the design-sheet screen the item opens (null = the dashboard itself)
const RAIL: { key: MessageKey; Icon: Icon; y: number; x: number; to: ScreenId | null }[] = [
  // icon centres measured on the reference (fit_icons.cjs); the active item is drawn 1 px left
  { key: "dock.dash", Icon: IconHome, x: 100, y: 157.5, to: null },
  { key: "dock.research", Icon: IconLayers, x: 87, y: 229.5, to: "research" },
  { key: "dock.agents", Icon: IconNodes, x: 77.5, y: 300, to: "agents" },
  { key: "dock.tools", Icon: IconTerminal, x: 76, y: 369, to: "device" },
  { key: "dock.projects", Icon: IconFolder, x: 76.5, y: 438, to: "planner" },
  { key: "dock.memory", Icon: IconDatabase, x: 84, y: 509.5, to: "memory" },
  { key: "rail.brain", Icon: IconBrain, x: 98, y: 579, to: "models" },
];

// x = icon centre measured on the reference (fit_icons.cjs)
const DOCK: { key: MessageKey; Icon: Icon; x: number; to: ScreenId | null }[] = [
  { key: "dock.dash", Icon: IconGrid, x: 275.7, to: null },
  { key: "dock.research", Icon: IconLayers, x: 464.2, to: "research" },
  { key: "dock.projects", Icon: IconFolder, x: 674.7, to: "planner" },
  { key: "dock.agents", Icon: IconAgents, x: 882.2, to: "agents" },
  { key: "dock.tools", Icon: IconTerminal, x: 1079.2, to: "device" },
  { key: "dock.memory", Icon: IconDatabase, x: 1264.2, to: "memory" },
];
const DOCK_DIVIDERS = [397, 609, 817, 1012, 1200];

const fmtMb = (mb: number | null) => (mb === null ? "—" : mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${mb} MB`);

function useNow(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(id);
  }, []);
  return now;
}

type DrawerKind = "system" | "modules" | "guardian" | "graph" | "chat" | null;

interface ShellProps {
  fit: StageFit;
  /** The conversation, owned by the app so that it survives a return to the home screen. */
  chat: ChatStore;
  /** Return to the home screen (Esc when no drawer or screen is open). */
  onHome: () => void;
}

/**
 * The workspaces view: today the full dashboard and every screen it opens. It is never shown by default;
 * the owner opens it from the home screen (Orb or Ctrl/⌘+K). The Orb in its centre is the app-level
 * `OrbLayer` at `DASHBOARD_PLACEMENT`; this view draws no orb, pedestal or floor of its own.
 */
export function Shell({ fit, chat, onHome }: ShellProps) {
  const { t, lang } = useI18n();
  const status = usePolling<SystemStatus>("/system/status", 2000);
  const [held, setHeld] = useState<string | null>(null);
  const caps = usePolling<CapabilitiesResponse>("/capabilities", 60000);
  // pending requests plus approved ones that have not run yet (shown checked in Tasks)
  const approvals = usePolling<{ items: ApprovalItem[] }>("/guardian/approvals?include=approved", 3000);
  const coreEvent = useLatestEvent("core.state");
  const now = useNow();
  const [drawer, setDrawer] = useState<DrawerKind>(null);
  const [screenId, setScreenId] = useState<ScreenId | null>(null);
  // the modelling workspace: closed (null) or open on a scene (or on none yet)
  const [modeling, setModeling] = useState<{ sceneId: string | null } | null>(null);
  // the spatial intelligence workspace (camera perception, Day 5); the camera itself starts only from its button
  const [spatial, setSpatial] = useState(false);
  // the missions workspace (Mission Engine v0): closed (null) or open, optionally on one mission
  const [researchLab, setResearchLab] = useState(false);
  // the integrated preview hub: every domain with its real status and one real operation
  const [preview, setPreview] = useState(false);
  // the Earth digital twin (standing track, docs/earth-twin.md)
  const [earth, setEarth] = useState(false);
  // the fiction-to-feasibility analyzer (Directive #6 M9)
  const [feasibility, setFeasibility] = useState(false);
  // propulsion and flight (Directive #6 M1)
  const [flight, setFlight] = useState(false);
  // actuators and mechanisms (Directive #6 M3)
  const [actuators, setActuators] = useState(false);
  // robots and assembly cells (Directive #6 M2)
  const [robotics, setRobotics] = useState(false);
  const [sensors, setSensors] = useState(false);
  const [headset, setHeadset] = useState(false);
  const [lighting, setLighting] = useState(false);
  const [protection, setProtection] = useState(false);
  const [machine, setMachine] = useState(false);
  const [electronics, setElectronics] = useState(false);
  const [telemetry, setTelemetry] = useState(false);
  const [projects, setProjects] = useState(false);
  const [testlab, setTestlab] = useState(false);
  const [vlab, setVlab] = useState(false);
  // the engineering studio (Directive #5 item A): closed (null) or open, optionally on a forge job
  const [studio, setStudio] = useState<{ job: string | null; asked?: string; lamp?: Partial<Lamp>; motion?: string; ratio?: number; payload?: number; slower?: number } | null>(null);
  useEffect(() => {
    const onStudio = (e: Event) => {
      const ask = (e as CustomEvent<StudioAsk>).detail ?? {};
      if (ask.job) setDrawer(null); // the conversation would cover the model
      setStudio({ job: typeof ask.job === "string" ? ask.job : null, motion: typeof ask.motion === "string" ? ask.motion : undefined, ratio: ask.ratio && ask.ratio >= 1 && ask.ratio <= 500 ? ask.ratio : undefined });
    };
    window.addEventListener(STUDIO_EVENT, onStudio);
    return () => window.removeEventListener(STUDIO_EVENT, onStudio);
  }, []);
  // a lamp from the light lab, lighting the open or default model
  const showLamp = useCallback((lamp: Partial<Lamp>) => { setLighting(false); setStudio((s) => ({ job: null, ...s, lamp })); }, []);
  // an engine request that built a design: show it in the studio (open or not)
  const engineResult = useSyncExternalStore(chat.subscribe, () => chat.getState().engineResult ?? null);
  useEffect(() => {
    if (!engineResult || !STUDIO_TOOLS.has(engineResult.toolId)) return;
    setDrawer(null); // the conversation would cover the model
    setStudio({ job: engineResult.job, asked: engineResult.asked });
  }, [engineResult]);
  const [missions, setMissions] = useState<{ missionId: string | null; planId?: string | null } | null>(null);
  const cameraView = useSyncExternalStore(camera.subscribe, camera.getSnapshot);
  const [accent, setAccentState] = useState(storedAccent);
  const [coreTier, setCoreTierState] = useState<CoreTierSetting>(storedCoreTier);
  const [command, setCommand] = useState("");
  // what the command bar last did, for screen readers and as a visible note when it could not help
  const [commandNote, setCommandNote] = useState<{ text: string; failed: boolean } | null>(null);
  const commandForm = useRef<HTMLFormElement>(null);
  const rail = useRef<HTMLElement>(null);
  const railGlide = useRef<HTMLSpanElement>(null);
  const dock = useRef<HTMLElement>(null);
  const dockGlide = useRef<HTMLSpanElement>(null);
  const chatState = useSyncExternalStore(chat.subscribe, () => chatCoreState(chat.getState()));
  // a finished request holds the Orb's success / failure / waiting state for a while: re-render when it ends
  const chatRecent = useSyncExternalStore(chat.subscribe, () => chat.getState().recent ?? null);
  const [, setOutcomeTick] = useState(0);
  useEffect(() => {
    const ms = recentExpiry(chatRecent, Date.now());
    if (ms === null) return;
    const id = setTimeout(() => setOutcomeTick((n) => n + 1), ms + 20);
    return () => clearTimeout(id);
  }, [chatRecent]);
  const chatConnection = useSyncExternalStore(chat.subscribe, () => chat.getState().connection);
  // a modelling request answered in the conversation opens its scene
  const chatScene = useSyncExternalStore(chat.subscribe, () => chat.getState().scene ?? null);
  useEffect(() => {
    if (chatScene) setModeling({ sceneId: chatScene.sceneId });
  }, [chatScene]);
  // a mission launched from the conversation opens the missions workspace on it
  const chatMission = useSyncExternalStore(chat.subscribe, () => chat.getState().mission ?? null);
  useEffect(() => {
    if (!chatMission) return;
    setDrawer(null); // the workspace shows the mission; the Core's reply stays in the conversation
    setMissions({ missionId: chatMission.missionId, planId: chatMission.planId ?? null });
  }, [chatMission]);
  // the Core asked to look: open the workspace so the user can answer (it shows the request; no camera starts)
  const perceptionAsk = useSyncExternalStore(chat.subscribe, () => chat.getState().perceptionRequest ?? null);
  // The conversation dialog sits above workspaces: move it aside while the request is shown, and bring it
  // back once the request is answered or declined so the reply is seen.
  const askFromChat = useRef(false);
  useEffect(() => {
    if (!perceptionAsk) return;
    setSpatial(true);
    setDrawer((d) => {
      if (d === "chat") askFromChat.current = true;
      return d === "chat" ? null : d;
    });
  }, [perceptionAsk]);
  const askDone = useCallback(() => {
    if (askFromChat.current) setDrawer("chat");
    askFromChat.current = false;
  }, []);

  // Accent chosen in Settings > Appearance (stored per browser); the default leaves tokens.css alone.
  useEffect(() => applyAccent(accent, false), [accent]);

  const s = status.data;
  const known = s !== null || status.error !== null; // whether the server has answered at all
  // Conversation is offered only when the backend says so (it is off in the preview profile).
  useEffect(() => chat.setEnabled(s?.chat_enabled), [chat, s?.chat_enabled]);
  const chatUsable = s?.chat_enabled === true && chatConnection !== "auth_failed" && chatConnection !== "disabled";
  // Voice: the microphone switches on only from a click on the mic button, and its live state is always shown.
  const voice = useVoice(chat);
  const voiceLive = voice.view.status === "live" || voice.view.status === "starting";
  const voiceUsable = chatUsable && voice.availability?.enabled === true && voice.availability.ready;
  const voiceLabel = voiceLive
    ? `${voice.view.muted ? t("voice.muted") : t("voice.live")} — ${t("voice.stop")}`
    : voiceUsable
      ? t("voice.start")
      : `${t("command.voice")} — ${voice.availability?.enabled === false || !chatUsable ? t("voice.off_profile") : t("voice.not_ready")}`;
  // Browser voice (push-to-talk with the browser's speech APIs) where the server pipeline is not usable.
  const browserVoice = useBrowserVoice(
    chat,
    (text) => runCommand(text, true) ?? null,
    () => t("voice.browser.done"),
  );
  const [voiceConsent, setVoiceConsent] = useState(false);
  const browserMode = chatUsable && !voiceUsable && !voiceLive && browserVoice.supported;
  const browserListening = browserVoice.view.status === "listening";
  const browserSpeaking = browserVoice.view.status === "speaking";
  const browserProblem = browserVoice.view.problem;
  const voiceNote = voice.view.problem
    ? t((`voice.problem.${voice.view.problem.code}` in voiceProblemKeys ? `voice.problem.${voice.view.problem.code}` : "voice.problem.other") as MessageKey)
    : voiceLive
      ? voice.view.heard || t(`voice.stage.${voice.view.stage}` as MessageKey)
      : browserListening
        ? browserVoice.view.heard || t("voice.browser.listening")
        : browserSpeaking
          ? t("voice.browser.speaking")
          : browserProblem && browserMode
            ? t(`voice.browser.problem.${browserProblem}` as MessageKey)
            : "";
  const micLabel = browserMode ? (browserListening ? t("voice.browser.listening") : t("voice.browser.hold")) : voiceLabel;
  const pressMic = () => {
    if (!browserMode) return;
    if (browserSpeaking) browserVoice.speech.cancelSpeech();
    if (!browserVoice.speech.consented) {
      setVoiceConsent(true);
      return;
    }
    browserVoice.speech.start(lang === "ar" ? "ar" : "en");
  };
  // release always ends a press, even if browser mode ended while the button was held
  const releaseMic = () => {
    if (browserVoice.speech.state.status === "listening") browserVoice.speech.stop();
  };
  useEffect(() => {
    if (!browserMode) browserVoice.speech.abort();
  }, [browserMode, browserVoice.speech]);
  // a keyboard hold ends wherever the key comes up
  useEffect(() => {
    const up = (e: KeyboardEvent) => {
      if ((e.key === " " || e.key === "Enter") && browserVoice.speech.state.status === "listening") browserVoice.speech.stop();
    };
    window.addEventListener("keyup", up);
    return () => window.removeEventListener("keyup", up);
  }, [browserVoice.speech]);

  const level = status.error ? "danger" : !s ? "warn" : s.guardian.audit_ok ? "ok" : "danger";
  const label = status.error ? t("status.offline") : s?.guardian.audit_ok === false ? t("status.degraded") : t("status.operational");
  // Guardian approvals waiting on the owner (any source: a plan step, a device command, research)
  const waitingApproval = (approvals.data?.items ?? []).some((a) => a.status === "pending");
  const coreState: CoreState = status.error
    ? "error"
    : s && !s.guardian.audit_ok
      ? "alert"
      : (chatState ??
        (voiceLive || browserListening ? "listening" : browserSpeaking ? "responding" : waitingApproval ? "awaiting_approval" : toCoreState(coreEvent?.payload.state)));
  // the Orb expresses the Core's state through the one motion controller (movement and light only)
  useEffect(() => {
    motion.emit({ type: "activity", state: coreState });
  }, [coreState]);
  const openItems = approvals.data?.items ?? [];
  const pending = openItems.filter((a) => a.status === "pending");
  const canResolve = s?.admin_actions_enabled ?? false;
  const locale = lang === "ar" ? "ar" : "en-US";
  const date = now.toLocaleDateString(locale, { weekday: "short", month: "short", day: "numeric", year: "numeric" }).toUpperCase();
  const time = now.toLocaleTimeString(locale, { hour12: false });
  // Esc returns home only when nothing is open: drawers and screens close themselves on Esc first.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented && browserVoice.speech.state.status !== "off") {
        browserVoice.speech.abort(); // Esc drops a press without sending it and stops a spoken reply
        e.preventDefault();
        return;
      }
      if (e.key === "Escape" && !e.defaultPrevented && voice.client.state.status !== "off") {
        voice.client.stop(); // Esc always switches the microphone off first
        e.preventDefault();
        return;
      }
      if (e.key === "Escape" && !e.defaultPrevented && drawer === null && screenId === null && modeling === null && !spatial && missions === null && !preview && !earth && !feasibility && !flight && !actuators && !robotics && !sensors && !headset && !lighting && !protection && !testlab && !machine && !electronics && !telemetry && !projects && !vlab && studio === null) onHome();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawer, screenId, modeling, spatial, missions, preview, earth, feasibility, flight, actuators, robotics, sensors, headset, lighting, protection, testlab, machine, electronics, telemetry, projects, vlab, studio, onHome, voice.client, browserVoice.speech]);
  const [draft, setDraft] = useState("");
  const close = useCallback(() => {
    setDrawer(null);
    setDraft("");
    chat.dismissAlert(); // the outcome has been seen in the conversation
  }, [chat]);
  const submitCommand = (e: FormEvent) => {
    e.preventDefault();
    if (runCommand(command) !== undefined) setCommand("");
  };
  /**
   * Run typed or spoken words: a navigation command, or a conversation request. Returns the chat request id
   * when a request was sent, null when the words were handled otherwise, undefined when nothing happened.
   */
  function runCommand(command: string, spoken = false): string | null | undefined {
    // navigation commands work in every profile and never reach a model ("Vector, open Research")
    const nav = parseCommand(command);
    if (nav) {
      if (!spoken) setCommand(""); // spoken words never wipe what the owner typed
      setCommandNote(null);
      if (nav.kind === "home") onHome();
      else if (nav.kind === "spatial") {
        setDrawer(null);
        setSpatial(true);
        setCommandNote({ text: `${t("command.opening")} ${t("sp.title")}`, failed: false });
      } else if (nav.kind === "missions") {
        setDrawer(null);
        setMissions((m) => m ?? { missionId: null });
        setCommandNote({ text: `${t("command.opening")} ${t("ms.title")}`, failed: false });
      } else if (nav.kind === "preview") {
        setDrawer(null);
        setPreview(true);
        setCommandNote({ text: `${t("command.opening")} ${t("pv.title")}`, failed: false });
      } else if (nav.kind === "studio") {
        setDrawer(null);
        setStudio({ job: null });
        setCommandNote({ text: `${t("command.opening")} ${t("studio.title")}`, failed: false });
      } else if (nav.kind === "feasibility") {
        setDrawer(null);
        setFeasibility(true);
        setCommandNote({ text: `${t("command.opening")} ${t("fz.title")}`, failed: false });
      } else if (nav.kind === "flight") {
        setDrawer(null);
        setFlight(true);
        setCommandNote({ text: `${t("command.opening")} ${t("fl.title")}`, failed: false });
      } else if (nav.kind === "actuators") {
        setDrawer(null);
        setActuators(true);
        setCommandNote({ text: `${t("command.opening")} ${t("ac.title")}`, failed: false });
      } else if (nav.kind === "robotics") {
        setDrawer(null);
        setRobotics(true);
        setCommandNote({ text: `${t("command.opening")} ${t("rb.title")}`, failed: false });
      } else if (nav.kind === "sensors") {
        setDrawer(null);
        setSensors(true);
        setCommandNote({ text: `${t("command.opening")} ${t("sn.title")}`, failed: false });
      } else if (nav.kind === "headset") {
        setDrawer(null);
        setHeadset(true);
        setCommandNote({ text: `${t("command.opening")} ${t("hs.title")}`, failed: false });
      } else if (nav.kind === "lighting") {
        setDrawer(null);
        setLighting(true);
        setCommandNote({ text: `${t("command.opening")} ${t("li.title")}`, failed: false });
      } else if (nav.kind === "protection") {
        setDrawer(null);
        setProtection(true);
        setCommandNote({ text: `${t("command.opening")} ${t("pr.title")}`, failed: false });
      } else if (nav.kind === "projects") {
        setDrawer(null);
        setProjects(true);
        setCommandNote({ text: `${t("command.opening")} ${t("pj.title")}`, failed: false });
      } else if (nav.kind === "telemetry") {
        setDrawer(null);
        setTelemetry(true);
        setCommandNote({ text: `${t("command.opening")} ${t("tm.title")}`, failed: false });
      } else if (nav.kind === "electronics") {
        setDrawer(null);
        setElectronics(true);
        setCommandNote({ text: `${t("command.opening")} ${t("ec.title")}`, failed: false });
      } else if (nav.kind === "machine") {
        setDrawer(null);
        setMachine(true);
        setCommandNote({ text: `${t("command.opening")} ${t("mc.title")}`, failed: false });
      } else if (nav.kind === "testlab") {
        setDrawer(null);
        setTestlab(true);
        setCommandNote({ text: `${t("command.opening")} ${t("tl.title")}`, failed: false });
      } else if (nav.kind === "vlab") {
        setDrawer(null);
        setVlab(true);
        setCommandNote({ text: `${t("command.opening")} ${t("vl.title")}`, failed: false });
      } else if (nav.kind === "earth") {
        setDrawer(null);
        setEarth(true);
        setCommandNote({ text: `${t("command.opening")} ${t("earth.title")}`, failed: false });
      } else if (nav.kind === "researchLab") {
        setDrawer(null);
        setResearchLab(true);
        setCommandNote({ text: `${t("command.opening")} ${t("rs.title")}`, failed: false });
      } else if (nav.kind === "modeling") {
        setDrawer(null);
        setModeling((m) => m ?? { sceneId: null });
        setCommandNote({ text: `${t("command.opening")} ${t("model.title")}`, failed: false });
      } else if (nav.kind === "dashboard" || nav.kind === "close") {
        setDrawer(null);
        setScreenId(null);
      } else {
        setDrawer(null);
        setScreenId(nav.screen);
        setCommandNote({ text: `${t("command.opening")} ${t(nav.label)}`, failed: false });
      }
      return null;
    }
    if (!spoken && command.trim() && !known) {
      // the page has just opened and the server has not said yet whether it converses: keep the words
      setHeld(command);
      setCommandNote({ text: t("command.wait"), failed: false });
      return null;
    }
    if (!chatUsable) {
      if (command.trim()) {
        setCommandNote({ text: t("command.unknown"), failed: true });
        // the bar says no without colour of its own: a short shake, as every refused input
        commandForm.current?.setAttribute("data-feedback", "error");
      }
      return undefined;
    }
    const sent = command.trim() ? chat.send(command) : null;
    if (!studio) setDrawer("chat"); // in the studio the answer is the model itself, and its note
    return sent?.ok ? sent.requestId : undefined;
  }
  // after ``chat.setEnabled`` above, so that the conversation is already opening
  useEffect(() => {
    if (held === null || !known) return;
    setHeld(null);
    setCommandNote(null);
    if (runCommand(held) === undefined) setCommand((now) => now || held); // refused: the words come back
  }, [held, known]);
  const screenActions: ScreenActions = {
    open: setScreenId,
    close: () => setScreenId(null),
    openGuardian: () => {
      setScreenId(null);
      setDrawer("guardian");
    },
    accent,
    setAccent: (hex) => {
      if (!isOfferedAccent(hex)) return; // only the warm accents of the design system
      applyAccent(hex);
      setAccentState(hex.toLowerCase());
    },
    coreTier,
    setCoreTier: (v) => {
      saveCoreTier(v);
      setCoreTierState(v);
      motion.setTierSetting(v);
    },
  };
  const screenData: ScreenData = { status: s, caps: caps.data, approvals: openItems, coreState, canResolve, level };
  const go = (to: ScreenId | null) => setScreenId(to);
  const railKey = (RAIL.find((r) => r.to === screenId) ?? RAIL[0]!).key;
  const dockKey = (DOCK.find((d) => d.to === screenId) ?? DOCK[0]!).key;
  useGlide(rail, railGlide, railKey, "y");
  useGlide(dock, dockGlide, dockKey, "x");
  const bigGraph = useMemo(() => (drawer === "graph" && caps.data ? layoutCapabilityGraph(caps.data.items, 320, 1.8) : null), [drawer, caps.data]);

  return (
    <ChatContext.Provider value={chat}>
      <div className="vx-stage vx-workspaces" style={stageStyle(fit)} data-view="workspaces">
        <Backdrop />

        <header className="vx-top" data-motion="panel" data-motion-from="top" data-motion-order="0">
          <div className="vx-logo-box"><span className="vx-logo"><Wordmark /></span></div>
          <span className="vx-top-sep" />
          <div className="vx-top-meta">
          <span className="vx-profile" title={t("top.profile")}>{(s?.profile ?? "—").toUpperCase()}</span>
          <span className="vx-slash">/</span>
          <span className="vx-status" data-testid="status" title={s ? `${t("guardian.audit")}: ${s.guardian.audit_ok ? t("guardian.intact") : t("guardian.broken")}` : undefined}>
            <span className="vx-dot" data-level={level} />
            {/* a new status cross-fades in instead of switching in one frame */}
            <span key={label} className="vx-text-in">{label}</span>
          </span>
          </div>
          <div className="vx-top-icons">
            <button className="vx-icon-btn" data-motion="icon" onClick={() => go("agents")} title={t("scr.agents.title")} aria-label={t("scr.agents.title")}><IconHierarchy size={ICON.top.size} strokeWidth={ICON.top.stroke} /></button>
            <button className="vx-icon-btn" data-motion="icon" onClick={() => go("explain3d")} title={t("top.explain3d")} aria-label={t("top.explain3d")}><IconCube size={ICON.top.size} strokeWidth={ICON.top.stroke} /></button>
            {/* The reference bell carries no badge: the pending count is in the label, Proactive, Tasks and the Guardian drawer. */}
            <button className="vx-icon-btn" data-motion="icon" onClick={() => go("proactive")} title={`${t("scr.proactive.title")}: ${pending.length} ${t("guardian.pending").toLowerCase()}`} aria-label={`${t("top.notifications")} (${pending.length})`} data-pending={pending.length}>
              <IconBell size={ICON.top.size} strokeWidth={ICON.top.stroke} />
            </button>
            <button className="vx-icon-btn" data-motion="icon" data-icon="gear" onClick={() => go("settings")} aria-label={t("top.settings")} title={t("top.settings")}>
              <IconGear size={ICON.top.size} strokeWidth={ICON.top.stroke} />
            </button>
          </div>
          <span className="vx-top-sep r" />
          <span className="vx-date" data-motion="text" data-motion-from="top">{date}</span>
          <span className="vx-clock" data-motion="text" data-motion-from="top">{time}</span>
        </header>

        <nav className="vx-rail" aria-label="primary" ref={rail} data-motion="panel" data-motion-from="start" data-motion-order="1">
          {RAIL.map(({ key, Icon, x, y, to }) => (
            <button
              key={key}
              className="vx-rail-item"
              data-motion="item"
              data-motion-from="start"
              data-glide-key={key}
              style={{ insetInlineStart: x - 26, top: y - 26 }}
              aria-current={screenId === to ? "page" : undefined}
              aria-label={t(key)}
              title={t(key)}
              onClick={() => go(to)}
            >
              <Icon size={ICON.rail.size} strokeWidth={ICON.rail.stroke} />
            </button>
          ))}
          {/* after the items, so their :nth-child positions stay those of the items */}
          <span className="vx-glide" data-axis="y" ref={railGlide} aria-hidden />
        </nav>

        <SystemPanel status={s} onMore={() => setDrawer("system")} />
        <ActivityPanel samples={s?.cpu_history ?? []} onMore={() => go("performance")} />
        <ModulesPanel data={caps.data} onMore={() => setDrawer("modules")} />

        <CoreSlot state={coreState} onOpen={() => go("core")} />
        <MissionTheater chat={chat} onOpen={() => setDrawer("chat")} />

        <IntelligencePanel state={coreState} accent={accent} onMore={() => go("models")} />
        <TasksPanel
          approvals={openItems}
          canResolve={canResolve}
          audit={s ? { ok: s.guardian.audit_ok, records: s.guardian.audit_records } : undefined}
          onMore={() => setDrawer("guardian")}
        />
        <KnowledgeGraphPanel data={caps.data} onExpand={() => setDrawer("graph")} />

        <form
          className="vx-command vx-framed"
          data-shape="hex"
          data-motion="panel"
          data-motion-from="bottom"
          data-motion-order="5"
          ref={commandForm}
          onSubmit={submitCommand}
          onAnimationEnd={(e) => e.currentTarget.removeAttribute("data-feedback")}
          title={chatUsable ? t("command.hint") : t("command.hint_off")}
        >
          <Frame w={877} h={74} shape="hex" cut={22} accent={440} tone="command" />
          <button
            type="button"
            className="vx-mic"
            disabled={!voiceUsable && !voiceLive && !browserMode}
            aria-pressed={voiceLive || browserListening}
            aria-label={micLabel}
            title={micLabel}
            data-live={voiceLive ? (voice.view.muted ? "muted" : "listening") : browserListening ? "listening" : undefined}
            data-voice={browserMode ? "browser" : undefined}
            data-testid="mic"
            onClick={() => {
              if (browserMode) return; // browser voice is push-to-talk: press and hold
              if (voiceLive) voice.client.stop();
              else void voice.client.start();
            }}
            onPointerDown={(e) => {
              if (!browserMode || e.button !== 0) return;
              e.currentTarget.setPointerCapture?.(e.pointerId);
              pressMic();
            }}
            onPointerUp={releaseMic}
            onPointerCancel={releaseMic}
            onKeyDown={(e) => {
              if (!browserMode || e.repeat || (e.key !== " " && e.key !== "Enter")) return;
              e.preventDefault();
              pressMic();
            }}
            onKeyUp={(e) => {
              if (e.key === " " || e.key === "Enter") releaseMic();
            }}
            onBlur={() => {
              // focus left the mic during a press: drop it without sending anything
              if (browserVoice.speech.state.status === "listening") browserVoice.speech.abort();
            }}
            onContextMenu={(e) => {
              if (!browserMode) return;
              e.preventDefault(); // the notice again, to withdraw or give consent
              setVoiceConsent(true);
            }}
          >
            <IconMic size={ICON.mic.size} strokeWidth={ICON.mic.stroke} />
          </button>
          {browserMode && (browserListening || browserSpeaking) && (
            <span className="vx-voice-chip" data-testid="browser-voice-chip" data-state={browserVoice.view.status}>
              {browserListening ? t("voice.browser.chip_listening") : t("voice.browser.chip_speaking")}
            </span>
          )}
          {voiceConsent && (
            <div className="vx-voice-consent" role="dialog" aria-modal="false" aria-labelledby="vx-voice-consent-title" data-testid="browser-voice-consent">
              <p id="vx-voice-consent-title"><strong>{t("voice.browser.consent_title")}</strong></p>
              <p>{t("voice.browser.consent_body")}</p>
              <div className="vx-voice-consent-actions">
                <button
                  type="button"
                  data-testid="browser-voice-allow"
                  onClick={() => {
                    browserVoice.speech.setConsent(true);
                    setVoiceConsent(false);
                  }}
                >
                  {t("voice.browser.allow")}
                </button>
                {browserVoice.speech.consented ? (
                  <button
                    type="button"
                    onClick={() => {
                      browserVoice.speech.abort();
                      browserVoice.speech.setConsent(false);
                      setVoiceConsent(false);
                    }}
                  >
                    {t("voice.browser.revoke")}
                  </button>
                ) : (
                  <button type="button" onClick={() => setVoiceConsent(false)}>{t("voice.browser.deny")}</button>
                )}
              </div>
            </div>
          )}
          {voiceLive && (
            <button
              type="button"
              className="vx-mic-mute"
              aria-pressed={voice.view.muted}
              aria-label={voice.view.muted ? t("voice.unmute") : t("voice.mute")}
              title={voice.view.muted ? t("voice.unmute") : t("voice.mute")}
              onClick={() => voice.client.setMuted(!voice.view.muted)}
            >
              <IconMicOff size={14} strokeWidth={1.6} />
            </button>
          )}
          <input
            // typed text follows its own script; the empty bar keeps the page direction (frozen design)
            dir={command ? "auto" : undefined}
            value={command}
            onChange={(e) => {
              setCommand(e.target.value);
              if (commandNote?.failed) setCommandNote(null);
            }}
            onPaste={(e) => {
              // one line cannot hold a table: several lines go to the chat's text field, unsent
              const lines = e.clipboardData.getData("text/plain");
              if (!chatUsable || !/\S\r?\n\s*\S/.test(lines)) return;
              e.preventDefault();
              setDraft(command.trim() ? `${command.trim()}\n${lines}` : lines);
              setCommand("");
              setDrawer("chat");
            }}
            placeholder={voiceNote || t("command.placeholder")}
            aria-label={t("command.placeholder")}
            aria-describedby="vx-cmd-note"
            // navigation commands work in every profile; conversation only where the profile offers it
          />
          <span id="vx-cmd-note" className="vx-sr">{chatUsable || !known ? t("command.hint") : t("command.hint_off")}</span>
          <span className="vx-sr" role="status" aria-live="polite">{commandNote?.text ?? ""}</span>
          {voiceNote && <span className="vx-sr" role="status" aria-live="polite" data-testid="voice-status">{voiceNote}</span>}
          {/* the same words, shown in place; the status above is what screen readers hear */}
          {commandNote?.failed && <p className="vx-command-note" key={commandNote.text} aria-hidden>{commandNote.text}</p>}
          <button type="submit" className="vx-send" aria-label={chatUsable || !known ? t("command.send") : `${t("command.send")} — ${t("command.hint_off")}`}><IconSend size={ICON.send.size} strokeWidth={ICON.send.stroke} /></button>
        </form>

        <nav className="vx-dock" aria-label="sections" ref={dock} data-motion="panel" data-motion-from="bottom" data-motion-order="6">
          {DOCK.map(({ key, Icon, x, to }) => (
            <button
              key={key}
              data-motion="item"
              data-motion-from="bottom"
              data-glide-key={key}
              style={{ insetInlineStart: x - ICON.dock.size / 2 }}
              aria-current={screenId === to ? "page" : undefined}
              onClick={() => go(to)}
            >
              <Icon size={ICON.dock.size} strokeWidth={ICON.dock.stroke} />
              <span>{t(key)}</span>
            </button>
          ))}
          {/* after the buttons, so their :nth-child positions stay those of the buttons */}
          <span className="vx-glide" data-axis="x" ref={dockGlide} aria-hidden />
          {DOCK_DIVIDERS.map((x) => <span key={x} className="vx-dock-sep" style={{ insetInlineStart: x }} />)}
          <span className="vx-link-dot" data-level={status.error ? "danger" : "ok"} title={status.error ? t("status.offline") : t("link.live")} />
        </nav>

        <ScreenHost id={screenId} data={screenData} actions={screenActions} />
        {modeling && (
          <Suspense fallback={<p className="vx-sr" role="status">{t("model.loading")}</p>}>
            <ModelingWorkspace sceneId={modeling.sceneId} onClose={() => setModeling(null)} />
          </Suspense>
        )}
        {missions && (
          <Suspense fallback={<p className="vx-sr" role="status">{t("ms.loading")}</p>}>
            <MissionWorkspace
              missionId={missions.missionId}
              planId={missions.planId ?? null}
              onClose={() => setMissions(null)}
              onOpenModeling={(sceneId) => {
                setMissions(null);
                setModeling({ sceneId });
              }}
            />
          </Suspense>
        )}
        {studio && (
          <Suspense fallback={<p className="vx-sr" role="status">{t("studio.loading")}</p>}>
            <StudioWorkspace job={studio.job} asked={studio.asked} lamp={studio.lamp} motion={studio.motion} ratio={studio.ratio} payload={studio.payload} slower={studio.slower} chat={chat} onClose={() => setStudio(null)} />
          </Suspense>
        )}
        {feasibility && (
          <Suspense fallback={<p className="vx-sr" role="status">{t("fz.loading")}</p>}>
            <FeasibilityWorkspace onClose={() => setFeasibility(false)} />
          </Suspense>
        )}
        {flight && (
          <Suspense fallback={<p className="vx-sr" role="status">{t("fl.loading")}</p>}>
            <FlightWorkspace onClose={() => setFlight(false)} />
          </Suspense>
        )}
        {actuators && (
          <Suspense fallback={<p className="vx-sr" role="status">{t("ac.loading")}</p>}>
            <ActuatorWorkspace onClose={() => setActuators(false)} />
          </Suspense>
        )}
        {robotics && (
          <Suspense fallback={<p className="vx-sr" role="status">{t("rb.loading")}</p>}>
            <RoboticsWorkspace onClose={() => setRobotics(false)} />
          </Suspense>
        )}
        {sensors && (
          <Suspense fallback={<p className="vx-sr" role="status">{t("sn.loading")}</p>}>
            <SensorWorkspace onClose={() => setSensors(false)} />
          </Suspense>
        )}
        {headset && (
          <Suspense fallback={<p className="vx-sr" role="status">{t("hs.loading")}</p>}>
            <HeadsetWorkspace onClose={() => setHeadset(false)} />
          </Suspense>
        )}
        {lighting && (
          <Suspense fallback={<p className="vx-sr" role="status">{t("li.loading")}</p>}>
            <LightWorkspace onClose={() => setLighting(false)} onStudio={showLamp} />
          </Suspense>
        )}
        {protection && (
          <Suspense fallback={<p className="vx-sr" role="status">{t("pr.loading")}</p>}>
            <ProtectWorkspace onClose={() => setProtection(false)} />
          </Suspense>
        )}
        {projects && (
          <Suspense fallback={<p className="vx-sr" role="status">{t("pj.loading")}</p>}>
            <ProjectsWorkspace onClose={() => setProjects(false)} />
          </Suspense>
        )}
        {telemetry && (
          <Suspense fallback={<p className="vx-sr" role="status">{t("tm.loading")}</p>}>
            <TelemetryWorkspace onClose={() => setTelemetry(false)} />
          </Suspense>
        )}
        {electronics && (
          <Suspense fallback={<p className="vx-sr" role="status">{t("ec.loading")}</p>}>
            <ElectronicsWorkspace onClose={() => setElectronics(false)} />
          </Suspense>
        )}
        {machine && (
          <Suspense fallback={<p className="vx-sr" role="status">{t("mc.loading")}</p>}>
            <MachineWorkspace onClose={() => setMachine(false)} />
          </Suspense>
        )}
        {testlab && (
          <Suspense fallback={<p className="vx-sr" role="status">{t("tl.loading")}</p>}>
            <TestlabWorkspace onClose={() => setTestlab(false)} />
          </Suspense>
        )}
        {vlab && (
          <Suspense fallback={<p className="vx-sr" role="status">{t("vl.loading")}</p>}>
            <VlabWorkspace onClose={() => setVlab(false)} />
          </Suspense>
        )}
        {earth && (
          <Suspense fallback={<p className="vx-sr" role="status">{t("earth.loading")}</p>}>
            <EarthWorkspace onClose={() => setEarth(false)} />
          </Suspense>
        )}
        {researchLab && (
          <Suspense fallback={<p className="vx-sr" role="status">{t("rs.loading")}</p>}>
            <ResearchWorkspace onClose={() => setResearchLab(false)} />
          </Suspense>
        )}
        {preview && (
          <Suspense fallback={<p className="vx-sr" role="status">{t("pv.loading")}</p>}>
            <PreviewWorkspace
              onClose={() => setPreview(false)}
              onOpen={(to, arg) => {
                setPreview(false);
                if (to === "missions") setMissions({ missionId: null });
                else if (to === "research") setResearchLab(true);
                else if (to === "modeling") setModeling({ sceneId: arg ?? null });
                else if (to === "spatial") setSpatial(true);
                else if (to === "chat") setDrawer("chat");
                else if (to === "approvals") setDrawer("guardian");
              }}
            />
          </Suspense>
        )}
        {spatial && (
          <Suspense fallback={<p className="vx-sr" role="status">{t("sp.loading")}</p>}>
            <PerceptionWorkspace
              ask={perceptionAsk}
              onAnswered={(id) => {
                chat.clearPerceptionRequest(id);
                askDone();
              }}
              onClose={() => {
                if (perceptionAsk) void perceptionApi.decline(perceptionAsk.id, "closed").catch(() => undefined);
                if (perceptionAsk) chat.clearPerceptionRequest(perceptionAsk.id);
                setSpatial(false);
                askDone();
              }}
              onOpenModeling={(sceneId) => {
                setSpatial(false);
                setModeling({ sceneId });
              }}
            />
          </Suspense>
        )}
        {/* the camera indicator over every view: shown exactly while a capture track is live */}
        {cameraView.capturing && (
          <div className="vx-sp-pill" role="status" data-testid="camera-pill">
            <span className="vx-sp-dot" aria-hidden />
            {cameraView.paused ? t("sp.cam.paused") : t("sp.cam.on")}
            <button type="button" onClick={() => camera.stop("user")}>{t("sp.cam.stop")}</button>
          </div>
        )}
      </div>

      <Presence show={drawer === "system" && !!s}>
        {s && (
        <Drawer title={t("system.details")} onClose={close}>
          <KV label={t("system.profile")} value={`${s.profile} · v${s.version}`} />
          <KV label={t("system.environment")} value={s.environment} />
          <KV label={t("system.cpu_model")} value={`${s.hardware.cpu_count}× ${s.hardware.cpu_model ?? s.hardware.arch}`} />
          <KV label={t("system.memory")} value={`${fmtMb(s.hardware.mem_available_mb)} / ${fmtMb(s.hardware.mem_total_mb)}`} />
          <KV label={t("system.disk")} value={fmtMb(s.hardware.disk_free_mb)} />
          <KV label={t("system.process")} value={s.hardware.process_rss_mb === null ? "—" : `${s.hardware.process_rss_mb} MB`} />
          <KV label={t("system.tier")} value={s.hardware.recommended_hud_tier} />
          <KV label={t("system.uptime")} value={`${Math.round(s.uptime_s)} s`} />
        </Drawer>
        )}
      </Presence>
      <Presence show={drawer === "modules" && !!caps.data}>
        {caps.data && (
        <Drawer title={t("modules.all")} onClose={close} wide>
          <ul className="vx-cap-list">
            {caps.data.items.map((c) => (
              <li key={c.id} title={[`${t("phase")} ${c.phase}`, c.priority, caps.data?.labels[c.maturity], c.notes].filter(Boolean).join(" · ")}>
                <span>{c.name}</span>
                <span className="vx-tag" data-built={maturityKey(c.maturity) === "modules.built"}>
                  {c.maturity} · {t(maturityKey(c.maturity))}
                </span>
              </li>
            ))}
          </ul>
        </Drawer>
        )}
      </Presence>
      <Presence show={drawer === "guardian"}>
        <Drawer title={t("panel.guardian")} onClose={close}>
          {s && (
            <KV
              label={t("guardian.audit")}
              value={
                <span data-ok={s.guardian.audit_ok} className="vx-audit">
                  {s.guardian.audit_ok ? t("guardian.intact") : t("guardian.broken")} · {s.guardian.audit_records} {t("guardian.records")}
                </span>
              }
            />
          )}
          <KV label={t("guardian.pending")} value={pending.length} />
          {pending.map((a) => (
            <KV key={a.id} label={`${a.tool} (${a.risk})`} value={`${a.actor} — ${a.summary || a.reason}`} />
          ))}
          {s && !canResolve && <p className="vx-note">{t("guardian.readonly")}</p>}
        </Drawer>
      </Presence>
      <Presence show={drawer === "chat"}>
        <ConversationDrawer onClose={close} draft={draft} />
      </Presence>
      <Presence show={drawer === "graph" && !!bigGraph}>
        {bigGraph && (
        <Drawer title={t("graph.title")} onClose={close} wide>
          <p className="vx-note">{t("graph.hint")}</p>
          <GraphSvg nodes={bigGraph.nodes} edges={bigGraph.edges} width={1000} height={560} pad={30} labels />
        </Drawer>
        )}
      </Presence>
    </ChatContext.Provider>
  );
}
