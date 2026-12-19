"""robots.txt handling following RFC 9309 status-code semantics."""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.robotparser import RobotFileParser


@dataclass
class RobotsPolicy:
    """Wraps :class:`urllib.robotparser.RobotFileParser` with RFC 9309 fallbacks.

    - 2xx: rules are parsed and applied
    - 4xx ("unavailable"): crawling is allowed
    - 5xx or network failure ("unreachable"): crawling is fully disallowed
    """

    user_agent: str
    status: str  # "parsed" | "unavailable" | "unreachable" | "ignored"
    _parser: RobotFileParser | None = None
    sitemaps: list[str] = field(default_factory=list)

    @classmethod
    def from_response(cls, user_agent: str, status_code: int | None, text: str | None) -> RobotsPolicy:
        if status_code is None or status_code >= 500:
            return cls(user_agent=user_agent, status="unreachable")
        if 400 <= status_code < 500:
            return cls(user_agent=user_agent, status="unavailable")
        parser = RobotFileParser()
        parser.parse((text or "").splitlines())
        return cls(user_agent=user_agent, status="parsed", _parser=parser, sitemaps=list(parser.site_maps() or []))

    @classmethod
    def ignored(cls, user_agent: str) -> RobotsPolicy:
        return cls(user_agent=user_agent, status="ignored")

    def can_fetch(self, url: str) -> bool:
        if self.status in ("unavailable", "ignored"):
            return True
        if self.status == "unreachable" or self._parser is None:
            return False
        return self._parser.can_fetch(self.user_agent, url)

    def crawl_delay(self) -> float | None:
        if self._parser is None:
            return None
        delay = self._parser.crawl_delay(self.user_agent)
        return float(delay) if delay is not None else None
