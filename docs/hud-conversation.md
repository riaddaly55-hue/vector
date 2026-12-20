# HUD conversation (Day 6)

The HUD command bar and a conversation drawer talk to the Core over the authenticated
`vector.chat.v1` WebSocket ([docs/core.md](core.md#websocket-protocol-vectorchatv1)). Status:
**tested offline**: unit tests, plus a real gateway driven by a real browser, with a mock model
server used only by the tests. No real model has answered through the HUD yet.

## Architecture

```
Command bar (Shell) ──send──▶ ChatStore (frontend/src/chat/store.ts) ◀──useSyncExternalStore── ConversationDrawer
                                │  one WebSocket /api/v1/chat           │  REST: /conversations, /messages,
                                │  (token as subprotocol)               │        /core/tasks, /projects
                                ▼                                       ▼
                        Gateway → CoreEngine → Router → Guardian-checked ModelClient → adapter
Energy Core + Intelligence panel ◀── chatCoreState(state) (frontend/src/chat/energy.ts)
```

- **One store, one socket.** `ChatStore` owns the WebSocket, the live requests and the
  conversation/task records read from the database. Components subscribe to small slices,
  so the dashboard (Shell) re-renders only when the Energy Core state or the connection state
  changes, never per token.
- **Tokens are batched.** `chat.delta` text is buffered and committed at most once per
  animation frame, however many tokens arrive.
- **The database is the source of truth.** When a request ends, the conversation is re-read over
  REST. The live copy is dropped only once the stored messages contain that request, so the
  screen ends on what was actually saved.
- **Opening the conversation.** Enter in the command bar sends the text and opens the drawer;
  Enter on an empty bar opens it. The drawer reuses the existing drawer component and design
  tokens. The dashboard layout is unchanged; canonical captures before and after Day 6 differ by
  0 pixels in English and by 6 pixels in Arabic, the same as two captures of the old build.

## What the user sees

| Item | Source |
|---|---|
| Lifecycle line (Waiting for the core › Received › Understanding › Loading context › Selecting a model › Executing › Generating response › Verifying › Completed / Failed / Blocked / Cancelled / Waiting for clarification) | Exactly the `task.state` events received, in order. "Waiting" means sent, with no event yet. "Generating response" means executing and at least one token arrived. No timers. |
| Streaming answer | `chat.delta`, labelled "Model answer · provider/model" from `task.route` |
| Integrity checks | `chat.complete` verification, always shown with "Integrity only — not a check of correctness" |
| Notices | Rule-generated messages (role `system`) labelled "V.E.C.T.O.R. notice — not a model answer"; never styled as a model answer |
| Status tags | Stored message metadata: Incomplete, Cancelled — partial, Failed integrity checks |
| History, selection, projects | `/conversations`, `/projects`; a new conversation can be linked to a project |

Text renders as plain text with `dir="auto"`, so Arabic, English and mixed messages each take
their own direction in either UI language.

## Energy Core mapping

| Core lifecycle (from the backend) | Energy Core |
|---|---|
| sent (waiting), received, understanding, context_loading | thinking |
| model_selection, executing before the first token, reasoning, verifying | processing |
| executing with tokens arriving | responding |
| blocked, failed, incomplete; lost connection while running; authentication failure | alert |
| nothing running (completed, cancelled, clarification) | idle |

`listening` (voice) and `executing` (authorised tool runs) have no backend source yet and are never
shown. An alert stays until the user sends again or closes the conversation (it has been seen).
Gateway offline (`status` polling fails) still shows `error`, as before.

## Errors

| Situation | Detection | Shown as |
|---|---|---|
| No model configured | `error.cause = no_model_configured` (every candidate's provider is not configured) | Notice + "No AI model is configured, so no answer was generated." |
| No eligible model | `no_eligible_model` (privacy, capability, size…) | Notice + cause line |
| Budget exhausted | `budget_exhausted` (only budget rules failed, or a reservation was refused) | Notice + cause line |
| Provider unavailable | `provider_unavailable` (provider marked down, or every attempt failed to connect) | Notice + cause line |
| Guardian refusal | `guardian_refused` | Notice + cause line |
| Timeout | `timeout`; the partial answer is stored as incomplete | Notice + tag |
| Incomplete stream | `chat.incomplete` / `stream_incomplete` | Partial text tagged Incomplete + cause line |
| Authentication failure | Handshake fails and `/system/status` returns 401 | Connection line + alert; the bar is disabled |
| Network interruption | Socket closes while a request runs | "Connection interrupted — reconnecting…", alert; on reconnect the same `request_id` is sent again and the server replays the stored outcome |
| Chat disabled (preview) | `chat_enabled: false` in `/system/status` | Command bar disabled with an explanation |

The backend adds `error.cause` to every failure. It is derived from the Router's recorded
rejection codes and attempts (`vector/core/failures.py`), never from English text.

## Duplicates, reconnect and reload

- `request_id` is generated once per submission. Only one request may run per conversation: the
  Send button and Enter are disabled while one runs, and the store rejects a second submission.
- On reconnect, requests that lost their stream are sent again with the same `request_id`. If
  the server is still finishing or cancelling the original, the replay waits for its terminal state
  (bounded by the task timeout) and then reports it (`chat.duplicate`). Nothing runs twice.
- Closing the socket (including a page reload) cancels requests still running on that connection;
  the cancellation and any partial text are stored. After reload, the last open conversation
  (`localStorage`) is read back from the database. A task found still running on the server, for
  example from another tab, is followed by re-sending its `request_id`.

## Security

- The token stays in `sessionStorage` and travels only as a WebSocket subprotocol and an
  `Authorization` header. The browser e2e checks that it never appears in a WebSocket URL and
  that it is scrubbed from the address bar.
- Clients cannot send a role, so they cannot forge assistant messages (`extra="forbid"`).
- Guardian authorises every model call. The HUD has no path around the Router.
- The observe-only preview profile keeps chat off. The owner's codespace runs the `try` profile
  instead (`scripts/try.sh`): chat on, planning and answers by the Gemini free tier when the
  `GEMINI_API_KEY` Codespaces secret is set, Guardian and token authentication on. Without the
  secret it shows the honest "no model configured" notice. See [preview.md](preview.md).

## Tests

- `frontend/src/test/chat.test.tsx` (26 tests):
  - store: subprotocol auth, queued sends, one commit per frame for 5 tokens, lifecycle phases,
    adoption of a new conversation, REST read-back;
  - Arabic text, duplicate prevention, reconnect with idempotent replay, incomplete streams;
  - no model, budget, Guardian, provider down, timeout, cancel;
  - a bad token versus a disabled profile, reload restore and re-attach, concurrent conversations;
  - the Energy Core mapping table;
  - the HUD itself: command bar → drawer → lifecycle → streamed Arabic → stored answer, the
    no-provider notice and alert, the preview bar staying disabled, reload restore.
- `backend/tests/test_core.py` and `test_chat_ws.py`: failure causes, replay waits for the real
  outcome, `chat_enabled` in status, all over real sockets.
- `scripts/e2e/chat_stack.py` + `scripts/e2e/chat_e2e.cjs`: a real gateway serving the built HUD,
  a mock Ollama-compatible server (test data only) and headless Chromium. Run locally, not in CI:
  - with the mock model, 22 checks (earlier reports said 23; the script has always printed 22): Arabic message → full lifecycle → incremental rendering
    (5–6 partial renders) → Energy Core thinking → responding → idle → verification shown; the
    busy second submission is blocked; cancel stores a partial; a dropped stream is marked
    incomplete; reload restores all messages; a second conversation; switching back;
  - with no provider, 10 checks: honest notice, no model answer, Energy Core alert, token never in a
    URL, (Day 7) a reasoning-type request that shows only the rule structure with no invented
    analysis, and (Day 8) a plan request that shows a rules-template plan, says nothing was
    executed, is not labelled as model output, and is stored as reviewable.

  ```bash
  cd frontend && pnpm build
  ```
  ```bash
  cd backend && uv run python ../scripts/e2e/chat_stack.py --mode mock --port 8791 --data-dir /tmp/vx-e2e --url-file /tmp/vx-e2e.url
  ```
  ```bash
  node scripts/e2e/chat_e2e.cjs /tmp/vx-e2e.url mock
  ```

## Performance

- The dashboard does not re-render per token: the Shell subscribes only to the derived Energy
  Core state and the connection state, and tokens are committed once per frame.
- Measured in this container's headless Chromium (software WebGL, no GPU): with the default
  tier, an Energy Core frame takes up to ~500 ms. The main thread is then busy, so socket events
  are handled in bursts (tokens 120 ms apart on the wire arrived in groups ~300 ms apart). With
  the `static` tier, tokens render individually. The gateway itself delivered the lifecycle in
  ~5 ms and tokens at the model's pace (measured with a raw socket client). **Not measured on
  the Chromebook.** Whether its GPU keeps up is the Day 7 renderer measurement.

## Limitations

- No real model has been used; streamed text in tests is canned mock data.
- Frontend line coverage is not measured (no coverage tool is installed; not added to avoid a
  dependency). The browser e2e is run locally and is not part of CI.
- The drawer lists the 100 most recent conversations and has no search, rename or delete
  (deleting needs admin actions).
- A dropped connection cancels the request on the server (Day 5 behaviour); it is not resumed.
- Voice input stays disabled (no backend).
