# Contributing

AgentWeb is at an early stage. `BUILD.md` is the authoritative project
specification and `docs/architecture.md` records design decisions.

## Ground rules

- Keep the core deterministic: no LLM or network dependency in discovery,
  extraction, generation, validation or the default security scan.
- Treat crawled content as untrusted everywhere.
- Never commit real credentials. Tests build synthetic secrets at runtime
  (see `tests/conftest.py::Secrets`) so no token-shaped literal is committed.
- Every behaviour change needs a test. Run `pytest` before opening a PR.
- If you change `agentweb/schemas/representation.py`, run `agentweb schema` and
  commit the regenerated files. A test fails if they drift.
- Document any significant decision in `docs/architecture.md` (alternatives,
  decision, rationale, security implications).

## Open project decisions

- **License:** not chosen yet. Apache-2.0 (with its explicit patent grant) and
  MIT are the usual choices for infrastructure tooling. The maintainer decides.
  Until then, outside contributions cannot be accepted under clear terms.
