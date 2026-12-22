# Pillow CVE-2026-137940 — temporary audit ignore

- **Added:** 2026-12-22 (owner decision via supervisor). **Review by:** 2027-01-05.
- **Status:** pillow 13.0.0 is the newest release on PyPI; no fixed version exists yet.
  `pip-audit` in CI ignores this one advisory (`--ignore-vuln CVE-2026-137940`).
- **Action:** a weekly check looks for a fixed Pillow release; when one exists, upgrade
  (`uv lock --upgrade-package pillow`), remove the ignore from `.github/workflows/ci.yml`
  and delete this note.

## Where VECTOR uses Pillow

| Path | Use | Untrusted images? |
|---|---|---|
| backend runtime (`backend/src`) | never imported; only a name mapping in `programming/project.py` (import name → package name) | no |
| `matplotlib` (transitive) | pulled in by `python-control` and `vtk` (via `cadquery`), forge extra only; VECTOR does not call matplotlib's image readers | no |
| `scripts/visual_qa/*.py` | dev-only screenshot comparison of VECTOR's own captures and the committed reference images | no (local, trusted files) |
| Earth twin terrain tiles (`earth/png.py`) | downloaded PNG tiles are decoded by VECTOR's own bounded stdlib (`zlib`) decoder, not Pillow | not through Pillow |
| research document upload (`api/research.py`) | uploaded documents are read for text (PDF/text); page images are not extracted or decoded | not through Pillow |
| camera / perception | frames are processed in the browser (MediaPipe, Tesseract.js); the backend receives structured observations, not image files | no |

Conclusion: no path decodes an image from an untrusted source with Pillow, so the exposure
until a fix is released is low. The ignore stays temporary.
