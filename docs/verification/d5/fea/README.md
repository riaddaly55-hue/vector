# Studio item F: strength of a detailed part

The upper arm of the six-axis arm (B1), with its rounded edges, bearing seats and two lightening holes, calculated with gmsh and
CalculiX and shown on the part. In the chat: "Design a six-axis arm with a 260 mm upper arm … check its strength …", then
"Large view" and "Strength".

| Minimum of the directive | Result (260 mm arm, NEMA 17 and Raspberry Pi 4 on the plate, 0.5 kg payload) |
|---|---|
| B1 link with fillets and holes | the solid of the studio's design, without its small screw holes; rounded edges, 1 mm rounding on every hole |
| three meshes, change below 5 % | 23,589 / 35,169 / 56,735 nodes; largest stress away from the support 1.249 / 1.264 / 1.281 MPa (1.34 % between the two finest), displacement 0.01818 / 0.01815 / 0.01814 mm (0.06 %) |
| colour map on the part | yes, stress or displacement, on the bent shape; the unloaded shape is drawn as pale edges |
| mesh lines on and off | yes: the edges of the solved elements |
| safety factor | 215 against yield of aluminium 6061-T6 (about 102 at the support itself, where a held edge raises the stress artificially) |
| marker at the largest stress | yes, with its position; it moves with the bent part; on the rounding between hub and web |

Load: an upper bound beyond any pose the arm can reach. The masses of the built design (4.99 kg beyond the shoulder, drawn solid) and the
payload each at their longest distance, times 2 for motion: 30.5 N·m at the shoulder.

Checks of every run: volume of the mesh against the solid (0.67 %), support forces against the load (residual 1e-7), load path, three
meshes. No formula exists for this shape; a test compares the bending with a simple beam of the web section (must lie between 1 and 2.5
times the beam). The solver itself is tested against closed formulas and the NAFEMS LE1 benchmark (`backend/tests/test_forge_fea.py`).

The elements have straight sides. Only the picture puts the points between their corners on the true surface, so that holes look round.
A value of 215 also means that this link is far stronger than it has to be; the weak places of an arm are its joints and screws. Bolts, bearings, the other links, fatigue and vibration are not calculated. Nothing was built or measured.

| Picture | What it shows |
|---|---|
| ![stress](stress.jpg) | stress on the bent part, marker at the largest value, checks of the run |
| ![mesh](mesh.jpg) | with mesh lines |
| ![mesh close](mesh_close.jpg) | closer: finer elements at the rounding between hub and web |
| ![table](table.jpg) | three meshes and the checks |

**Independent review (2026-12-28):** 4/5, passed. The reviewer's own mesh and solver input gave a largest stress 3 % lower at the same
place. Changed after it: pale edges in place of a pale solid over the colours, a marker that moves with the part and faces the viewer,
three values between the ends of the scale, and the note that the picture shows the coarsest mesh. The load is 6 % higher than at the
review because the joints now have axles.
