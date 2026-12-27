# Print layers and milling paths (directive #4, capability 4)

What it does and its limits: `docs/machine.md`. Nothing here was printed or milled: the results are sliced or simulated.

| Case | Compared with | Result |
|---|---|---|
| Plate, block, cylinder, ball sliced | section area of the exact solid, five layers each | within 0.04 to 0.65 % |
| Plate, block, cylinder milled | the exact part, height map of the simulated cutter | 0.000 mm too deep, 0 rapid moves through material, 0 mm³ left |
| Ball milled from one side | must fail | fails: 3431 mm³ under the overhang or left as steps |
| 4 mm slot, 5.5 mm pocket, 4 mm holes without drilling, all with a 6 mm cutter | must fail | fail "all_cut", header of the G-code says NOT VERIFIED |
| Pocket 40 × 30 × 5 mm with sharp corners | corners by hand: 4 × (9 − 2.25π) × 5 = 38.6 mm³ | within 25 % (0.25 mm grid), allowed |
| T shape printed without supports | must fail | fails "overhangs"; passes with supports |

Tests: `backend/tests/test_toolpaths.py`. Pictures from the running HUD: `print.jpg`, `print_bracket.jpg`, `mill.jpg`,
`mill_pocket.jpg`, `ar_mill.jpg`. Drawings: `backend/tests/test_forge_making.py` (through and blind holes, far side, 30 holes on
two sheets, steps, outer diameters). Security audit passed after fixes; first independent review 3/5 (missed slots passed the
check, missing sizes in drawings; both fixed), second open.
