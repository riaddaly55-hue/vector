"""The simulation operations contributed to the scientific computation catalogue.

Listed in ``vector.scientific.catalog.EXTENSIONS`` (fixed in code). The worker runs them like
any other catalogue operation: same process isolation, limits, records and verification.
"""

from __future__ import annotations

from vector.scientific.catalog import Operation
from vector.simulation.spec import SimulationSpec

OPERATIONS = (
    Operation(
        name="science.simulate_ode",
        spec=SimulationSpec,
        module="vector.simulation.ode",
        function="run",
        requires=("numpy", "scipy"),
        summary="simulate a system of ordinary differential equations (initial-value problem)",
        preload=("numpy", "scipy.integrate"),
    ),
)
