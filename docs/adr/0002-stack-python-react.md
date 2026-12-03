# ADR-0002: Technology stack

**Status:** Accepted (2026-12-03)

## Decision
Backend: Python 3.12 (CI also tests 3.13), uv, FastAPI, Pydantic v2, stdlib sqlite3/logging. Frontend: React 18, TypeScript 5, Vite 6, Vitest 3, pnpm 10.

## Notes
Dependencies are deliberately minimal (each costs RAM). uvicorn runs with the pure-Python `wsproto` WebSocket backend instead of `uvicorn[standard]`.
