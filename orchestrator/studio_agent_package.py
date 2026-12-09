"""Compatibility CLI for the governed Studio agent packaging service."""
import argparse
from hashlib import sha256
from pathlib import Path

from studio_packages.catalog import DEFAULT_RECIPE, RECIPES
from studio_packages.service import export_package


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True)
    parser.add_argument("--audience", required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--recipe", choices=tuple(RECIPES), default=DEFAULT_RECIPE)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--tenant")
    parser.add_argument("--campaign")
    parser.add_argument("--section", action="append")
    args = parser.parse_args()
    application = ((args.tenant, args.campaign, tuple(args.section or ()))
                   if args.tenant is not None or args.campaign is not None or args.section is not None else None)
    try:
        data = export_package(args.name, args.audience, args.repository, args.recipe, application=application)
        with args.output.open("xb") as target:
            target.write(data)
    except (OSError, ValueError, RuntimeError):
        parser.exit(2, "Export blocked: invalid brief, unavailable destination, or existing output.\n")
    print(sha256(data).hexdigest())


if __name__ == "__main__":
    main()
