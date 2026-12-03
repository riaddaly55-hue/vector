"""Platform kernel: configuration, events, storage, hardware profiling, capability registry.

The kernel is the lowest layer. It must never import from guardian, api, or cli
(enforced by import-linter in CI).
"""
