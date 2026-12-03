# Running an online preview

## Option A — GitHub Codespaces (recommended, no install, free quota)
1. On GitHub open the repository → **Code** → **Codespaces** → **Create codespace on**
   your branch.
2. The dev container installs everything (`scripts/setup.sh`) and then runs
   `scripts/preview.sh` in the terminal.
3. The terminal prints `Open the HUD: https://<codespace>-8765.app.github.dev/#token=…`.
   Open that link. GitHub asks you to sign in because the forwarded port is **private**.
4. Existing codespace: run `git pull`, then `./scripts/preview.sh` again. It rebuilds the HUD
   whenever the checked-out commit changed since the last build.

### What to look at
- **Dashboard** at any window size. The 1600×900 design scales uniformly and is letter-boxed on other aspect ratios.
- **The 13 design-sheet screens** open from the controls the design implies:

  | Control | Screen |
  |---|---|
  | Click the Energy Core | Core states |
  | Rail and dock items | Research, Agents, Tools → Device Control, Projects → Task Planner, Memory; rail brain → Models |
  | Top-bar icons | Agents, 3D Explanation, Proactive (bell), Settings |
  | Panel `•••` menus | Activity → Performance, Intelligence → Models; System, Modules, Tasks → detail drawers |
  | Agents → Vision | Perception |
  | Settings → Integrations | Cross-Platform |

- **Arabic**: Settings → General → language. The whole layout mirrors; the orb does not.
- The preview shows **real data**: live CPU and memory, your Guardian approvals or the empty Tasks
  state, real capability maturity. Features that are not built are disabled and marked "Planned".
  The reference's illustrative numbers appear only in visual-QA captures, which use an isolated test
  fixture that is not part of the app.

- **Conversation** is off in the preview profile: the command bar stays disabled and says so.
  To try it in your private codespace, start the preview with
  `VECTOR_CHAT_ENABLED=true ./scripts/preview.sh`. A codespace has no AI model, so every
  message ends with the honest "No AI model is configured" notice and the Energy Core turns to
  alert. That notice is the correct result. Streaming with a model is shown by the local browser
  e2e ([docs/hud-conversation.md](hud-conversation.md#tests)), which uses a mock server.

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

## Visual QA (optional, in the codespace or locally)
Needs Playwright with Chromium (`npx playwright install --with-deps chromium`) and Python 3 with
Pillow and numpy. Captures run against the production build in headless Chromium; the commands and
the current results are in [`docs/design/hud-fidelity.md`](design/hud-fidelity.md#reproducing-the-qa).
```bash
node scripts/visual_qa/canonical.cjs /tmp/dash.png --lang ar
```

## Smoke test any running instance
```bash
VECTOR_TOKEN=$(cat ~/.local/share/vector-preview/api_token) node scripts/smoke_hud.mjs http://localhost:8765
```
(Needs Node with Playwright + Chromium.)
