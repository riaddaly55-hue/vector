/** Headset workspace (Directive #6 M6): display optics, displays, overlay registration, head
 * tracking, microphones, loudspeaker, radio links, fit and surroundings. Every run goes through
 * Guardian (``headset.*``); no device is connected. */
import { LabWorkspace, type Lab } from "../lab/LabWorkspace";
import { useI18n } from "../i18n/I18n";
import { OpticsStage } from "./OpticsStage";
import { OverlayStage } from "./OverlayStage";
import { DisplayList, FitStage, RadioStage, Surroundings } from "./panels";
import { SoundStage } from "./SoundStage";
import { bodyOf, HEADS, MODES, plain, plots, SPEC, type Mode } from "./spec";

/** Sizes that work for each kind of optics. */
const START: Record<string, Record<string, string>> = {
  singlet: { focal_mm: "50", lens_mm: "45", eye_relief_mm: "15", display_w_mm: "45", display_h_mm: "45", pixels_w: "1440", pixels_h: "1440" },
  aspheric: { focal_mm: "50", lens_mm: "45", eye_relief_mm: "15", display_w_mm: "45", display_h_mm: "45", pixels_w: "1440", pixels_h: "1440" },
  eyepiece: { focal_mm: "30", lens_mm: "24", eye_relief_mm: "8", display_w_mm: "15.6", display_h_mm: "8.7", pixels_w: "1920", pixels_h: "1080" },
  birdbath: { focal_mm: "40", lens_mm: "36", eye_relief_mm: "16", display_w_mm: "15.6", display_h_mm: "8.7", pixels_w: "1920", pixels_h: "1080", display_nits: "1800" },
  combiner: { focal_mm: "100", lens_mm: "90", eye_relief_mm: "85", display_w_mm: "40", display_h_mm: "20", pixels_w: "1280", pixels_h: "640", display_nits: "1000" },
};

function Simulated() { const { t } = useI18n(); return <p role="note">{t("hs.simulated")}</p>; }

const LAB: Lab<Mode> = {
  id: "hs", route: "headset", name: "headset", modes: MODES, spec: SPEC, heads: HEADS, fill: bodyOf, plain, share: /^(people|reliable)/, start: { optics: START }, plots,
  big: (m) => (m === "track" || m === "speaker" ? 2 : 0),
  stage: (m, { data: d, body }) => m === "optics" ? <OpticsStage d={d} body={body} />
    : m === "overlay" ? <OverlayStage d={d} />
      : m === "microphones" ? <SoundStage d={d} body={body} />
        : m === "radio" ? <RadioStage d={d} />
          : m === "fit" ? <FitStage d={d} body={body} />
            : m === "display" ? <DisplayList d={d} />
              : m === "surroundings" ? <Surroundings d={d} /> : null,
  more: (m) => (m === "track" || m === "microphones" || m === "overlay" ? <Simulated /> : null),
};

export default function HeadsetWorkspace({ onClose }: { onClose: () => void }) { return <LabWorkspace lab={LAB} onClose={onClose} />; }
