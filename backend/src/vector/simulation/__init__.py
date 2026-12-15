"""Scientific Simulation Engine v0 (Day 14): declarative ODE initial-value simulations.

``spec`` defines the strict, versioned specification; ``ode`` runs it with SciPy's
``solve_ivp`` inside the scientific computation worker and verifies the result; ``understand``
turns simple English/Arabic requests into specifications; ``summary`` renders stored results.
Simulations are scientific computation records (operation ``science.simulate_ode``): the same
worker isolation, limits, Guardian path and persistence apply.

Simulation domains (pure Python, no optional package): ``structural`` (2D frame/truss finite
elements, ``science.simulate_structural``) and ``thermal`` (1D/2D heat conduction,
``science.simulate_thermal``), specified in ``structural_spec`` / ``thermal_spec`` and
summarised by ``domain_summary``.
"""

from vector.simulation.spec import SCHEMA, SOLVERS, SimulationSpec

OPERATION = "science.simulate_ode"
STRUCTURAL = "science.simulate_structural"
THERMAL = "science.simulate_thermal"
DOMAIN_OPERATIONS = (STRUCTURAL, THERMAL)

__all__ = [
    "DOMAIN_OPERATIONS",
    "OPERATION",
    "SCHEMA",
    "SOLVERS",
    "STRUCTURAL",
    "THERMAL",
    "SimulationSpec",
]
