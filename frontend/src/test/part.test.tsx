import { render, screen } from "@testing-library/react";
import { PlanCard } from "../components/chat/PlanCard";
import { I18nProvider } from "../i18n/I18n";
import { partFromExecution, rebuildArguments } from "../reality/PartView";
import { decode } from "../reality/buffers";

/** One triangle in the engine's base64 little-endian layout. */
function buffers() {
  const b64 = (a: ArrayBufferView) => btoa(String.fromCharCode(...new Uint8Array(a.buffer)));
  return {
    encoding: "base64-le",
    vertex_count: 3,
    index_count: 3,
    positions: b64(new Float32Array([0, 0, 0, 0.12, 0, 0, 0, 0.08, 0])),
    normals: b64(new Float32Array([0, 0, 1, 0, 0, 1, 0, 0, 1])),
    indices: b64(new Uint32Array([0, 1, 2])),
  };
}

const view = (data: Record<string, unknown>) => ({
  id: "ex1", tool_id: "geometry.cad_plate", arguments: { requirements: { length: 120 }, export: { directory: "out" } },
  result: { output: { verdict: "valid", data } },
});

describe("CAD part in 3D", () => {
  it("reads the engine's own buffers and properties from an execution, nothing invented", () => {
    const p = partFromExecution(view({
      buffers: buffers(),
      report: { properties: { display: { size: [120, 80, 6], unit: "mm", volume: 57000.68 }, validation: { triangles: 1140 } } },
    }))!;
    expect(p.size).toEqual([120, 80, 6]);
    expect(p.volume).toBeCloseTo(57000.68);
    expect(p.triangles).toBe(1140);
    expect(p.verdict).toBe("valid");
    expect(p.rebuilt).toBe(false);
    expect(Array.from(decode(p.buffers).indices)).toEqual([0, 1, 2]);
  });

  it("a run without buffers is rebuilt with the same requirements and never exports", () => {
    expect(partFromExecution(view({ report: {} }))).toBeNull();
    expect(partFromExecution(view({ buffers: { omitted: "20000 triangles" } }))).toBeNull();
    expect(rebuildArguments(view({}))).toEqual({ requirements: { length: 120 }, include_buffers: true });
    expect(rebuildArguments({ ...view({}), tool_id: "science.units" })).toBeNull();
  });

  it("a completed plate step in a plan card offers the 3D view; other steps do not", () => {
    render(
      <I18nProvider>
        <PlanCard plan={{
          status: "done", verified: true, checks: [],
          steps: [
            { id: "s1", toolId: "geometry.cad_plate", purpose: "", role: "compute", state: "completed", executionId: "ex1" },
            { id: "s2", toolId: "science.units", purpose: "", role: "compute", state: "completed", executionId: "ex2" },
          ],
        }} />
      </I18nProvider>,
    );
    expect(screen.getAllByTestId("view-3d")).toHaveLength(1);
    expect(screen.getByTestId("view-3d")).toHaveTextContent("View in 3D");
  });
});
