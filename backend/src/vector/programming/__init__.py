"""Programming Intelligence Engine v0 (Day 16).

A library that understands software projects *statically*: it reads an in-memory snapshot of
an authorized workspace (built by ``vector.tools.programming`` through the confined
``Workspace``), parses the languages it supports, maps the architecture and dependencies,
finds rule-based defects and quality issues, diagnoses supplied errors, proposes patches and
validates them against the current files. It never touches the file system, the network or a
process, and it never executes the code it reads.

Honesty rules, enforced by the schemas:
* every file carries a parse level (``fully_parsed`` / ``partially_parsed`` /
  ``textually_inspected`` / ``unsupported``);
* a diagnosis hypothesis is ``confirmed_static`` only when the current source demonstrates the
  defect, otherwise ``suspected``; nothing is ever marked reproduced (no code is run);
* a patch is a proposal bound to the sha256 of every file it touches; a changed file makes it
  ``stale``;
* a passing check never means the program is correct.
"""

from __future__ import annotations

INSPECT_PROJECT = "programming.inspect_project"
ANALYZE_CODE = "programming.analyze_code"
DIAGNOSE = "programming.diagnose"
PROPOSE_PATCH = "programming.propose_patch"
VALIDATE_PATCH = "programming.validate_patch"
VERIFY = "programming.verify"
APPLY_PATCH = "programming.apply_patch"
TOOL_IDS = (INSPECT_PROJECT, ANALYZE_CODE, DIAGNOSE, PROPOSE_PATCH, VALIDATE_PATCH, VERIFY)

NOT_EXECUTED = (
    "No code was executed: results come from static parsing and rules. A passing syntax or "
    "static check does not prove that the program is correct."
)
NOT_REPRODUCED = (
    "The defect was not reproduced: V0 runs no code. 'confirmed_static' means the current "
    "source demonstrates the defect; 'suspected' means the evidence is indirect."
)

__all__ = [
    "ANALYZE_CODE",
    "APPLY_PATCH",
    "DIAGNOSE",
    "INSPECT_PROJECT",
    "NOT_EXECUTED",
    "NOT_REPRODUCED",
    "PROPOSE_PATCH",
    "TOOL_IDS",
    "VALIDATE_PATCH",
    "VERIFY",
]
