# Roadmap & progress

Target: **V.E.C.T.O.R. Alpha 1.0** in 20 working days. Full 20-phase roadmap: architecture doc §12–14.

| Day | Focus | Status |
|---|---|---|
| 1 | Foundation: repo, docs/ADRs, config, kernel, Guardian v0, gateway, HUD shell, CI | ✅ Done (pending CI run + on-device check) |
| 2 | Persistence: SQLAlchemy/Alembic, core schema, op-log hook | ⏳ Next |
| 3 | Provider adapters (Anthropic, Ollama, OpenAI-compatible) + usage capture | |
| 4 | Secrets vault + Model Router v0 (registry, routing, fallback, budget caps) | |
| 5 | Core v0: input understanding, context manager, streaming chat over WS | |
| 6 | HUD: command bar live, conversation stream, Energy Core state wiring | |
| 7 | Energy Core WebGL renderer with quality tiers | |
| 8 | Memory v0 (short/long/project), extraction, inspect/delete | |
| 9 | Hybrid retrieval (FTS5 + sqlite-vec + ONNX multilingual embeddings) | |
| 10 | Tool registry + scoped file tools + web tools (Guardian-gated, taint) | |
| 11 | Compute sandbox + scientific computing tool (SymPy/NumPy/SciPy, units) | |
| 12 | Planning engine (plan DAG) + execution with approvals | |
| 13 | Verification engine + epistemic status labels | |
| 14 | Agent runtime + Coordinator/Research/Mathematics agents + task board | |
| 15 | Research engine v0 (arXiv, OpenAlex, Semantic Scholar, citations) | |
| 16 | Job queue + worker, resumable research jobs | |
| 17 | Knowledge graph v0 + HUD graph panel | |
| 18 | Additional agents (Scientific, Data Analysis, Verification) | |
| 19 | Hardening: evals (golden tasks), security tests, RAM/FPS profiling | |
| 20 | Alpha 1.0 review, docs, demo scenario | |

The order was tightened from the assessment's plan because Day 1 delivered Guardian v0 and the
gateway early; all long-term phases (simulation, Earth twin, engineering, programming, discovery,
evolution, voice, integrations, cross-platform) remain in the roadmap unchanged.
