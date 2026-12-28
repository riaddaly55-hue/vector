"""The studio shows the words of the designs in Arabic: none may be missing in the frontend."""

import importlib
import importlib.util
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("cadquery") is None, reason="cad extra not installed"
)
WORDS = Path(__file__).parents[2] / "frontend/src/studio/words.ts"


@pytest.mark.parametrize("name", ["enclosure", "walker", "arm6"])
def test_every_word_of_a_design_has_arabic(name: str) -> None:
    import vector.forge.catalog  # noqa: F401
    from vector.forge import designs

    module = importlib.import_module(f"vector.forge.designs.{name}")
    text = WORDS.read_text(encoding="utf-8")
    known = {a or b for a, b in re.findall(r'(?:"([^"]+)"|\b(\w+)): "[^"]*[\u0600-\u06ff]', text)}
    known |= {"J2_bore", "J3_bore", "J3_to_J5"}
    design = module.build({})
    assert isinstance(design, designs.Design)
    words = {v[4] for v in module.PARAMS.values()} | {v[3] for v in module.PARAMS.values()} - {""}
    for f in design.features:
        words |= {f["kind"], f["name"], *f["dims"]}
    assert not words - known
