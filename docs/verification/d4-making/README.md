# Print layers and milling paths (directive #4, capability 4)

What it does and its limits: `docs/machine.md`. Nothing here was printed or milled: the results are sliced or simulated.

| Case | Compared with | Result |
|---|---|---|
| Plate, block, cylinder, ball sliced | section area of the exact solid, five layers each | within 0.04 to 0.65 % |
| Plate, block, cylinder milled | the exact part, height map of the simulated cutter | 0.000 mm too deep, 0 rapid moves through material, 0 mm³ left |
| Ball milled from one side | must fail | fails: 3431 mm³ under the overhang or left as steps |
| T shape printed without supports | must fail | fails "overhangs"; passes with supports |

Tests: `backend/tests/test_toolpaths.py`. Pictures from the running HUD: `print.jpg`, `print_bracket.jpg`, `mill.jpg`,
`mill_pocket.jpg`, `ar_mill.jpg` (taken before the block got closed sides in the picture).
Security audit and independent review: open.
