#!/usr/bin/env bash
# Optional: the offline renderer (Blender Cycles, CPU) for VECTOR's studio renders.
# bpy is published on PyPI only for Python 3.13, so it gets its own virtual environment, outside
# the backend's Python 3.12 environment. About 1 GB on disk. Non-destructive and re-runnable.
set -euo pipefail
DEST="${VECTOR_BLENDER_DIR:-$HOME/.local/share/vector/blender}"
BPY_VERSION="${VECTOR_BPY_VERSION:-5.3.1}"
command -v uv >/dev/null 2>&1 || { echo "uv not found (see scripts/setup.sh)"; exit 1; }
if [ ! -x "$DEST/bin/python" ]; then
  echo "==> Creating the Blender Python 3.13 environment in $DEST"
  uv venv --python 3.13 "$DEST"
fi
echo "==> Installing bpy $BPY_VERSION (large download)"
uv pip install --python "$DEST/bin/python" "bpy==$BPY_VERSION"
"$DEST/bin/python" -c "import bpy; print('Blender', bpy.app.version_string, 'ready')"
command -v ffmpeg >/dev/null 2>&1 || echo "Note: install ffmpeg (sudo apt install ffmpeg) for turntable MP4s."
