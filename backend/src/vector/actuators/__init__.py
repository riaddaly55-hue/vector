"""Actuators and machine elements (Directive #6 M3): pure models, standard library only.

* ``motor``  — brushed and brushless DC motors: curves, efficiency, heating
* ``gears``  — ISO 6336 and AGMA 2001 rating; planetary, cycloidal and strain-wave reducers
* ``linear`` — ball screws, lead screws, belts, series-elastic actuators
* ``mech``   — shafts, keys, couplings, bearings, cables, flexible joints, bellows
* ``servo``  — a motion profile on a motor and gearbox: torque, speed, heat, margins

Calculations for sizing, not certified ratings. Every assumed factor is returned with the result.
"""
