"""End-to-end tests: build the real site into a temp folder and inspect the output."""

import json
import re
from datetime import date

import pytest

from portfolio.build import PAGES, BuildError, build
from portfolio.linkcheck import check

TODAY = date(2026, 11, 29)


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    out = tmp_path_factory.mktemp("dist")
    result = build(out_dir=out, today=TODAY)
    return out, result


def test_every_page_is_written(site):
    out, result = site
    for _, out_rel, *_ in PAGES:
        assert (out / out_rel).is_file(), out_rel
    assert result["pages"] == len(PAGES)


def test_no_broken_internal_links(site):
    out, _ = site
    assert check(out) == []


def test_assets_are_fingerprinted(site):
    out, _ = site
    html = (out / "index.html").read_text(encoding="utf-8")
    css = re.search(r'href="(/assets/css/main\.[0-9a-f]{10}\.css)"', html)
    js = re.search(r'src="(/assets/js/main\.[0-9a-f]{10}\.js)"', html)
    assert css and js
    assert (out / css.group(1).lstrip("/")).is_file()


def test_structured_data_is_valid_json(site):
    out, _ = site
    html = (out / "index.html").read_text(encoding="utf-8")
    block = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S).group(1)
    data = json.loads(block)
    assert data["@type"] == "Person"
    assert data["worksFor"]["name"] == "Mastercard"


def test_no_inline_scripts_or_styles(site):
    # The CloudFront Content-Security-Policy blocks inline JS/CSS, so none may exist
    out, _ = site
    for page in out.rglob("*.html"):
        html = page.read_text(encoding="utf-8")
        assert ' style="' not in html, page
        for tag in re.findall(r"<script[^>]*>", html):
            assert "src=" in tag or "application/ld+json" in tag or "application/json" in tag, (page, tag)


def test_sitemap_lists_public_pages_only(site):
    out, _ = site
    sitemap = (out / "sitemap.xml").read_text(encoding="utf-8")
    assert "/projects/" in sitemap and "404" not in sitemap


def test_email_not_published(site):
    out, _ = site
    for page in out.rglob("*.html"):
        assert "@gmail.com" not in page.read_text(encoding="utf-8")


def test_contact_form_only_when_endpoint_configured(tmp_path):
    build(out_dir=tmp_path / "a", today=TODAY)
    assert "data-contact-form" not in (tmp_path / "a/contact/index.html").read_text(encoding="utf-8")
    build(out_dir=tmp_path / "b", today=TODAY, contact_endpoint="https://abc.lambda-url.us-east-1.on.aws/")
    page = (tmp_path / "b/contact/index.html").read_text(encoding="utf-8")
    assert 'data-endpoint="https://abc.lambda-url.us-east-1.on.aws/"' in page


def test_strict_build_blocks_placeholder_domain(tmp_path):
    with pytest.raises(BuildError, match="example.com"):
        build(out_dir=tmp_path, strict=True, today=TODAY)


def test_site_url_override_allows_strict_build(tmp_path):
    # Deploying before a custom domain exists: the CloudFront address replaces the placeholder
    url = "https://d1234abcd.cloudfront.net"
    result = build(out_dir=tmp_path, strict=True, site_url=url + "/", today=TODAY)
    assert result["warnings"] == []
    home = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert f'<link rel="canonical" href="{url}/">' in home
    assert f"Sitemap: {url}/sitemap.xml" in (tmp_path / "robots.txt").read_text(encoding="utf-8")
