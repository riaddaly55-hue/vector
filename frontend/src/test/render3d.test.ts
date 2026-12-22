import { material, PRESET_NAMES, PRESETS } from "../render3d/materials";

describe("studio material presets", () => {
  it("offers at least ten physically based presets", () => {
    expect(PRESET_NAMES.length).toBeGreaterThanOrEqual(10);
    for (const name of PRESET_NAMES) {
      const p = PRESETS[name]!;
      expect(p.metalness).toBeGreaterThanOrEqual(0);
      expect(p.metalness).toBeLessThanOrEqual(1);
      expect(p.roughness).toBeGreaterThanOrEqual(0);
      expect(p.roughness).toBeLessThanOrEqual(1);
    }
  });

  it("shares one material per preset and falls back for unknown names", () => {
    expect(material("steel_polished")).toBe(material("steel_polished"));
    expect(material("no_such_preset").name).toBe("aluminum_brushed");
    expect(material("emissive_amber").emissiveIntensity).toBeGreaterThan(0);
  });
});
