# Report — Directive #2 close-out, Directive #3 handoff, Directive #4 capability 5

```
DIRECTIVES: #2 (closed), #3 (steps 1-4 done, step 5 cancelled), #4 capability 5 (body model)
BRANCH / HEAD: claude/clever-fermi-cvtjzg @ 01fefaf (+ this report)
CI: not run. The manual workflow_dispatch was refused by GitHub before any job started:
  "recent account payments have failed or your spending limit needs to be increased" (owner
  billing). Local gates below are the only evidence.
```

## DONE

### Directive #2: closed (2026-12-22)

| Check | Result |
|---|---|
| Acceptance, 31 held-out live missions, run 7 at `4e95eaf` | **29/31 (94 %), 0 wrong-verified.** By category: plan 10/12, approval 5/5, refusal 6/6, memory 4/4, team 4/4. Chaining 4/9 |
| The 2 failures | `mx-diag`: no plan, because Gemini returned 503 (19 overload or rate-limit replies in the run). `mx-area`: correct values, but stated as text instead of a placeholder, so the answer was marked *not verified* (safe) |
| Try e2e | 36/36 |
| Restart durability | PASS. A plan paused for approval survives a server restart and finishes verified without repeating steps |
| Independent review | APPROVE WITH FIXES, all three blockers fixed:<br>• a substituted negative or compound value could change operator precedence; it is now parenthesised<br>• after a hosted→local fallback, the answer claimed the prompt never left the device; the label is now sticky<br>• the docs overstated run 4; rewritten |
| History (honest) | Run 1 22/31 (1 wrong-verified) → run 2 24/31 (1) → run 3 21/31 (0) → run 4 28/31 (a checker bug hid a wrong-verified answer, found in run 4b) → run 5 28/31 → run 7 29/31 (0). Full table in [core-model-planning.md](../core-model-planning.md) |

### Directive #3: handoff

- **Done:** steps 1–4:
  - living Orb states and the live mission theatre;
  - the WebGL 3D viewer;
  - live simulation visuals;
  - browser push-to-talk voice.
- **Cancelled:** step 5, superseded by Directive #4.
- **Nothing outstanding** beyond this handoff.

### Directive #4 capability 5: generic adult body model

| Part | Details |
|---|---|
| Tool | `forge.body` 0.2.0, R0 under `forge.compute`. Pure in-process tables with bounded inputs; reachable only through the tool service, so Guardian decides every call |
| Actions | `segments`: mass, length and inertia for 8 segments. `rom`: 23 typical active ranges of motion. `pose`: sagittal posture centre of mass with range warnings. `reach`: arm envelope. `shoulder_load`: static moment of a held load |
| Reachable from | Chat (English and Arabic rules, no model), the planner (allowlist and result-shape hints), REST `POST /api/v1/forge/body`, and the HUD Preview card (stick figure, centre-of-mass plumb line, reach cloud) |
| Sources | Winter/Dempster (BMClab file, compared line by line); Drillis & Contini and AAOS 1965 (transcribed, labelled as such); Rajagopal 2016 OpenSim model (parsed) |
| Verification | [d4-body.md](d4-body.md):<br>• Rajagopal 2016 (independent): mass fractions, all 16 shared ranges of motion within 15°, segment radius of gyration within 15 %. The thigh and foot mass differences are reported, not hidden<br>• Winter composites: within 0.8–3.2 % (a consistency check; same data set)<br>• Standing centre of mass: 0.577 H, inside the literature band 0.55–0.58<br>• Shoulder moment: equal to the hand calculation (an arithmetic check) |
| No project content | Generic adult only; the only preset is a textbook squat |

**Independent review: REJECT, then fixed.** It found three real blockers:
1. **Head-neck and foot values.** Winter's fractions had been applied to lengths they don't describe. The head's centre of mass landed at the top of the skull, and the head inertia came out larger than the thigh's. Neither value is given now; the reason is stated in the output. The posture model approximates the ear-canal head centre at eye height.
2. **Chat routing.** Engineering wording was sent to the body model: "ROM" on a microcontroller, the centre of mass of a rigid body or pendulum, a shaft "shoulder load", the range of motion of a hinge or servo, a SCARA reach envelope, and Arabic مركبة (vehicle). The recogniser now needs a person named, or a human joint for ranges of motion, plus a wider machine exclusion. The 16 probes are now negative tests.
3. **HUD figure clipped.** Everything below the hip was cut off. The figure now keeps one scale on both axes, and a test checks that every drawn point lies inside the viewBox.

