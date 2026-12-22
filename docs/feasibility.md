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

1. **Physics screen**: perpetual motion, engines without waste heat, reactionless thrust,
   antigravity and faster-than-light travel or signalling are classed *Inconsistent* before any
   model runs, with the law and real alternatives.
2. **Principle model**: a concept is routed to one of the five categories below only on strong
   keyword evidence, or when the user picks the category. The output names the model and the words
   that matched.
3. **Concept library** (`feasibility/concepts.py`, `grand.py`): twenty-two well-known concepts, each with a short
   model of the number that decides it (table below).
4. **General screen**: anything else. VECTOR reads what the concept must *do* (fly, move, lift,
   heat, light, sense, compute, make, treat) from its words and names the relation, parts,
   materials and nearest device for each function. Numbers appear only when the description gives a
   size (a glove, a robot) or the user gives a mass or a power; otherwise the steps say what is
   missing, and the workspace asks for it.
   The class stays *Unknown*, because whether the claimed effect works is not modelled, and the
   result says so beside the verdict.

## The five classes

Each requirement is a ratio need ÷ state of the art (bigger is harder): ≤ 1 **Established**,
≤ 3 **Difficult but feasible**, > 3 **Requires a technological breakthrough**. A requirement that
violates established physics is **Inconsistent with established physical laws**; a concept that
only gets the general screen is **Unknown**. The concept *as described* takes its worst requirement; the
*best known path* is the best class among the concept and its alternatives.

## Principle models (generic categories)

| Category | Physics | Key references |
|---|---|---|
| Compact power source | D-T fusion energy per reaction, fuel mass, Lawson triple product, ion density from P = n²⟨σv⟩E/4, confining field from plasma beta, confinement-time size scaling, neutron wall load, surface heat flux vs boiling critical heat flux, radiator area, shield mass; Li-ion comparison | Lawson 1957; Bosch & Hale 1992; ITER Physics Basis 1999; NIF 2024; Tarascon & Armand 2001; Incropera |
| Personal flight | Momentum-theory hover power with figure of merit, downwash velocity, battery mass vs turbojet fuel (TSFC), drive losses; larger-rotor alternative | Leishman 2006; Tarascon & Armand 2001 |
| Protective self-healing material | Impact energy, panel mass, healing efficiency, repeat cycles, healing speed | White 2001; Toohey 2007 |
| Smart adhesive fibre | Fibre cross-section from silk strength, contact area at gecko and synthetic adhesion. Material and attachment only: projecting or launching a fibre is outside VECTOR's safety boundary | Gosline 1999; Autumn 2000, 2002 |
| Mid-air display | Hologram pixel pitch from the grating equation, pixel count, data rate; an image in empty air with no scatterer is inconsistent with optics; trapped-particle and AR alternatives | Goodman; Smalley 2018; Hirayama 2019 |

## Concept library

| Concept | Deciding number | Class with the defaults |
|---|---|---|
| Invisibility cloak | delay × bandwidth for the visible band | breakthrough |
| Matter teleporter | time to send the atom positions | breakthrough |
| Space elevator | tether specific strength; taper ratio | breakthrough |
| Force-field barrier | light intensity or magnetic field for one atmosphere | breakthrough |
| Tractor beam | light power to hold the weight | breakthrough |
| Flying car | battery mass and discharge rate | difficult |
| Brain-computer interface | words per minute against the 2023 implant | difficult |
| Medical nanorobot | room for a battery and a controller | breakthrough |
| Time travel | speed to the future against the fastest spacecraft; the past is an open question | unknown |
| Artificial gravity | radius for a comfortable spin; a matter of size, not new physics | difficult |
| Wireless power at a distance | coil coupling inside λ/2π; diffraction loss and exposure limit beyond it | breakthrough at 5 m; established for a car pad |
| Weather control | latent heat of the rain against a power station | breakthrough |
| Matter replicator | time to place the atoms | breakthrough |
| Suspended animation | core cooling rate by conduction | breakthrough |
| Levitating board | magnetic field; needs a track | difficult |
| Humanoid robot | battery for the working time | difficult |
| Star-scale energy collector | mass of the collectors against world steel output | breakthrough |
| Terraforming Mars | pressure against the planet's accessible CO₂ | breakthrough |
| Antimatter propulsion | antimatter needed against all made so far | breakthrough |
| Wormhole passage | matter with negative energy density | unknown |
| Copying a mind to a computer | brain volume mapped at synapse resolution | breakthrough |
| Vacuum-tube train | speed against the maglev record; tube length | difficult |

A description can name a version that already exists: teleporting quantum states, cloud seeding,
frozen embryos, cochlear implants. Then that fact sets the class, and a caveat says that the
numbers belong to the general concept.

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
