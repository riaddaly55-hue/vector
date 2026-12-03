# ADR-0012: First AI provider adapters

**Status:** Accepted (2026-12-03)

## Decision
Implement Anthropic, Ollama (local) and an OpenAI-compatible adapter first; others are added through the model registry. Model names and prices live in data, never in code. Paid usage requires a configured API key and is capped by the router (default $30/month, $2/day).