**Security audit: RISK LOW, no defect.** Hygiene fixes applied:
- pose angles bounded to ±360°;
- angle names capped at 32 characters and truncated in error text;
- the sign convention of the moment stated;
- the `forge.compute` capability text now names in-process table tools.

## EVALUATION — local gates

| Gate | Result |
|---|---|
| Backend full suite (at `68d9e92`; later commits change the frontend only) | 1912 passed, 11 skipped, 0 failed (14 min 27 s) |
| ruff, ruff format, mypy (420 files), lint-imports | clean; clean; no issues; 28 contracts kept |
| Frontend typecheck, vitest, build | clean; 293 passed; built |
| Secret scan | 1047 files, 0 findings |
| Live HUD, try mode at `01fefaf` | All five body buttons ran with 0 console errors. Standing CoM 1.010 m (0.577 H): figure, floor and plumb line visible. Squat 0.703 m, over the feet. Reach 0.770 m. Shoulder 43.47 N·m. 23 ranges of motion |
| Live chat at `01fefaf` | "Shoulder moment holding 5 kg at 90° for a 80 kg person 1.75 m tall" → `forge.body`, 44.95 N·m. "ما مدى حركة الكوع؟" → `forge.body`, verdict data. "How much ROM does the ATmega328P have?" → the general model, not the body tool |

## FAILED / NOT DONE

- **CI** did not run (owner billing; see the header).
- **Transcribed tables:** the Drillis & Contini and AAOS values still need a check against the printed pages. physio-pedia, CDC, Wikipedia and ANSUR are blocked by this network's proxy.
- **Body model limits:**
  - sagittal and symmetric only;
  - one population table (Dempster, an elderly sample);
  - static gravity moments only; no muscles or dynamics;
  - the hand fractions are applied to wrist-to-fingertip, so the hand centre of mass is slightly overestimated (stated in the output).
- **Carried open items:**
  - a second review of the cap 3 fixes;
  - an independent reference for assembly inertia;
  - material source re-checks;
  - STEP import;
  - loft/sweep timing;
  - an optional second red-team round on the D2 safety boundary;
  - number formatting in plan answers (30-digit decimals);
  - the tool planner's hosted call has no explicit `leaves_device` flag in `toolplan.result` (audit, older code).

## WHAT TO TRY IN THE HUD

Also in [preview.md](../preview.md#try-these), rows 40–42.

1. Type `What is the range of motion of the knee?`, or in Arabic `ما مدى حركة الكوع؟`. Typical active range, with the Rajagopal model's limit beside it and the sources named.
2. Type `Shoulder moment holding 5 kg at 90° for a 80 kg person 1.75 m tall`. Expect 44.95 N·m, gravity only.
3. Preview → **Human body model** → **Standing centre of mass**, then **Squat centre of mass**. A gold-on-black stick figure with the centre-of-mass plumb line falling over the feet.
4. Preview → **Human body model** → **Arm reach envelope**. A fingertip cloud around the shoulder marker; maximum reach 0.770 m.
5. Type `How much ROM does the ATmega328P have?`. It is answered as a microcontroller question, not routed to the body model.

## EARTH TWIN PROGRESS

- **No change in this step.** E1–E5 are built as listed in [d4-report-caps-1-3.md](d4-report-caps-1-3.md#earth-twin-progress).
- **Still waiting on the owner:** USGS earthquakes and Open-Meteo ERA5 are refused by this environment's network proxy, so those two layers stay fixture-tested only.

## DECISIONS NEEDED FROM THE OWNER

1. **GitHub Actions billing.** CI cannot start until the account's payment or spending limit is fixed.
2. **Optional.** Allow `earthquake.usgs.gov` and `archive-api.open-meteo.com`, so the two Earth layers can be verified live.

## NEXT

1. Capability 6, multibody motion with MuJoCo (4.2.0 is available from PyPI here). Benchmarks: double pendulum (energy and chaos), the slider-crank, and robot-arm joint torques against closed form.
2. Then 10 control → 8 electronics → 11 thermal, in the order in directive-4.md.
