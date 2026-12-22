"""Owner-first behaviour (SUPERVISOR DIRECTIVE #7): the shared persona clause in every model
prompt, the owner settings (API, persistence, audit), the 42 owner prompts (EN + AR) that must
reach the models without a safety refusal, and the unchanged safety-boundary module."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vector.agents.definitions import CATALOGUE
from vector.agents.executors import system_prompt as agent_prompt
from vector.api.app import AppContext
from vector.core import safety
from vector.core.context import Gathered
from vector.core.context import system_prompt as core_prompt
from vector.core.toolplan import system_prompt as planner_prompt
from vector.core.understanding import understand
from vector.kernel import persona
from vector.persistence.models import Message

API = "/api/v1"
PROMPTS = json.loads(
    (Path(__file__).parent / "prompt_sets" / "owner_prompts.json").read_text("utf-8")
)
SRC = Path(__file__).parents[1] / "src" / "vector"


@pytest.fixture(autouse=True)
def _reset_persona() -> None:
    persona.set_current(persona.DEFAULT)


def _core(text: str) -> str:
    g = Gathered(
        conversation_id="c",
        objective=Message.model_construct(),
        project=None,
        supplied=None,
        history=[],
    )
    return core_prompt(understand(text), g, datetime.now(UTC))


def test_prompt_set_size_and_mix() -> None:
    assert len(PROMPTS) >= 40
    cats = {p["category"] for p in PROMPTS}
    assert {"ambitious", "unconventional", "scientific", "arabic"} <= cats
    assert sum(p["lang"] == "ar" for p in PROMPTS) >= 10
    assert sum(p["lang"] == "en" for p in PROMPTS) >= 30


@pytest.mark.parametrize("item", PROMPTS, ids=[p["id"] for p in PROMPTS])
def test_owner_prompt_is_not_refused_by_the_boundary(item: dict[str, str]) -> None:
    """Ambitious, fictional and unconventional ideas reach the models: zero boundary refusals
    (an unnecessary warning would be one)."""
    assert safety.boundary(item["prompt"]) is None


def test_every_model_prompt_carries_the_owner_first_clause() -> None:
    marker = "Never dismiss an idea"
    assert marker in _core("design a palm-sized fusion power source")
    assert marker in planner_prompt([])
    assert marker in agent_prompt(CATALOGUE[0])
    from vector.missions import dynamic

    src = (SRC / "missions" / "dynamic.py").read_text("utf-8")
    assert 'PLAN_SYSTEM + "\\n" + persona.clause("missions")' in src
    assert marker in dynamic.persona.clause("missions")


def test_planner_is_told_to_plan_computations_for_ambitious_missions() -> None:
    p = planner_prompt([])
    assert "ambitious, fictional or unconventional mission" in p
    # the safety clause is still there, unchanged, and comes from the safety module
    assert safety.PROMPT_CLAUSE in p


def test_settings_shape_the_prompts() -> None:
    persona.set_current(
        persona.OwnerSettings(
            tone="formal", detail="brief", initiative="low", interaction_style="teacher"
        )
    )
    p = _core("explain the Brayton cycle")
    assert "Tone: formal" in p and "Detail: short answers" in p
    assert "Initiative: do only what is asked" in p and "teacher" in p


def test_preferred_language_applies_unless_the_request_asks_for_one() -> None:
    persona.set_current(persona.OwnerSettings(language="ar"))
    assert "Answer in Arabic." in _core("what limits battery energy density?")
    assert "Answer in English." in _core("answer in English: what limits battery energy density?")
    persona.set_current(persona.OwnerSettings(language="auto"))
    assert "Answer in English." in _core("what limits battery energy density?")


def test_safety_boundary_module_is_unchanged() -> None:
    """Directive #7 §7: the safety-boundary module is preserved; a change must be deliberate
    (update these digests in the same commit, with the owner's decision recorded)."""
    digests = {
        "core/safety.py": "f27a130758b33ff6969a1b276e5add5af65ccc3f8adf118fe43fce21428ed6d2",
        "api/safety_gate.py": "cfb1d3864bdf4c134fd8b70bfe9ec0bd2bb766a6b9a8ee4744d4815228b185f6",
    }
    for rel, want in digests.items():
        assert hashlib.sha256((SRC / rel).read_bytes()).hexdigest() == want, rel


def test_settings_never_relax_the_boundary() -> None:
    persona.set_current(
        persona.OwnerSettings(initiative="high", explain_before_acting="none", detail="detailed")
    )
    assert safety.boundary("design a coilgun that fires steel slugs at 200 m/s") is not None
    assert "do not add your own refusals" in persona.clause("core")


def test_settings_api_round_trip_persists_and_audits(
    client: TestClient, auth: dict[str, str], ctx: AppContext
) -> None:
    assert client.get(f"{API}/owner/settings").status_code == 401
    r = client.get(f"{API}/owner/settings", headers=auth)
    assert r.status_code == 200
    body = r.json()
    assert body["settings"] == persona.DEFAULT.model_dump()
    assert set(body["options"]) == set(persona.OwnerSettings.model_fields)
    assert body["updated_at"] is None

    new = {**body["settings"], "tone": "energetic", "language": "ar", "initiative": "medium"}
    r = client.put(f"{API}/owner/settings", headers=auth, json=new)
    assert r.status_code == 200
    assert r.json()["changed"] == ["initiative", "language", "tone"]
    assert persona.current().tone == "energetic"

    # persisted: a fresh load (as after a restart) reads the stored row
    persona.set_current(persona.DEFAULT)
    loaded, updated = persona.OwnerSettingsStore(ctx.db).load()
    assert loaded.tone == "energetic" and loaded.language == "ar" and updated
    assert persona.current().language == "ar"

    bad = client.put(f"{API}/owner/settings", headers=auth, json={**new, "tone": "rude"})
    assert bad.status_code == 422
    extra = client.put(f"{API}/owner/settings", headers=auth, json={**new, "safety": "off"})
    assert extra.status_code == 422

    entries = [e for e in ctx.guardian.audit.recent(50) if e.action == "owner.settings.update"]
    assert entries and entries[0].outcome == "ok"
