# Contributing

WEFT is at an early stage. The [format specification](specification/weft-0.1.md)
and `docs/architecture.md` (design decisions) are the reference documents.
`BUILD.md`, cited in some docs and code comments, was the original internal
specification; it is not published.

## Ground rules

- Keep the core rule-based: no LLM or network dependency in discovery,
  extraction, generation, validation or the default security scan.
- Treat crawled content as untrusted everywhere.
- Never commit real credentials. Tests build synthetic secrets at runtime
  (see `tests/conftest.py::Secrets`) so no token-shaped literal is committed.
- Every behaviour change needs a test. Run `pytest` before opening a PR.
- If you change `weft/schemas/representation.py`, run `weft-tools schema` and
  commit the regenerated files. A test fails if they drift.
- Document any significant decision in `docs/architecture.md` (alternatives,
  decision, rationale, security implications).

## License

WEFT is licensed under the [Apache License, Version 2.0](LICENSE). Under
section 5 of that licence, any contribution you submit for inclusion is
licensed under the same terms, unless you explicitly state otherwise.
