/** The studio's six-axis arm taken through the whole chain by one request (tool ``machine.studio``):
 * its picture, strength, physics, steps, parts and checks, and the way into the studio itself. */
import { lazy, Suspense, useEffect, useState } from "react";
import { STUDIO_EVENT } from "../components/chat/studioEvent";
import { download, load } from "../forge/AssemblyView";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { Checks, jobOf, Parts, Steps, type Arm } from "./ArmView";

const FeaView = lazy(() => import("../forge/FeaView"));
const MultibodyView = lazy(() => import("../forge/MultibodyView"));

export interface Run extends Arm { kind: "studio"; seconds: number; need: { payload_kg: number }; added: string[]; drive: { ratio: number; slower: number; seconds: number } }
export const RUN_TABS = ["picture", "strength", "physics", "steps", "parts"] as const;

function Picture({ job, name }: { job: string; name: string }) {
  const { t } = useI18n();
  const [url, setUrl] = useState<string | null>(null), [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let live = true, made = "";
    load(job, name).then((b) => { if (live) setUrl(made = URL.createObjectURL(b)); }).catch((e: Error) => live && setProblem(e.message));
    return () => { live = false; if (made) URL.revokeObjectURL(made); };
  }, [job, name]);
  if (problem) return <p role="alert">{problem}</p>;
  return url ? <img className="vx-mc-picture" data-testid="mc-picture" src={url} alt={t("mc.picture")} /> : <p className="vx-chat-meta">{t("mc.loading")}</p>;
}

export function StudioRun({ run, checks }: { run: Run; checks: boolean }) {
  const { t } = useI18n();
  const shot = run.stages.find((s) => s.key === "picture")?.file, picture = shot ? jobOf(run, "picture", "forge.render") : undefined, fea = jobOf(run, "strength", "forge.fea"), physics = jobOf(run, "physics", "forge.multibody");
  const [tab, setTab] = useState<(typeof RUN_TABS)[number]>(picture ? "picture" : "strength"), [problem, setProblem] = useState<string | null>(null);
  const save = (name: string) => void download(run.job, name).catch((e: Error) => setProblem(e.message));
  const open = (twin: boolean) => window.dispatchEvent(new CustomEvent(STUDIO_EVENT, { detail: { job: run.job, motion: "pick_and_place", slower: run.drive.slower, ...(twin ? { ratio: run.drive.ratio, payload: run.need.payload_kg } : {}) } }));
  return (
    <div className="vx-mcv" data-testid="mc-studio">
      <div className="vx-mc-tabs" role="tablist">
        {RUN_TABS.map((k) => <button key={k} type="button" role="tab" className="vx-btn" aria-selected={tab === k} data-testid={`mc-tab-${k}`} onClick={() => setTab(k)}>{t(`mc.tab.${k}` as MessageKey)}</button>)}
        <span />
        <button type="button" className="vx-btn" data-testid="mc-open-studio" onClick={() => open(false)}>{t("mc.open_studio")} ↗</button>
        <button type="button" className="vx-btn" data-testid="mc-open-twin" onClick={() => open(true)}>{t("mc.open_twin")} ↗</button>
        <button type="button" className="vx-btn" data-testid="mc-report" onClick={() => save("report.md")}>{t("mc.report")}</button>
        <button type="button" className="vx-btn" onClick={() => save("parts.csv")}>{t("mc.csv")}</button>
      </div>
      <div className="vx-mc-view" role="tabpanel">
        {problem && <p role="alert">{problem}</p>}
        <Suspense fallback={<p className="vx-chat-meta">{t("mc.loading")}</p>}>
          {tab === "picture" && (picture ? <Picture job={picture} name={shot!} /> : <p>{t("mc.none")}</p>)}
          {tab === "strength" && (fea ? <FeaView job={fea} lying /> : <p>{t("mc.none")}</p>)}
          {tab === "physics" && (physics ? <MultibodyView job={physics} start="xz" /> : <p>{t("mc.none")}</p>)}
        </Suspense>
        {tab === "steps" && <Steps arm={run} />}
        {tab === "parts" && <Parts arm={run} />}
      </div>
      {checks && <Checks arm={run} />}
    </div>
  );
}

export default StudioRun;
