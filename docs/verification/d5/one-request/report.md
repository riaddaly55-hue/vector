# Six-axis arm: studio report

2026-12-28. Made by VECTOR in 242 s from one request. Calculated and simulated, not built or measured.

## Result

- Sizes: Upper arm length (J2 to J3) 260 mm, Forearm length (J3 to J5) 215 mm, Base tower diameter 124 mm, Upper arm thickness 40 mm, Housing edge fillet 8 mm, Base plate size 260 mm.
- Payload 0.5 kg; 10.27 kg of arm (upper bound: the housings, turret and links are modelled as solid bodies (no internal shelling or ribs); motors, bearings and fasteners at datasheet or computed steel mass).
- Added from the library: NEMA 17 stepper, 34 mm body, Raspberry Pi 4 Model B.
- 10 of 10 checks are met.

## Checks

| Check | Value | Limit | Met | How |
|---|---|---|---|---|
| Checks of the CAD model | 6 | 6 | yes | every solid valid; parts, motors, screws and joints counted |
| NEMA 17 stepper, 34 mm body sits free on the plate | 0 overlaps | 0 overlaps | yes | cut with every other solid; stands within the edges of the plate |
| Raspberry Pi 4 Model B sits free on the plate | 0 overlaps | 0 overlaps | yes | cut with every other solid; stands within the edges of the plate |
| Positions of the motion with a collision | 0 of 25 | 0 of 25 | yes | exact cuts of the solids |
| Safety of the upper arm against yield | 227 | 2 | yes | finite elements, twice the weight with every part as far out as its joints could ever bring it: 28.9 N·m at J2 |
| Holding torque, solver against lever sum | 0.0342 % | 1 % | yes | MuJoCo against weight × lever; both use the masses of the solids |
| Largest share of a drive to hold the arm | 43 % | 50 % | yes | with gearboxes of 50:1, everywhere on the way |
| Fastest motor | 491 rpm | 600 rpm | yes | from the plan of the motion |
| Largest share of a drive in motion | 64.3 % | 97 % | yes | joint J2, MuJoCo with the payload all the way; share of the torque the motor is taken to have left at its speed |
| Farthest from the plan | 1.58 ° | 3 ° | yes | joint J6, position servos behind the gearboxes |

## Steps

### 1. Design (done)

89 solids, 6 joints, 7 motors and 46 fasteners from the library, 10.27 kg. On the base plate: NEMA 17 stepper, 34 mm body, Raspberry Pi 4 Model B.

- `forge.design` completed, files fj_dc3c2116a4374734: forge.design: verified; 89 parts (169 solids), 6 joints, 7 motors, 46 fasteners, 326354 triangles, mass 10.3 kg, built in 9.03 s; files: arm6.glb, arm6.step, arm6.json, arm6_twin.json (job fj_dc3c2116a4374734)

### 2. Motion (done)

Pick and place: 25 positions, no collision.

- `forge.design` completed, files fj_565ddc0f929443c6: forge.design: verified; pick_and_place: 25 poses, 862 pairs of parts cut with each other

### 3. Strength (done)

Upper arm of aluminium: 1.2 MPa at most on three meshes, 17 µm of sag, 227 times safe against yield.

- `forge.fea` completed, files fj_78627161213c45e1: forge.fea: verified; static analysis of arm6_upper_arm; max displacement 0.01723 mm; peak von Mises 1.184 MPa away from supports (2.563 MPa at a support, likely a singularity); safety factor on yield 227; 23589 nodes, C3D10; files: fea.inp, fea.frd (job fj_78627161213c45e1)

### 4. Physics (done)

Pick and place in 10.0 s with gearboxes of 50:1: at most 64 % of what a drive can give (J2), 1.6° from the plan at most.

- `forge.multibody` completed, files fj_d38907d92e5c49d7: forge.multibody: verified; model desktop_6-axis_arm_twin; J1 0; J2 9.469; J3 2.353; J4 -0.05743; J5 0.008274; J6 5.62e-20
- `forge.multibody` completed, files fj_72a150dde6504345: forge.multibody: verified; model desktop_6-axis_arm_twin; 526 samples over 10.5 s; final J1 2.889e-08, J2 -0.05931, J3 -0.2891, J4 0.06322, J5 0.0004596, J6 6.73e-06; numerical only (finite results); no independent reference for a custom model

### 5. Picture (done)

Blender Cycles, 1280 × 720, 87 s.

- `forge.render` completed, files fj_d03def63adb244c2: forge.render: verified; 89 parts (169 solids), 6 joints, 7 motors, 46 fasteners, 326290 triangles, mass 10.3 kg, built in 8.07 s; rendered 1280x720 still in 87.1 s; files: arm6.glb, arm6.json, arm6_twin.json, arm6_render.png (job fj_d03def63adb244c2)

## Parts

