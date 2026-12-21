import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { useI18n } from "../i18n/I18n";
import type { PartBuffers } from "./partViewer";

/** What the 3D view shows of one CAD execution, all from the engine's own output. */
export interface PartData {
  executionId: string;
  buffers: PartBuffers;
  triangles: number | null;
  size: number[] | null;
  unit: string;
  volume: number | null;
  verdict: string | null;
  /** true when the shown solid was rebuilt by the engine for the view (the first run kept no buffers) */
  rebuilt: boolean;
}

type Raw = Record<string, unknown>;
const obj = (v: unknown): Raw => (v && typeof v === "object" ? (v as Raw) : {});

/** The part in a tool execution view (GET /tools/executions/{id}), or null when it carries no buffers. */
export function partFromExecution(view: Raw, rebuilt = false): PartData | null {
  const out = obj(obj(view.result).output);
  const data = obj(out.data);
  const b = obj(data.buffers);
  if (b.encoding !== "base64-le" || typeof b.positions !== "string" || typeof b.normals !== "string" || typeof b.indices !== "string") {
    return null;
  }
  const props = obj(obj(data.report).properties ?? data.properties);
  const display = obj(props.display);
  const validation = obj(props.validation);
  return {
    executionId: String(view.id ?? ""),
    buffers: b as unknown as PartBuffers,
    triangles: typeof validation.triangles === "number" ? validation.triangles : null,
    size: Array.isArray(display.size) ? (display.size as number[]) : null,
    unit: typeof display.unit === "string" ? display.unit : "",
    volume: typeof display.volume === "number" ? display.volume : null,
    verdict: typeof out.verdict === "string" ? out.verdict : null,
    rebuilt,
  };
}

/**
 * The arguments that rebuild a plate for the view: the same requirements, buffers on, no export (so the
 * re-run writes nothing). Null for any other tool or a run without requirements.
 */
export function rebuildArguments(view: Raw): Raw | null {
  if (view.tool_id !== "geometry.cad_plate") return null;
  const req = obj(view.arguments).requirements;
  return req && typeof req === "object" ? { requirements: req, include_buffers: true } : null;
}

async function loadPart(executionId: string): Promise<PartData> {
  const view = await api.get<Raw>(`/tools/executions/${encodeURIComponent(executionId)}`);
  const part = partFromExecution(view);
  if (part) return part;
  const args = rebuildArguments(view);
  if (!args) throw new Error("no_buffers");
  // the run kept no triangles (a planned step): run the same engine again, through Guardian, for the view
  const again = await api.post<Raw>("/tools/proposals", { tool_id: "geometry.cad_plate", arguments: args, derived_from: [executionId] });
  const rebuilt = partFromExecution(again, true);
  if (!rebuilt) throw new Error(String(again.status ?? "no_buffers"));
  return rebuilt;
}

const fmt = (n: number) => String(Number(n.toPrecision(5)));

/** An inline WebGL view of a CAD part from a chat result: rotate with drag, zoom with the wheel. */
export function PartView({ executionId }: { executionId: string }) {
  const { t } = useI18n();
  const host = useRef<HTMLDivElement>(null);
  const [part, setPart] = useState<PartData | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    loadPart(executionId).then(
      (p) => live && setPart(p),
      (e: Error) => live && setProblem(e.message),
    );
    return () => {
      live = false;
    };
  }, [executionId]);
  useEffect(() => {
    if (!part || !host.current) return;
    let viewer: { dispose(): void } | null = null;
    let live = true;
    import("./partViewer")
      .then(({ PartViewer }) => {
        if (live && host.current) viewer = new PartViewer(host.current, part.buffers);
      })
      .catch(() => live && setProblem("webgl"));
    return () => {
      live = false;
      viewer?.dispose();
    };
  }, [part]);
  if (problem) {
    return <p className="vx-chat-meta" data-testid="part-view-problem">{t("part.unavailable")} ({problem})</p>;
  }
  return (
    <figure className="vx-part" data-testid="part-view" data-execution={executionId} data-ready={part ? "true" : undefined}>
      <div className="vx-part-canvas" ref={host} aria-label={t("part.canvas")} role="img" />
      <figcaption className="vx-chat-meta">
        {part ? (
          <>
            {part.size && `${part.size.map(fmt).join(" × ")} ${part.unit}`}
            {part.volume !== null && ` · ${t("part.volume")} ${fmt(part.volume)} ${part.unit}³`}
            {part.triangles !== null && ` · ${part.triangles} ${t("part.triangles")}`}
            {part.verdict && ` · ${part.verdict}`}
            {part.rebuilt && ` · ${t("part.rebuilt")}`}
            {" · "}
            {t("part.note")}
          </>
        ) : (
          t("part.loading")
        )}
      </figcaption>
    </figure>
  );
}

export default PartView;
