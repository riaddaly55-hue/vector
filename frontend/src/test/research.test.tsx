/**
 * Research workspace: starts runs in the background, shows each pending network action (tool and
 * arguments) before the owner decides, polls a running run, and never runs a tool itself. API mocked.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import { parseCommand } from "../components/shell/command";
import { I18nProvider } from "../i18n/I18n";
import { researchAr, researchEn } from "../i18n/researchMessages";
import type { EvidenceRow, ResearchGraphView, ResearchView, RunView, SourceRow } from "../research/api";

const api = vi.hoisted(() => ({
  list: vi.fn(),
  get: vi.fn(),
  run: vi.fn(),
  create: vi.fn(),
  cont: vi.fn(),
  decide: vi.fn(),
  execution: vi.fn(),
  approvals: vi.fn(),
  source: vi.fn(),
  setEvidence: vi.fn(),
  upload: vi.fn(),
  graph: vi.fn(),
}));
vi.mock("../research/api", async (orig) => ({ ...(await orig<typeof import("../research/api")>()), researchApi: api }));

import { scale } from "../research/Answer";
import ResearchWorkspace from "../research/ResearchWorkspace";

const runRow = (status: string, seq = 1) => ({
  id: `run_${seq}`, research_id: "res_1", seq, status, mode: "rules", summary: { job_id: "job_1" },
  error: null, created_at: "", finished_at: null,
});
const runView = (status: string, markdown = ""): RunView => ({
  run: runRow(status), stages: [{ stage: "understand", status: "completed" }], evidence: [], claims: [],
  contradictions: [], hypotheses: [], report: markdown ? { markdown } : null,
});
const view = (status: string, pending: string[] = []): ResearchView => ({
  research: { id: "res_1", question: "Graphene anodes?", status: "active", privacy: "personal", updated_at: "" },
  runs: [runRow(status)], sources: [],
  pending_approvals: pending.map((e) => ({ execution_id: e, approval_id: `apr_${e}` })),
});

const ui = () =>
  render(
    <I18nProvider initial="en">
      <ResearchWorkspace onClose={() => undefined} pollMs={20} />
    </I18nProvider>,
  );

beforeEach(() => {
  Object.values(api).forEach((f) => f.mockReset());
  api.list.mockResolvedValue({ items: [], enabled: true });
  api.approvals.mockResolvedValue({ items: [] });
});

describe("research workspace", () => {
  it("starts a run in the background and polls it until it finishes", async () => {
    api.create.mockResolvedValue(runView("running"));
    api.get.mockResolvedValue(view("running"));
    let polls = 0;
    api.run.mockImplementation(async () => (++polls < 4 ? runView("running") : runView("completed", "# Report\nfindings")));
    ui();
    fireEvent.change(screen.getByTestId("research-question"), { target: { value: "Graphene anodes?" } });
    fireEvent.click(screen.getByTestId("research-start"));
    await waitFor(() => expect(api.create).toHaveBeenCalledWith("Graphene anodes?"));
    expect(await screen.findByTestId("research-running")).toBeTruthy();
    await waitFor(() => expect(screen.getByTestId("research-report").textContent).toContain("findings"));
    expect(screen.queryByTestId("research-running")).toBeNull();
    // the research view was read while the run was still running: the runs list shows the newer state
    expect(screen.getByText(/#1 · rules · completed/)).toBeTruthy();
  });

  it("shows what each pending network action would do and sends only the owner's decision", async () => {
    api.list.mockResolvedValue({
      items: [{ id: "res_1", question: "Graphene anodes?", status: "active", privacy: "personal", updated_at: "" }],
      enabled: true,
    });
    api.get.mockResolvedValue(view("awaiting_approval", ["ex_1", "ex_2"]));
    api.run.mockResolvedValue(runView("awaiting_approval"));
    api.execution.mockImplementation(async (e: string) => ({
      id: e, tool_id: "web.search", status: "awaiting_approval", arguments: { query: `q-${e}` }, risk: 2,
      capabilities: [{ name: "net.fetch", scope: "api.openalex.org" }],
      decision: { verdict: "ask", reason: "R2 exceeds autonomy L1", approval_id: `apr_${e}` },
    }));
    api.approvals.mockResolvedValue({
      items: [
        { id: "apr_ex_1", status: "pending", expires_at: Date.now() / 1000 + 45 },
        { id: "apr_ex_2", status: "pending", expires_at: Date.now() / 1000 - 5 },
      ],
    });
    api.decide.mockResolvedValue({});
    ui();
    fireEvent.click(await screen.findByText("Graphene anodes?", { selector: "button" }));
    const items = await screen.findAllByTestId("research-approval");
    expect(items).toHaveLength(2);
    expect(items[0]!.textContent).toContain("web.search");
    expect(items[0]!.textContent).toContain("q-ex_1");
    expect(items[0]!.textContent).toContain("net.fetch → api.openalex.org"); // where it would go
    expect(items[0]!.textContent).toContain("R2 exceeds autonomy L1");
    expect(items[0]!.textContent).toMatch(/expires in 4\d s/);
    expect(items[1]!.textContent).toContain("has expired");
    expect(api.decide).not.toHaveBeenCalled(); // nothing is approved by showing it
    fireEvent.click(screen.getAllByText("Deny")[1]!);
    await waitFor(() => expect(api.decide).toHaveBeenCalledWith("res_1", [], ["ex_2"]));
  });

  it("browses sources (kept skipped ones too), inspects evidence in its source text, records decisions, uploads", async () => {
    const acquired: SourceRow = {
      id: "src_1", research_id: "res_1", title: "Sparse Transformers", ref: "https://arxiv.org/pdf/1904.10509",
      kind: "scholarly", provider: "openalex", status: "acquired", trust: "untrusted", retrieved_at: "2026-12-15T10:00:00Z",
      content_sha256: "abc123",
      body: { provider_metadata: { authors: ["R. Child", "S. Gray"], published: "2019-04-23" }, relevance: { current: { class: "directly_relevant" } } },
    };
    const skipped: SourceRow = {
      id: "src_2", research_id: "res_1", title: "Big Bird", ref: "https://proceedings.neurips.cc/x.pdf", kind: "scholarly",
      provider: "openalex", status: "skipped", trust: "untrusted",
      body: { error: { code: "host_not_allowed", message: "the host is not in the web allowlist; not retrieved" } },
    };
    const ev: EvidenceRow = {
      id: "ev_1", run_id: "run_1", source_id: "src_1", evidence_type: "published_research_finding",
      verification_status: "single_source", trust: "untrusted",
      body: { excerpt: "sparse factorizations reduce cost", location: { char_start: 10, char_end: 43 }, quantities: [{ text: "O(n√n)" }], type_basis: ["study wording"] },
    };
    api.list.mockResolvedValue({
      items: [{ id: "res_1", question: "Graphene anodes?", status: "active", privacy: "personal", updated_at: "" }],
      enabled: true,
    });
    api.get.mockResolvedValue({ ...view("completed"), sources: [acquired, skipped] });
    api.run.mockResolvedValue({ ...runView("completed", "# R"), evidence: [ev] });
    api.source.mockResolvedValue({
      ...acquired,
      document: { format: "pdf", status: "complete", text: "Abstract. sparse factorizations reduce cost of attention.", text_chars: 56 },
    });
    api.setEvidence.mockResolvedValue({});
    api.upload.mockResolvedValue({});
    ui();
    fireEvent.click(await screen.findByText("Graphene anodes?", { selector: "button" }));
    fireEvent.click(await screen.findByTestId("research-tab-sources"));
    const rows = await screen.findAllByTestId("research-source");
    expect(rows.map((r) => r.getAttribute("data-status"))).toEqual(["acquired", "skipped"]);
    expect(rows[1]!.textContent).toContain("host_not_allowed");
    fireEvent.click(screen.getByText("Sparse Transformers"));
    const detail = await screen.findByTestId("research-source-detail");
    expect(detail.textContent).toContain("R. Child, S. Gray");
    expect(detail.textContent).toContain("abc123");
    expect(screen.getByRole("link").getAttribute("rel")).toContain("noopener");
    // evidence → shown in its source with the excerpt marked at the stored location
    fireEvent.click(screen.getByTestId("research-tab-evidence"));
    const item = await screen.findByTestId("research-evidence-item");
    expect(item.textContent).toContain("O(n√n)");
    expect(item.textContent).toContain("Sparse Transformers");
    fireEvent.click(screen.getByText("Show in source"));
    expect((await screen.findByTestId("research-excerpt-mark")).textContent).toBe("sparse factorizations reduce cost");
    expect(api.source).toHaveBeenLastCalledWith("src_1", 10); // the text window is fetched around the excerpt
    fireEvent.click(screen.getByTestId("research-tab-evidence"));
    fireEvent.click(await screen.findByText("Mark verified"));
    await waitFor(() => expect(api.setEvidence).toHaveBeenCalledWith("ev_1", "user_verified"));
    // upload: the file's bytes go base64 to this research
    const file = new File(["hello notes"], "notes.md", { type: "text/markdown" });
    fireEvent.change(screen.getByTestId("research-upload"), { target: { files: [file] } });
    await waitFor(() => expect(api.upload).toHaveBeenCalledWith("res_1", "notes.md", btoa("hello notes")));
  });

  it("shows the research's knowledge graph and opens records from it", async () => {
    const node = (id: string, kind: string, label: string, origin: string | null, ref: string | null = null) => ({
      id, kind, label, origin, record_ref: ref, shared: origin == null, props: kind === "evidence" ? { verification: "single_source" } : {},
    });
    const edge = (id: string, src: string, dst: string, kind: string, origin = "res_1") => ({ id, src, dst, kind, origin, basis: "rule" });
    const g: ResearchGraphView = {
      research_id: "res_1",
      nodes: [
        node("kn_r", "research", "Graphene anodes?", "res_1", "research:res_1"),
        node("kn_s", "source", "Sparse Transformers", "res_1", "research_source:src_1"),
        node("kn_w", "work", "arXiv 1904.10509", null),
        node("kn_c", "concept", "graphene anodes", null),
        node("kn_e", "evidence", "sparse factorizations reduce cost", "res_1", "research_evidence:ev_1"),
        node("kn_r2", "research", "Other question", "res_2", "research:res_2"),
        node("kn_s2", "source", "Other copy", "res_2", "research_source:src_9"),
      ],
      edges: [
        edge("e1", "kn_r", "kn_s", "has_source"),
        edge("e2", "kn_s", "kn_w", "copy_of"),
        edge("e3", "kn_r", "kn_c", "about"),
        edge("e4", "kn_e", "kn_s", "from_source"),
        edge("e5", "kn_s2", "kn_w", "copy_of", "res_2"),
        edge("e6", "kn_r2", "kn_s2", "has_source", "res_2"),
      ],
      linked_research: ["res_2"],
      truncated: false,
    };
    const ev: EvidenceRow = {
      id: "ev_1", run_id: "run_1", source_id: "src_1", evidence_type: "published_research_finding",
      verification_status: "single_source", trust: "untrusted",
      body: { excerpt: "sparse factorizations reduce cost", location: { char_start: 10, char_end: 43 } },
    };
    api.list.mockResolvedValue({
      items: [{ id: "res_1", question: "Graphene anodes?", status: "active", privacy: "personal", updated_at: "" }],
      enabled: true,
    });
    api.get.mockResolvedValue(view("completed"));
    api.run.mockResolvedValue({ ...runView("completed", "# R"), evidence: [ev] });
    api.graph.mockResolvedValue(g);
    api.source.mockResolvedValue({
      id: "src_1", research_id: "res_1", title: "Sparse Transformers", ref: "https://arxiv.org/pdf/1904.10509", kind: "scholarly",
      provider: "openalex", status: "acquired", trust: "untrusted", body: {},
      document: { format: "pdf", status: "complete", text: "Abstract. sparse factorizations reduce cost of attention.", text_chars: 56 },
    });
    ui();
    fireEvent.click(await screen.findByText("Graphene anodes?", { selector: "button" }));
    fireEvent.click(await screen.findByTestId("research-tab-graph"));
    await screen.findByTestId("research-graph");
    expect(api.graph).toHaveBeenCalledWith("res_1");
    const nodes = screen.getAllByTestId("research-graph-node");
    expect(nodes).toHaveLength(7);
    expect(screen.getByTestId("research-graph-linked").textContent).toContain("1");
    // another research's records are dimmed; shared works and concepts are not
    const far = nodes.filter((n) => n.getAttribute("class")?.includes("vx-kg-far"));
    expect(far.map((n) => n.getAttribute("aria-label"))).toEqual(["Research: Other question", "Source: Other copy"]);
    // a kind can be hidden from the legend
    fireEvent.click(screen.getByTestId("research-graph-kind-evidence"));
    expect(screen.getAllByTestId("research-graph-node")).toHaveLength(6);
    fireEvent.click(screen.getByTestId("research-graph-kind-evidence"));
    // pick the shared work: its links name both researches' sources and the rule
    fireEvent.click(screen.getAllByTestId("research-graph-node").find((n) => n.getAttribute("data-kind") === "work")!);
    const links = screen.getByTestId("research-graph-links");
    expect(links.textContent).toContain("Source: Sparse Transformers");
    expect(links.textContent).toContain("Source: Other copy");
    expect(links.textContent).toContain("(rule)");
    // evidence opens in its source with the excerpt marked
    fireEvent.keyDown(screen.getAllByTestId("research-graph-node").find((n) => n.getAttribute("data-kind") === "evidence")!, { key: "Enter" });
    expect(screen.getByTestId("research-graph-detail").textContent).toContain("single_source");
    fireEvent.click(screen.getByTestId("research-graph-open-evidence"));
    expect((await screen.findByTestId("research-excerpt-mark")).textContent).toBe("sparse factorizations reduce cost");
    expect(api.source).toHaveBeenLastCalledWith("src_1", 10);
    // the other research opens from its node
    fireEvent.click(screen.getByTestId("research-tab-graph"));
    await screen.findByTestId("research-graph");
    fireEvent.click(screen.getAllByTestId("research-graph-node").find((n) => n.getAttribute("aria-label") === "Research: Other question")!);
    fireEvent.click(screen.getByTestId("research-graph-open-research"));
    await waitFor(() => expect(api.get).toHaveBeenLastCalledWith("res_2"));
  });

  it("opens by its own names and has Arabic strings for every key", () => {
    expect(parseCommand("open research lab")).toEqual({ kind: "researchLab" });
    expect(parseCommand("افتح مختبر البحث")).toEqual({ kind: "researchLab" });
    expect(parseCommand("open research")).toMatchObject({ kind: "open", screen: "research" });
    expect(Object.keys(researchAr).sort()).toEqual(Object.keys(researchEn).sort());
  });

  it("puts the answer first: values with pages, their agreement, and the way to the sentence", async () => {
    const row = (i: number, v: number, more = {}) => ({
      label: `S${i}`, title: `Study ${i}`, url: `https://x.test/${i}.pdf#page=2`, page: 2, evidence_id: `ev_${i}`,
      sentence: `Copper has ${v} W/mK.`, low: v, high: v, written: `${v} W/mK`, conditions: ["20 °C"], cited: false,
      computed: false, counted: true, ...more,
    });
    const answer = {
      text: "", points: [{ statement: "Copper conducts well.", claim_id: "c1", confidence: "low" as const, why: "one source",
        citations: [{ label: "S1", page: null, url: "javascript:alert(1)", evidence_id: "ev_1" }] }],
      figure: { title: "Thermal conductivity of copper", low: 392, high: 401, middle: 398, unit: "W/(m·K)", sources: 3, calculated: false,
        confidence: "high" as const, why: "3 independent sources agree within 10 %", apart: [],
        rows: [row(1, 398), row(2, 401), row(3, 392), row(4, 500, { computed: true, counted: false })] },
    };
    const ev = { id: "ev_2", run_id: "run_1", source_id: "src_2", evidence_type: "x", verification_status: "single_source", trust: "untrusted", body: { location: { char_start: 900 } } };
    api.list.mockResolvedValue({ items: [{ id: "res_1", question: "Copper?", status: "active", privacy: "personal", updated_at: "" }], enabled: true });
    api.get.mockResolvedValue(view("completed"));
    api.run.mockResolvedValue({ ...runView("completed", "# R"), evidence: [ev], report: { markdown: "# R", body: { answer } } });
    api.source.mockRejectedValue(new Error("not here"));
    ui();
    // the latest research opens by itself
    const card = await screen.findByTestId("research-answer");
    expect(card.textContent).toContain("392 – 401 W/(m·K)");
    expect(card.textContent).toContain("high");
    expect(screen.getByText("S2, p. 2").getAttribute("href")).toBe("https://x.test/2.pdf#page=2");
    expect(card.innerHTML).not.toContain("javascript:"); // only web addresses become links
    fireEvent.click(screen.getByText("401"));
    await waitFor(() => expect(api.source).toHaveBeenCalledWith("src_2", 900));
  });

  it("goes on by itself once the last open approval is decided", async () => {
    api.list.mockResolvedValue({ items: [{ id: "res_1", question: "Copper?", status: "active", privacy: "personal", updated_at: "" }], enabled: true });
    api.get.mockResolvedValue(view("awaiting_approval", ["ex_1", "ex_2"]));
    api.run.mockResolvedValue(runView("awaiting_approval"));
    api.execution.mockImplementation(async (e: string) => ({ id: e, tool_id: "web.search", status: "awaiting_approval" }));
    api.decide.mockImplementation(async (_r: string, a: string[]) => ({ results: a.map((e) => ({ execution_id: e, status: "completed" })) }));
    ui();
    await screen.findAllByTestId("research-approval");
    fireEvent.click(screen.getAllByText("Approve")[0]!);
    await waitFor(() => expect(api.decide).toHaveBeenCalledWith("res_1", ["ex_1"], []));
    expect(api.cont).not.toHaveBeenCalled(); // the other one still waits
    await waitFor(() => expect((screen.getByTestId("research-approve-all") as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByTestId("research-approve-all"));
    await waitFor(() => expect(api.cont).toHaveBeenCalledWith("res_1"));
  });

  it("draws values on round steps, and on decades when they span more than a factor of 30", () => {
    const near = scale(392, 401);
    expect(near.ticks[0]!).toBeLessThanOrEqual(392);
    expect(near.ticks.at(-1)!).toBeGreaterThanOrEqual(401);
    expect(near.at(near.ticks[0]!)).toBe(0);
    const far = scale(0.2, 5300);
    expect(far.ticks[0]).toBeCloseTo(0.1);
    expect(far.at(0.1)).toBeCloseTo(0);
    expect(scale(5, 5).ticks.length).toBeGreaterThan(1);
  });
});
