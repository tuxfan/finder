"""Read the project version and select a release version from PyPI."""

import argparse
import json
from pathlib import Path
import re
import sys
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import urlopen


def version_parts(version):
    if not isinstance(version, str) or not re.fullmatch(
        r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", version
    ):
        raise ValueError(f"Expected a stable major.minor.patch version, got {version!r}")
    return tuple(map(int, version.split(".")))


def project_fields(source):
    # These two fields are simple quoted strings in the repository's pyproject.toml.
    # Read them without a TOML dependency so release checks also run on Python 3.9.
    section = re.search(r"(?ms)^\[project\][^\n]*\n(.*?)(?=^\[|\Z)", source)
    if section is None:
        raise ValueError("Cannot locate [project] in pyproject.toml")
    fields = {}
    for name in ("name", "version"):
        pattern = rf"(?m)^[ \t]*{name}[ \t]*=[ \t]*([\"'])(.*?)\1[ \t]*(?:#.*)?$"
        matches = list(re.finditer(pattern, section[1]))
        if len(matches) != 1:
            raise ValueError(f"Expected one quoted {name} assignment in [project]")
        fields[name] = matches[0][2]
        if name == "version":
            start, end = matches[0].span(2)
            fields["version_span"] = (section.start(1) + start, section.start(1) + end)
    return fields


def published_version(name):
    url = f"https://pypi.org/pypi/{quote(name, safe='')}/json"
    try:
        with urlopen(url, timeout=15) as response:
            version = json.load(response)["info"]["version"]
            if not isinstance(version, str):
                raise ValueError("PyPI did not return a version string")
            return version
    except HTTPError as error:
        if error.code == 404:
            return None
        raise


def select_version(source, *, bump):
    project = project_fields(source)
    local = project["version"]
    local_parts = version_parts(local)
    published = published_version(project["name"])
    print(f"{project['name']}: local {local}, PyPI {published or 'no published release'}")
    if published is None:
        return local, source
    published_parts = version_parts(published)
    if not bump or local_parts > published_parts:
        return local, source
    major, minor, patch = published_parts
    version = f"{major}.{minor}.{patch + 1}"
    start, end = project["version_span"]
    return version, source[:start] + version + source[end:]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pyproject", type=Path)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--local", action="store_true", help="print the local version")
    action.add_argument("--bump", action="store_true", help="select the next patch version")
    args = parser.parse_args()
    try:
        source = args.pyproject.read_text(encoding="utf-8")
        if args.local:
            print(project_fields(source)["version"])
        else:
            version, updated = select_version(source, bump=args.bump)
            if source != updated:
                args.pyproject.write_text(updated, encoding="utf-8")
                print(f"Updated {args.pyproject} to {version}.")
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Version check failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
