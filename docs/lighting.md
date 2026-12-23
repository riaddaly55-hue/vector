# Lighting and emissives (Directive #6 M8)

General lighting engineering: LEDs, drivers, cooling, diffusers, light guides, light pipes, rooms and whole
lamps, and lamps in real units in the 3D studio. No product templates. Package `vector.lighting` (pure);
tools `light.*`; REST `POST /api/v1/lighting/{tool}`; HUD: type "open light lab" (العربية: «افتح مختبر الإضاءة»).
Every answer says it is a model.

| Tool | What it does | Method |
|---|---|---|
| `light.led` | which of 22 LEDs give the wanted light, how many, at what power | flux and forward voltage from the typical values, junction temperature solved with them; light per watt falls by droop at high and by leakage at low current and never exceeds 85 % of the power |
| `light.driver` | resistor, linear, buck or boost: parts, losses, efficiency, flicker, currents in time | averaged converter formulas with losses, checked by a simulation of the switched circuit; IEEE 1789-2015 flicker limits |
| `light.cooling` | junction to air through board, paste and a finned heat sink; number of fins; best gap | natural convection between plates (Bar-Cohen and Rohsenow), radiation, fin efficiency |
| `light.diffuser` | LEDs behind a sheet in a white box: evenness, efficiency, haze, directions of the light | Monte Carlo light transport with Henyey-Greenstein scattering and Fresnel surfaces |
| `light.plate` | edge-lit plate with printed dots, graded until the light is even | Monte Carlo rays, dot density corrected in rounds |
| `light.pipe` | bent light pipe: light through, where it escapes, safe bend radius | rays in three dimensions with total reflection; section as thick as it is wide, bend in one plane |
| `light.room` | illuminance on the task plane, evenness, need by use, IES file | point formula plus reflected light between the surfaces; EN 12464-1 values |
| `light.lamp` | LEDs, driver, cooling and optics together: lumens, watts, candela, lux, battery time, IES file | the models above |

All are R0 (`light.model`): arithmetic only, no device, no network, no files. The chat reads fully stated questions by
rules in English and Arabic (room lighting, series resistor, choice of LEDs); everything else goes through the planner.

## Lamps in the 3D studio

The panel "Lamps" lights the open model with spots, bulbs and square panels given in lumens, kelvin, degrees and
millimetres, and can make any selected part glow with a number of lumens. "Show in the 3D studio" takes a
calculated lamp over from the light lab.

- A white surface at the reference illuminance has the radiance 1. The reference follows the light at the model;
  "Exposure" moves it in stops and "White balance" sets the colour that looks white.
- Spot: the same cosᵐ beam as in the light lab, up to 160°, so both show the same candela and lux. Coloured LEDs
  keep their colour. Panel: an even matt square.
  A glowing part has its lumens spread evenly over its own surface: cd/m² = lm / (π · area).
- Glowing faces are drawn at most 40 times brighter than white, so very bright faces look equally bright.
- The lux values ignore shadows and light reflected in the scene. The light of panels and glowing parts casts no
  shadows. Up to four spots cast shadows. A glowing part lights its surroundings as from a point in its middle.

## Checks

`backend/tests/test_lighting.py`, `frontend/src/lighting/lighting.test.ts`:

- LED values at the data sheet's test point; colour of a black body against published chromaticity;
- resistor by hand; converters against the ideal formulas and against the switched circuit; flicker limits;
- air properties, vertical plate and best fin gap against tables and limits of the channel formula;
- scattering slab against van de Hulst: reflected 0.0975 (0.0974), transmitted 0.6595 (0.6610); half space with a
  refracting surface 0.256 (Giovanelli 0.26); haze of clear and opal sheets as in ASTM D1003 (beyond 2.5°);
- light on the sheet against a sum by hand; light in the plate and the pipe adds up; pipe ends 0.9233 (0.9240);
- room: point formula without reflections; with them, light leaving the lamps equals light absorbed within 0.1 %;
- LEDs over their whole current and temperature range: light and heat add up to the power;
- narrow spots in large rooms and the pipe against separate traces made in the review (117 lx; 0.611, 0.806, 0.841);
- IES files hold the stated lumens within 1.5 % from 5° to 160°;
- studio: the renderer's spot integrates to its lumens and gives the light lab's candela; a white surface at the reference has the radiance 1.

## Limits

- **LED values were typed from memory** of data sheets and are marked to check. Compare with the current documents
  before buying.
- Drivers: steady state, ideal control, typical losses; no input filter, no magnetics design, no mains supply.
- Cooling: still air, fins upright, one even plate temperature; no fan.
- Diffuser: endless regular grid of LEDs. Plate and pipe: smooth surfaces, no roughness; the dots reflect as a
  matt surface. The grain in the plate's picture is the noise of the traced rays.
- Room: where spots are narrower than the calculation points are apart, values are averages over the squares named
  in the answer. Empty box with matt surfaces and equal lamps; EN 12464-1 has more requirements (glare, walls, ceiling).
- Beam pictures use a cosine-power beam, not measured candela data. IES files hold the same model beam.
