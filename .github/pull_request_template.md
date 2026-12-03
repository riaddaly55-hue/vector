## Summary
<!-- What changed and why. Link the roadmap day/phase and capability ids. -->

## Capability maturity
<!-- Which entries in backend/src/vector/config/capabilities.yaml changed, and to what level? -->

## Verification
- [ ] `uv run ruff check`, `mypy`, `lint-imports`, `pytest` pass (backend)
- [ ] `pnpm typecheck`, `pnpm test`, `pnpm build` pass (frontend)
- [ ] Manually verified (describe):

## Security
- [ ] No secrets, tokens or personal data added
- [ ] Every new side-effecting operation goes through `Guardian.execute`
- [ ] Guardian protections not weakened (or change approved by owner)
