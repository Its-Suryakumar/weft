"""AgentWeb: structured, provenance-aware website representations for AI agents."""

__version__ = "0.1.0.dev0"

#: Version of the AgentWeb representation format this build emits.
SPEC_VERSION = "0.1"

from agentweb.sdk import AgentWeb  # noqa: E402

__all__ = ["AgentWeb", "SPEC_VERSION", "__version__"]
