# Fiction-to-feasibility analyzer (Directive #6, M9)

THINK BEYOND THE KNOWN. VECTOR takes a concept from fiction or speculation apart into its physical
principles and checks each one against numbers.

- Package: `backend/src/vector/feasibility/` (pure: no Guardian, storage, tools, network or
  processes — enforced by an import-linter contract).
- Tool: `feasibility.analyze`, Guardian capability `feasibility.model` (R0, pure computation).
- API: `POST /api/v1/feasibility/analyze` `{concept, category?, params?}` (token required).
- HUD: say or type "open feasibility" (Arabic: "افتح الجدوى").

## The 13 steps

1 physical principles · 2 required subsystems · 3 energy · 4 power · 5 mass · 6 thrust ·
7 heat generation and dissipation · 8 materials · 9 nearest real technology · 10 classification ·
11 research gaps · 12 alternative approaches · 13 references.

Every number carries an evidence label: **computed** (from the model), **reference data** (always
with a citation key), **assumed** (a stated default the user can change) or **input** (the user's
value). Unknown parameters are listed as ignored, never silently used.

## Which model answers

1. **Physics screen**: perpetual motion, reactionless thrust, antigravity and faster-than-light
   travel are classed *Inconsistent* before any model runs, with the law and real alternatives.
2. **Principle model**: a concept is routed to one of the categories below only on strong keyword
   evidence, or when the user picks the category. The output names the model and matched words.
3. **Generic energy budget**: anything else is *Unknown*; VECTOR computes only what the given
   power, duration and mass allow.

## The five classes

Each requirement is a ratio need ÷ state of the art (bigger is harder): ≤ 1 **Established**,
≤ 3 **Difficult but feasible**, > 3 **Requires a technological breakthrough**. A requirement that
violates established physics is **Inconsistent with established physical laws**; a concept with no
principle model is **Unknown**. The concept *as described* takes its worst requirement; the
*best known path* is the best class among the concept and its alternatives.

## Principle models (generic categories)

| Category | Physics | Key references |
|---|---|---|
| Compact power source | D-T fusion energy per reaction, fuel mass, Lawson triple product, ion density from P = n²⟨σv⟩E/4, confining field from plasma beta, confinement-time size scaling, neutron wall load, surface heat flux vs boiling critical heat flux, radiator area, shield mass; Li-ion comparison | Lawson 1957; Bosch & Hale 1992; ITER Physics Basis 1999; NIF 2024; Tarascon & Armand 2001; Incropera |
| Personal flight | Momentum-theory hover power with figure of merit, downwash velocity, battery mass vs turbojet fuel (TSFC), drive losses; larger-rotor alternative | Leishman 2006; Tarascon & Armand 2001 |
| Protective self-healing material | Impact energy, panel mass, healing efficiency, repeat cycles, healing speed | White 2001; Toohey 2007 |
| Smart adhesive fibre | Fibre cross-section from silk strength, contact area at gecko and synthetic adhesion. Material and attachment only: projecting or launching a fibre is outside VECTOR's safety boundary | Gosline 1999; Autumn 2000, 2002 |
| Mid-air display | Hologram pixel pitch from the grating equation, pixel count, data rate; an image in empty air with no scatterer is inconsistent with optics; trapped-particle and AR alternatives | Goodman; Smalley 2018; Hirayama 2019 |

The benchmark concepts named in the directive live only in tests and evidence
(`backend/tests/test_feasibility.py`, `docs/verification/d6/m9/`), never as product presets.

## Concept renders

Each analysis with a principle model draws a 3D illustration for its category (three.js; a flat
drawing where WebGL is missing). Every render carries the watermark "CONCEPT RENDER · NOT A
VALIDATED ENGINEERING MODEL" and the class; it is never presented as an engineering model.

## Limits

First-order models: no plasma transport code, no CFD, no FEA. Values labelled *assumed* are
order-of-magnitude defaults (for example the 1 m neutron shield, the room-temperature healing
time, the synthetic dry-adhesive stress, the commercial modulator pitch); change them in the
workspace and re-run. The armour model checks impact
energy, mass and healing, not ballistic protection.
