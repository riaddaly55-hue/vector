"""The simulation operations contributed to the scientific computation catalogue.

Listed in ``vector.scientific.catalog.EXTENSIONS`` (fixed in code). The worker runs them like
any other catalogue operation: same process isolation, limits, records and verification.
"""

from __future__ import annotations

from vector.scientific.catalog import Operation
from vector.simulation.spec import SimulationSpec
from vector.simulation.structural_spec import StructuralSpec
from vector.simulation.thermal_spec import ThermalSpec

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
    # simulation domains (pure Python: no optional package)
    Operation(
        name="science.simulate_structural",
        spec=StructuralSpec,
        module="vector.simulation.structural",
        function="run",
        requires=(),
        summary="analyse a linear-elastic 2D frame or truss (bar and Euler-Bernoulli beam "
        "elements): displacements, reactions, member forces, stresses, safety factors",
    ),
    Operation(
        name="science.simulate_thermal",
        spec=ThermalSpec,
        module="vector.simulation.thermal",
        function="run",
        requires=(),
        summary="simulate steady or transient heat conduction in 1D or 2D (finite volume; "
        "temperature, heat-flux and convection boundaries, uniform heat generation)",
    ),
)
