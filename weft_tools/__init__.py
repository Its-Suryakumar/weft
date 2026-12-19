"""WEFT: structured, provenance-aware website representations for AI agents."""

__version__ = "0.1.0.dev0"

#: Version of the WEFT representation format this build emits.
SPEC_VERSION = "0.1"

from weft_tools.sdk import Weft  # noqa: E402

__all__ = ["Weft", "SPEC_VERSION", "__version__"]