| Part | Number | Material or kind | kg | Mass from |
|---|---|---|---|---|
| J2 cap | 1 | anodized dark | 0.01701 | volume of the solid × density |
| J2 flange | 1 | anodized dark | 0.0503 | volume of the solid × density |
| J3 flange | 1 | anodized dark | 0.0433 | volume of the solid × density |
| J4 flange | 1 | anodized dark | 0.02557 | volume of the solid × density |
| J4 ring | 1 | anodized dark | 0.00468 | volume of the solid × density |
| J5 flange | 1 | anodized dark | 0.02131 | volume of the solid × density |
| base label | 1 | plastic yellow | 7e-05 | volume of the solid × density |
| base plate | 1 | gunmetal | 1.45225 | volume of the solid × density |
| base tower | 1 | aluminum anodized silver | 0.65466 | volume of the solid × density |
| cable clip 3 | 1 | plastic black | 0.00058 | volume of the solid × density |
| cable clip 7 | 1 | plastic black | 0.00058 | volume of the solid × density |
| forearm | 1 | aluminum anodized silver | 0.90599 | volume of the solid × density |
| forearm cover | 1 | gunmetal | 0.01073 | volume of the solid × density |
| hose coupler | 1 | brass | 0.00416 | volume of the solid × density |
| link1 cable | 1 | rubber black | 0.00558 | volume of the solid × density |
| link2 cable | 1 | rubber black | 0.00666 | volume of the solid × density |
| link3 cable | 1 | rubber black | 0.00453 | volume of the solid × density |
| link4 cable | 1 | rubber black | 0.00268 | volume of the solid × density |
| suction bellows | 1 | rubber black | 0.01501 | volume of the solid × density |
| tool flange | 1 | anodized dark | 0.01783 | volume of the solid × density |
| turret | 1 | aluminum anodized silver | 2.60427 | volume of the solid × density |
| turret cover | 1 | gunmetal | 0.01944 | volume of the solid × density |
| turret label | 1 | plastic yellow | 4e-05 | volume of the solid × density |
| upper arm | 1 | aluminum anodized silver | 2.06842 | volume of the solid × density |
| upper arm cover | 1 | gunmetal | 0.03108 | volume of the solid × density |
| upper arm label | 1 | plastic yellow | 4e-05 | volume of the solid × density |
| vacuum adapter | 1 | aluminum brushed | 0.03576 | volume of the solid × density |
| vacuum fitting | 1 | brass | 0.00192 | volume of the solid × density |
| vacuum hose | 1 | rubber black | 0.00056 | volume of the solid × density |
| vacuum stem | 1 | steel polished | 0.00631 | volume of the solid × density |
| wrist body | 1 | aluminum anodized silver | 0.21945 | volume of the solid × density |
| wrist label | 1 | plastic yellow | 2e-05 | volume of the solid × density |
| wrist yoke | 1 | aluminum anodized silver | 0.28021 | volume of the solid × density |
| Deep groove ball bearing 6805-2RS | 1 | library | 0.022 | iso15 |
| Deep groove ball bearing 6806-2RS | 1 | library | 0.026 | iso15 |
| NEMA 14 stepper, 28 mm body | 1 | library | 0.14 | nema |
| NEMA 14 stepper, 34 mm body | 1 | library | 0.18 | nema |
| NEMA 17 stepper, 34 mm body | 1 | library | 0.22 | nema |
| NEMA 17 stepper, 40 mm body | 1 | library | 0.28 | nema |
| NEMA 17 stepper, 48 mm body | 2 | library | 0.36 | nema |
| Raspberry Pi 4 Model B | 1 | library | 0.046 | rpi |
| M2.5 socket head cap screw (ISO 4762), 8 mm long | 4 | library | 0.00058 | iso4762 |
| M3 socket head cap screw (ISO 4762), 10 mm long | 8 | library | 0.00103 | iso4762 |
| M3 socket head cap screw (ISO 4762), 6 mm long | 4 | library | 0.00081 | iso4762 |
| M3 socket head cap screw (ISO 4762), 8 mm long | 16 | library | 0.00092 | iso4762 |
| M4 socket head cap screw (ISO 4762), 10 mm long | 6 | library | 0.00203 | iso4762 |
| M6 socket head cap screw (ISO 4762), 16 mm long | 4 | library | 0.00659 | iso4762 |
| STS3215 serial bus servo | 1 | library | 0.055 | feetech |
| M6 plain washer (ISO 7089) | 4 | library | 0.00102 | iso7089 |

## Not covered

- Nothing was built or measured.
- The gearboxes are not in the drawing: the motors are drawn alone. Ratio, efficiency (0.8), and stiffness are assumptions; play and wear are not in the calculation.
- The housings are drawn solid, so the arm is heavier here than a hollow one.
- Only the upper arm was calculated with finite elements; bolts, bearings and the other links were not.
- The gearbox is chosen for this pick and place. Stretched out farther than on its way, the arm can need more than half of a drive to hold still.
- The motors are taken to keep half of their holding torque up to 600 turns a minute, which is typical; the data sheet of motor and driver decides.
- The simulation knows no contacts: the cup holds the payload from start to end. The payload itself is not in the collision check.
- No device that notices people is part of the design.
