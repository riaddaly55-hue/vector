# ADR-0030: Secrets vault with the master key in the OS keyring

**Status:** Accepted (2026-12-14). The owner chose the OS keyring for the master key. Details:
[docs/security/guardian.md](../security/guardian.md#secrets-vault).

## Context
Provider keys could only come from the environment or a plain `.env` file in the data directory.
The registry entry `guardian.secrets` asked for an encrypted vault before any real provider key is
used. The options for where the master key lives were:
- the OS keyring;
- a passphrase entered at start-up;
- a key file with owner-only permissions.

The owner chose the OS keyring.

## Decision
- A new `vector.guardian.vault` module and an optional `vault` extra (`cryptography`,
  `keyring`). The base install is unchanged.
- **Encryption:** each secret is encrypted with AES-256-GCM in `<data_dir>/secrets.vault` (file
  mode 0600, atomic writes). The associated data (`format:vault_id:name`) binds each ciphertext to
  its vault and name.
- **Master key:** 32 random bytes, stored in the OS keyring under the vault's random id.
- **Failure states:**
  - a vault file without its key is `locked`, never re-keyed;
  - with no keyring backend, the vault is `unavailable`;
  - neither state stops the gateway.
- **Precedence:** environment and `.env` first; the vault fills unset keys at start-up.
- **Who can change it:** the owner, through token-authenticated REST routes and the
  `vector secrets` CLI. Changes are audited by name; values are never returned or logged.
- **Allowed names:** limited to the existing secret settings (`SECRET_FIELDS`).

## Consequences
- Keys no longer have to sit in plain text on disk where a keyring exists (desktop Linux with
  Secret Service, macOS, Windows).
- Headless machines without a keyring keep using the environment. A passphrase or key-file
  backend could be added behind the same class later if needed.
- Not verified against a real OS keyring yet: this container has none. The tests use an
  in-memory backend.
- A secret stored while the gateway runs takes effect after a restart.
