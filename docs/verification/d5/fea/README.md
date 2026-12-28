# Studio item F: strength of a detailed part

The upper arm of the six-axis arm (B1), with its rounded edges, bearing seats and two lightening holes, calculated with gmsh and
CalculiX and shown on the part. In the chat: "Design a six-axis arm with a 260 mm upper arm … check its strength …", then
"Large view" and "Strength".

| Minimum of the directive | Result (260 mm arm, NEMA 17 and Raspberry Pi 4 on the plate, 0.5 kg payload) |
|---|---|
| B1 link with fillets and holes | the solid of the studio's design itself; rounded edges, 1 mm rounding on every hole |
| three meshes, change below 5 % | 23,589 / 35,169 / 56,735 nodes; largest stress away from the support 1.177 / 1.192 / 1.208 MPa (1.34 % between the two finest), displacement 0.01714 / 0.01712 / 0.01711 mm (0.06 %) |
| colour map on the part | yes, stress or displacement, on the bent shape; the unloaded shape is drawn pale behind it |
| mesh lines on and off | yes: the edges of the solved elements |
| safety factor | 228 against yield of aluminium 6061-T6 (about 108 at the support itself, where a held edge raises the stress artificially) |
| marker at the largest stress | yes, with its position; on the rounding between hub and web |

Load: an upper bound beyond any pose the arm can reach. The masses of the built design (4.40 kg beyond the shoulder, drawn solid) and the
payload each at their longest distance, times 2 for motion: 28.8 N·m at the shoulder.

Checks of every run: volume of the mesh against the solid (0.67 %), support forces against the load (residual 1e-7), load path, three
meshes. No formula exists for this shape; a test compares the bending with a simple beam of the web section (must lie between 1 and 2.5
times the beam). The solver itself is tested against closed formulas and the NAFEMS LE1 benchmark (`backend/tests/test_forge_fea.py`).

The elements have straight sides. Only the picture puts the points between their corners on the true surface, so that holes look round.
Bolts, bearings, the other links, fatigue and vibration are not calculated. Nothing was built or measured.

| Picture | What it shows |
|---|---|
| ![stress](stress.jpg) | stress on the bent part, marker at the largest value, checks of the run |
| ![mesh](mesh.jpg) | with mesh lines |
| ![mesh close](mesh_close.jpg) | closer: finer elements at the rounding between hub and web |
| ![table](table.jpg) | three meshes and the checks |
