# Running an online preview

## Option A — GitHub Codespaces (recommended, no install, free quota)
1. On GitHub open the repository → **Code** → **Codespaces** → **Create codespace on**
   your branch.
2. The dev container installs everything (`scripts/setup.sh`) and then runs
   `scripts/preview.sh` in the terminal.
3. The terminal prints `Open the HUD: https://<codespace>-8765.app.github.dev/#token=…`.
   Open that link. GitHub asks you to sign in because the forwarded port is **private**.

Security notes:
- Keep port 8765 **Private** (the default). Never switch it to Public.
- The link contains your session's API token in the URL fragment; treat it like a password.
  The data directory and token live only inside that codespace.
- The `preview` profile is observe-only: API docs disabled, approvals cannot be resolved over
  HTTP, Guardian and token authentication stay on.
- Usage counts against GitHub's free monthly Codespaces quota for personal accounts. Keep your
  Codespaces spending limit at $0 (the default) to make charges impossible, and stop the
  codespace when you finish.

## Option B — local machine
```bash
./scripts/setup.sh
```
```bash
cd backend && uv run vector serve
```

## Smoke test any running instance
```bash
VECTOR_TOKEN=$(cat ~/.local/share/vector-preview/api_token) node scripts/smoke_hud.mjs http://localhost:8765
```
(Needs Node with Playwright + Chromium.)
