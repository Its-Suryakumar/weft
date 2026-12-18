from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "examples"))

from sitekit import Site  # noqa: E402

from agentweb import AgentWeb  # noqa: E402
from agentweb.config import AgentWebConfig  # noqa: E402


def make_config(base: str, **overrides) -> AgentWebConfig:
    data = {"site": {"url": base}, "crawl": {"requests_per_second": 20}}
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(data.get(key), dict):
            data[key] = {**data[key], **value}
        else:
            data[key] = value
    return AgentWebConfig.model_validate(data)


class Secrets:
    """Synthetic credentials assembled at runtime so no token-shaped literal is committed."""

    aws_key_id = "AK" + "IA" + "Q7XM2PLR9TZK4WNB"
    github_token = "gh" + "p_" + "aB3dE5gH7jK9mN1pQ3sT5vX7zA9cE1gI3kM5"
    stripe_key = "sk" + "_live_" + "4eC39HqLyjWDarjtT1zdp7dc"
    private_key_header = "-----BEGIN " + "RSA PRIVATE KEY-----"
    db_url = "postgres" + "://admin:" + "s3cr3tP4ss" + "@db.internal.example.com:5432/app"
    jwt = "ey" + "JhbGciOiJIUzI1NiJ9." + "eyJzdWIiOiIxMjM0NTY3ODkwIn0." + "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
    card = "4111 1111 1111 1111"


@pytest.fixture
def secrets() -> type[Secrets]:
    return Secrets


@pytest.fixture
def site() -> Site:
    return Site()


@pytest.fixture
def build_site(tmp_path: Path):
    """Build the fixture site into tmp_path; returns (AgentWeb, Site)."""

    def _build(site: Site | None = None, **overrides) -> tuple[AgentWeb, Site]:
        site = site or Site()
        aw = AgentWeb(config=make_config(site.base, **overrides), base_dir=tmp_path, client=site.client())
        aw.build()
        return aw, site

    return _build
