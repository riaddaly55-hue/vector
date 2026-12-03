# ADR-0014: Local API security

**Status:** Accepted (2026-12-03)

## Decision
- Bind to loopback only; non-loopback hosts require `VECTOR_ALLOW_REMOTE=true`.
- 256-bit token generated on first run, stored 0600, compared in constant time. Delivered to the browser as a URL fragment (never sent to servers or logs) and kept in sessionStorage.
- WebSocket auth via subprotocol `token.<token>` (keeps the token out of URLs and access logs).
- Host header allow-list (DNS-rebinding defence) and Origin allow-list (cross-site defence); no CORS.
- Hardened headers incl. strict CSP and `frame-ancestors 'none'`.
