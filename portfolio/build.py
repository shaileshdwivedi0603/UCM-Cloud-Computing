"""Renders the site into dist/.

Pipeline:
  1. load + validate content/profile.yaml
  2. copy static/ into dist/assets/, adding a content hash to CSS/JS file names
     (main.css -> main.3f9a1c2b7d.css) so browsers and CloudFront can cache them
     for a year and still pick up changes immediately
  3. render each Jinja2 page template to a "pretty" URL (projects.html -> /projects/)
  4. write sitemap.xml and robots.txt
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from datetime import date, datetime, timezone
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from . import CONTENT_FILE, DIST_DIR, STATIC_DIR, TEMPLATES_DIR
from . import content as content_mod

# (template, output path, URL path, show in nav, nav label)
PAGES = [
    ("index.html", "index.html", "/", True, "Home"),
    ("projects.html", "projects/index.html", "/projects/", True, "Projects"),
    ("credentials.html", "credentials/index.html", "/credentials/", True, "Credentials"),
    ("resume.html", "resume/index.html", "/resume/", True, "Resume"),
    ("contact.html", "contact/index.html", "/contact/", True, "Contact"),
    ("404.html", "404.html", "/404.html", False, "Not found"),
]

FINGERPRINT_EXTENSIONS = {".css", ".js"}


class BuildError(RuntimeError):
    pass


def _fingerprint_assets(static_dir: Path, out_dir: Path) -> dict[str, str]:
    """Copy static files to out_dir; CSS/JS get a content hash in their name.

    Returns a mapping from the original relative path ("css/main.css") to the
    public URL ("/assets/css/main.3f9a1c2b7d.css").
    """
    manifest = {}
    for src in sorted(static_dir.rglob("*")):
        if not src.is_file():
            continue
        rel = src.relative_to(static_dir).as_posix()
        if src.suffix in FINGERPRINT_EXTENSIONS:
            digest = hashlib.sha256(src.read_bytes()).hexdigest()[:10]
            out_rel = f"{rel[: -len(src.suffix)]}.{digest}{src.suffix}"
        else:
            out_rel = rel
        dest = out_dir / out_rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        manifest[rel] = f"/assets/{out_rel}"
    return manifest


def _make_env(data: dict, manifest: dict[str, str]) -> Environment:
    env = Environment(
        loader=FileSystemLoader(TEMPLATES_DIR),
        autoescape=select_autoescape(["html", "xml"]),
        undefined=StrictUndefined,  # a typo in a template fails the build instead of rendering blank
        trim_blocks=True,
        lstrip_blocks=True,
    )
    site_url = data["site"]["url"].rstrip("/")

    def asset(path: str) -> str:
        if path not in manifest:
            raise BuildError(f"template asks for unknown asset {path!r}")
        return manifest[path]

    def absolute(path: str) -> str:
        return site_url + path

    env.globals.update(asset=asset, absolute=absolute)
    env.filters["tojson_safe"] = lambda obj: json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")
    return env


def _person_schema(data: dict) -> dict:
    # schema.org "Person" structured data, which helps search engines build a rich result
    person, site = data["person"], data["site"]
    current = next((c for c in data.get("experience", []) if c.get("current")), None)
    schema = {
        "@context": "https://schema.org",
        "@type": "Person",
        "name": person["name"],
        "jobTitle": person["headline"],
        "description": site["description"],
        "url": site["url"].rstrip("/") + "/",
        "sameAs": [u for u in person.get("links", {}).values() if u],
        "address": {"@type": "PostalAddress", "addressLocality": person.get("location", "")},
        "alumniOf": [{"@type": "CollegeOrUniversity", "name": e["school"]} for e in data.get("education", [])],
        "knowsLanguage": [lang["name"] for lang in data.get("languages", [])],
    }
    if current:
        schema["worksFor"] = {"@type": "Organization", "name": current["company"]}
    return schema


def build(out_dir: Path = DIST_DIR, content_file: Path = CONTENT_FILE, strict: bool = False,
          contact_endpoint: str | None = None, site_url: str | None = None,
          today: date | None = None) -> dict:
    """Build the whole site. Returns a summary dict (pages, assets, warnings).

    The deploy script passes contact_endpoint (the Lambda URL) and site_url (the live
    address, e.g. the CloudFront domain before a custom domain is set up).
    """
    data = content_mod.load(content_file, today=today)
    if contact_endpoint is not None:
        data["site"]["contact_endpoint"] = contact_endpoint
    if site_url is not None:
        data["site"]["url"] = site_url.rstrip("/")

    # Things that are fine while developing but must be fixed before going live
    warnings = [f"'TODO' still present in {loc}" for loc in content_mod.find_todos(data)]
    if "example.com" in data["site"]["url"]:
        warnings.append("site.url is still the example.com placeholder - set your real domain")
    if strict and warnings:
        raise BuildError("strict build failed:\n  - " + "\n  - ".join(warnings))

    # Start from an empty output folder so deleted pages don't linger
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)

    manifest = _fingerprint_assets(STATIC_DIR, out_dir / "assets")
    env = _make_env(data, manifest)
    nav = [{"url": url, "label": label} for _, _, url, in_nav, label in PAGES if in_nav]
    now = datetime.now(timezone.utc)

    for template, out_rel, url, _, label in PAGES:
        html = env.get_template(template).render(
            **data,
            page_url=url,
            page_label=label,
            nav=nav,
            person_schema=_person_schema(data),
            build_year=(today or now.date()).year,
            build_time=now.strftime("%Y-%m-%d"),
        )
        dest = out_dir / out_rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(html, encoding="utf-8")

    # sitemap.xml and robots.txt
    site_url = data["site"]["url"].rstrip("/")
    lastmod = (today or now.date()).isoformat()
    urls = "".join(
        f"  <url><loc>{site_url}{url}</loc><lastmod>{lastmod}</lastmod></url>\n"
        for _, _, url, in_nav, _ in PAGES if in_nav
    )
    (out_dir / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + urls + "</urlset>\n",
        encoding="utf-8")
    (out_dir / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\n\nSitemap: {site_url}/sitemap.xml\n", encoding="utf-8")

    files = [p for p in out_dir.rglob("*") if p.is_file()]
    return {
        "out_dir": str(out_dir),
        "pages": len(PAGES),
        "files": len(files),
        "bytes": sum(p.stat().st_size for p in files),
        "warnings": warnings,
    }
