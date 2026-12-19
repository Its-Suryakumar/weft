"""Typed access to BeautifulSoup attributes.

BeautifulSoup returns ``str`` for most attributes but a list for multi-valued
ones (``class``, ``rel``, ...). Code that assumes one shape breaks silently on
the other, so all attribute reads go through these helpers.
"""

from __future__ import annotations

from typing import Any


def attr_str(tag: Any, name: str, default: str = "") -> str:
    """Attribute as one string (multi-valued attributes joined with spaces)."""
    if tag is None:
        return default
    value = tag.get(name)
    if value is None:
        return default
    if isinstance(value, list | tuple):
        return " ".join(str(v) for v in value)
    return str(value)


def attr_list(tag: Any, name: str) -> list[str]:
    """Attribute as a list of whitespace-separated tokens (e.g. ``rel``, ``class``)."""
    if tag is None:
        return []
    value = tag.get(name)
    if value is None:
        return []
    if isinstance(value, list | tuple):
        return [str(v) for v in value]
    return str(value).split()
