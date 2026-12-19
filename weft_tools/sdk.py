"""Python SDK: a thin, explicit facade over the pipeline stages."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import httpx

from weft_tools.config import CrawlConfig, SiteConfig, WeftConfig, load_config

if TYPE_CHECKING:
    from weft_tools.discovery.crawler import CrawlResult
    from weft_tools.generation.builder import BuildResult
    from weft_tools.publishing.publisher import PublishResult
    from weft_tools.security.engine import SecurityReport
    from weft_tools.validation.validator import ValidationReport


class Weft:
    """Run the WEFT pipeline from Python.

    >>> site = Weft(url="https://example.com")          # doctest: +SKIP
    >>> site.discover(); site.generate(); site.validate()    # doctest: +SKIP
    >>> report = site.security_scan()                        # doctest: +SKIP
    """

    def __init__(
        self,
        url: str | None = None,
        *,
        config: WeftConfig | None = None,
        config_path: str | Path | None = None,
        base_dir: str | Path = ".",
        client: httpx.Client | None = None,
    ) -> None:
        if config is None:
            if config_path is not None:
                config = load_config(config_path)
            elif url is not None:
                config = WeftConfig(site=SiteConfig(url=url), crawl=CrawlConfig())
            else:
                raise ValueError("provide url, config or config_path")
        self.config = config
        self.base_dir = Path(base_dir)
        self._client = client
        self.crawl_result: CrawlResult | None = None
        self.build_result: BuildResult | None = None

    @property
    def output_dir(self) -> Path:
        return self.base_dir / self.config.output.directory

    @property
    def workspace(self) -> Path:
        return self.base_dir / self.config.output.workspace

    def discover(self) -> CrawlResult:
        """Crawl the site (discovery + fetching) within the configured scope."""
        from weft_tools.discovery.crawler import Crawler

        self.crawl_result = Crawler(self.config.site.url, self.config.crawl, client=self._client).crawl()
        return self.crawl_result

    def generate(self) -> BuildResult:
        """Extract content and write the representation to the output directory."""
        from weft_tools.generation.builder import RepresentationBuilder

        if self.crawl_result is None:
            self.discover()
        if self.crawl_result is None:
            raise RuntimeError("discovery produced no crawl result")
        self.build_result = RepresentationBuilder(self.config, self.base_dir).build(self.crawl_result)
        return self.build_result

    def build(self) -> BuildResult:
        self.discover()
        return self.generate()

    def validate(self) -> ValidationReport:
        from weft_tools.validation.validator import validate_output

        return validate_output(self.output_dir)

    def security_scan(self) -> SecurityReport:
        from weft_tools.security.engine import run_security_scan

        return run_security_scan(self.config, self.base_dir)

    def publish(self, approved_by: str) -> PublishResult:
        from weft_tools.publishing.publisher import publish

        return publish(self.config, self.base_dir, approved_by=approved_by)
