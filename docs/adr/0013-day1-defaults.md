# ADR-0013: Defaults for non-critical open questions

**Status:** Accepted (2026-12-03)

| Question | Default |
|---|---|
| UI / response language | Auto-detect from the browser, English fallback, switchable (AR/EN, RTL) |
| Gateway port | 8765 (Vite dev server 5173, proxied) |
| Data directory | `$XDG_DATA_HOME/vector` (default `~/.local/share/vector`), mode 0700 |
| Default profile | `edge-lite` |
| Agent default autonomy | L1; system L2; evolution engine fixed at L0 |
| Approval lifetime | 15 minutes, single use, bound to the exact request |
| i18n library | Small in-house dictionary for now; revisit i18next when strings exceed ~300 |
| Legacy Tinkle code | Not in repository; evaluate when provided |
| Paid services | None introduced; all CI uses GitHub's free tier |
