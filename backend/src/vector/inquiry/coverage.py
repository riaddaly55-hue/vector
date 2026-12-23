"""The fields of science and engineering, and what VECTOR has for each: honest, not a promise."""

from __future__ import annotations

from typing import Any

#: field: (level, tools or families, what is missing)
#: level: models = own calculations; partly = some of the field; reading = literature only
_ANY = "any model written as equations (lab.model, lab.study)"
FIELDS: dict[str, tuple[str, list[str], str]] = {
    "physics": ("models", ["lab.model", "science.simulate_ode", "forge.multibody"],
                "quantum mechanics and field theory only as far as equations you give"),
    "mathematics": ("models", ["math.solve", "math.integrate", "science.numerical",
                    "testlab.compare"], "no proofs"),
    "chemistry": ("partly", ["lab.model", "testlab.ageing"],
                  "reaction speeds from given constants; no molecules, no reaction prediction"),
    "biology": ("partly", ["lab.model", "forge.body"],
                "populations and body sizes; no cells, no genetics"),
    "materials science": ("models", ["testlab.tensile", "testlab.relax", "forge.materials",
                          "protect.laminate"], "no phase diagrams, no atoms"),
    "mechanical engineering": ("models", ["actuator.gear_pair", "actuator.shaft",
                               "actuator.bearing", "forge.design"], "no casting or forging"),
    "electrical engineering": ("partly", ["light.driver", "protect.spacing", "actuator.motor"],
                               "no mains grids, no circuit simulator for any circuit"),
    "electronics": ("partly", ["sensor.diagnostics", "sensor.budget", "light.driver"],
                    "no board layout"),
    "computer science": ("partly", ["programming.analyze_code"],
                         "analysis of programs, not new theory"),
    "aerospace engineering": ("models", ["flight.design", "flight.simulate", "flight.vtol",
                              "flight.propeller"], "no supersonic flow, no wind-tunnel data"),
    "robotics": ("models", ["robot.plan", "robot.cell", "robot.kinematics"], "no real robot yet"),
    "energy engineering": ("partly", ["flight.brayton", "protect.wall", "light.lamp"],
                           "no power stations, no batteries beyond energy and sag"),
    "chemical engineering": ("partly", ["testlab.process", "testlab.dry_spin"],
                             "polymers and drying; no columns or reactors beyond equations"),
    "optical engineering": ("models", ["headset.optics", "light.diffuser", "sensor.camera"],
                            "rays only: no waveguides, no lasers"),
    "telecommunications": ("partly", ["headset.radio", "headset.microphones"],
                           "links and arrays; no networks"),
    "control engineering": ("partly", ["lab.model", "sensor.filter", "flight.simulate"],
                            "controller design only inside the flight models"),
    "thermodynamics": ("partly", ["flight.brayton", "flight.turbojet"], "air as an ideal gas"),
    "fluid mechanics": ("partly", ["testlab.process", "flight.propeller", "lab.model"],
                        "no flow around any body (CFD)"),
    "structural engineering": ("models", ["forge.fea", "forge.optimize",
                               "science.simulate_structural"],
                               "linear elastic; no large bending, no concrete"),
    "automotive engineering": ("partly", ["actuator.motor", "actuator.planetary", "protect.crush"],
                               "parts, not whole vehicles"),
    "biomedical engineering": ("partly", ["forge.body", "headset.fit", "protect.cushion"],
                               "no medical advice, no diagnosis"),
    "earth and climate": ("models", ["earth.energy_balance", "earth.station_trend"],
                          "no weather or climate model of its own"),
    "military and defence technology": ("reading", ["research"],
                                        "literature and history only; no design or effect models"),
    "history of weapons": ("reading", ["research"], "literature and history only"),
    "ballistics": ("reading", ["research"],
                   "academic reading only; no design tools"),
}  # fmt: skip


def table(benchmarks: list[Any], known: set[str]) -> list[dict[str, Any]]:
    """One row for each field; a tool that is not installed is not listed."""
    out = []
    for name, (level, tools, lack) in FIELDS.items():
        held = [t for t in tools if t in known]
        cases = [c for c in benchmarks if c.field == name]
        out.append({
            "field": name, "level": level, "tools": held, "missing": lack,
            "also": _ANY if level != "reading" else "",
            "benchmarks": len(cases), "measured": sum(c.basis == "measurement" for c in cases),
        })  # fmt: skip
    return out
