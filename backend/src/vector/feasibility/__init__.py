"""Fiction-to-feasibility analyzer (Directive #6, M9): THINK BEYOND THE KNOWN.

A concept from fiction or speculation is taken apart into its physical principles and checked
against numbers: energy, power, mass, thrust, heat, materials, the nearest real technology,
research gaps, alternatives and references. Every value carries an evidence label (computed,
reference data, assumed, input). Deterministic and pure: no network, no model calls.
"""

from vector.feasibility.analyze import CATEGORIES, CLASSES, analyze, classify_ratio

__all__ = ["CATEGORIES", "CLASSES", "analyze", "classify_ratio"]
