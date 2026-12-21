"""Engineering capability build (SUPERVISOR DIRECTIVE #4).

Parametric CAD (CadQuery / OpenCascade), meshing and FEA (gmsh + CalculiX), multibody dynamics
(MuJoCo), control, circuits (ngspice) and the wearable-suit engineering chain built on them.

The server process never imports the heavy libraries. Every computation runs in the forge
worker (``python -I -m vector.forge.worker``) through ``vector.forge.runner``: an isolated,
resource-limited process that runs only the fixed operations of ``vector.forge.catalog`` on
validated JSON, writes only inside its own job directory and starts only allowlisted solver
binaries. Declared output files are kept in the artifact store (``vector.forge.artifacts``).
"""
