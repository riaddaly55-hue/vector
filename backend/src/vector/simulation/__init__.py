"""Scientific Simulation Engine v0 (Day 14): declarative ODE initial-value simulations.

``spec`` defines the strict, versioned specification; ``ode`` runs it with SciPy's
``solve_ivp`` inside the scientific computation worker and verifies the result; ``understand``
turns simple English/Arabic requests into specifications; ``summary`` renders stored results.
Simulations are scientific computation records (operation ``science.simulate_ode``): the same
worker isolation, limits, Guardian path and persistence apply.
"""

from vector.simulation.spec import SCHEMA, SOLVERS, SimulationSpec

OPERATION = "science.simulate_ode"

__all__ = ["OPERATION", "SCHEMA", "SOLVERS", "SimulationSpec"]
