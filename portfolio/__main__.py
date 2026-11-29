"""Command line:

    python -m portfolio build [--strict]   build the site into dist/
    python -m portfolio serve [--port N]   local preview with auto-rebuild
    python -m portfolio check              build, then check every internal link
"""

import argparse
import sys

from . import DIST_DIR
from .build import BuildError, build
from .content import ContentError
from .linkcheck import check


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m portfolio", description="Personal website builder")
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", help="build the site into dist/")
    b.add_argument("--strict", action="store_true", help="fail if any TODO/placeholder remains (use before deploying)")
    s = sub.add_parser("serve", help="local preview with auto-rebuild")
    s.add_argument("--port", type=int, default=8000)
    sub.add_parser("check", help="build and check all internal links")
    args = parser.parse_args(argv)

    if args.command == "serve":
        from .serve import serve
        serve(args.port)
        return 0

    try:
        result = build(strict=getattr(args, "strict", False))
    except (BuildError, ContentError) as exc:
        print(f"Build failed: {exc}", file=sys.stderr)
        return 1
    print(f"Built {result['pages']} pages, {result['files']} files "
          f"({result['bytes'] / 1024:.0f} KB) into {result['out_dir']}")
    for warning in result["warnings"]:
        print(f"  warning: {warning}")

    if args.command == "check":
        problems = check(DIST_DIR)
        if problems:
            print(f"\n{len(problems)} link problem(s):")
            for p in problems:
                print(f"  - {p}")
            return 1
        print("All internal links OK.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
