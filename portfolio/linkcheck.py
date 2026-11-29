"""Checks every internal link and asset reference in the built site.

Catches broken nav links, missing assets and typos in href/src before deploying.
External links (https://...) are not fetched - only their syntax is checked.
"""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit


class _LinkCollector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links: list[str] = []
        self.ids: set[str] = set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("id"):
            self.ids.add(attrs["id"])
        for attr in ("href", "src"):
            if attrs.get(attr):
                self.links.append(attrs[attr])


def _resolve(dist: Path, path: str) -> Path:
    # Same rule as the CloudFront function: "/x/" -> "/x/index.html"
    target = dist / path.lstrip("/")
    if path.endswith("/"):
        target = target / "index.html"
    return target


def check(dist: Path) -> list[str]:
    problems = []
    pages = {p: _LinkCollector() for p in dist.rglob("*.html")}
    for page, collector in pages.items():
        collector.feed(page.read_text(encoding="utf-8"))

    for page, collector in pages.items():
        rel_page = page.relative_to(dist).as_posix()
        for link in collector.links:
            parts = urlsplit(link)
            if parts.scheme in ("http", "https", "mailto", "tel"):
                if parts.scheme in ("http", "https") and not parts.netloc:
                    problems.append(f"{rel_page}: malformed URL {link!r}")
                continue
            if parts.scheme:
                problems.append(f"{rel_page}: unexpected link scheme {link!r}")
                continue
            if not parts.path:  # same-page anchor like "#experience"
                if parts.fragment and parts.fragment not in collector.ids:
                    problems.append(f"{rel_page}: anchor #{parts.fragment} not found")
                continue
            if not parts.path.startswith("/"):
                problems.append(f"{rel_page}: use root-relative links, got {link!r}")
                continue
            target = _resolve(dist, parts.path)
            if not target.is_file():
                problems.append(f"{rel_page}: broken link {link!r}")
            elif parts.fragment and target.suffix == ".html":
                target_ids = pages[target].ids if target in pages else set()
                if parts.fragment not in target_ids:
                    problems.append(f"{rel_page}: anchor {link!r} not found")
    return problems
