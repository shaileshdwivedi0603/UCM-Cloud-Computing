"""Static-site generator for Shailesh Dwivedi's personal website."""

from pathlib import Path

# Project layout: this package lives in <root>/portfolio, everything else is relative to <root>
ROOT = Path(__file__).resolve().parent.parent
CONTENT_FILE = ROOT / "content" / "profile.yaml"
TEMPLATES_DIR = ROOT / "templates"
STATIC_DIR = ROOT / "static"
DIST_DIR = ROOT / "dist"
