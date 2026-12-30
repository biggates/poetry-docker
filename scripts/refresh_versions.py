#!/usr/bin/env python3

"""Discover and apply verified Poetry/Python compatibility combinations.

`discover` builds candidate (poetry_version, python_version) pairs from PyPI
metadata and official python Docker Hub tags, excluding combinations already
present in versions.json.

`apply` merges build-verified combinations back into versions.json.
"""

import argparse
import json
import os
import re
from pathlib import Path
from urllib.request import urlopen

PYPI_URL = "https://pypi.org/pypi/poetry/json"
PYPI_VERSION_URL = "https://pypi.org/pypi/poetry/{version}/json"
DOCKERHUB_TAGS_URL = (
    "https://hub.docker.com/v2/repositories/library/python/tags"
    "?name={minor}&page_size=100"
)
VERSIONS_FILE = "versions.json"
ALLOWED_EDITIONS = ("trixie", "bookworm", "slim")
EDITION_ORDER = {edition: index for index, edition in enumerate(ALLOWED_EDITIONS)}
MAX_PYTHON_MINORS = 3
MAX_CANDIDATES = 12


def _fetch_json(url):
    with urlopen(url, timeout=30) as response:
        return json.load(response)


def _sort_key(value):
    return [
        (0, int(part)) if part.isdigit() else (1, part)
        for part in re.split(r"[.\-]", value)
    ]


def _python_sort_key(value):
    minor, _, edition = value.partition("-")
    return (_sort_key(minor), -EDITION_ORDER.get(edition, 99))


def _is_stable_version(version):
    return not re.search(r"[a-zA-Z]", version)


def _pypi_minors(classifiers):
    prefix = "Programming Language :: Python :: 3."
    minors = set()
    for classifier in classifiers:
        if classifier.startswith(prefix):
            minor = classifier[len(prefix) :]
            if minor.isdigit():
                minors.add(f"3.{minor}")
    return minors


def _requires_python_min(specifier):
    match = re.search(r">=\s*(\d+)\.(\d+)", specifier or "")
    return f"{match.group(1)}.{match.group(2)}" if match else "0.0"


def _already_present(versions):
    return {
        (poetry_version, python_version)
        for poetry_version, python_versions in versions["poetry"].items()
        for python_version in python_versions
    }


def discover(args):
    releases = _fetch_json(args.pypi_url)["releases"]
    latest_stable = sorted(
        (version for version in releases if _is_stable_version(version)),
        key=_sort_key,
        reverse=True,
    )[:1]

    with open(VERSIONS_FILE, "r", encoding="utf-8") as f:
        versions = json.load(f)
    poetry_versions = sorted(
        set(versions["poetry"]) | set(latest_stable),
        key=_sort_key,
        reverse=True,
    )

    pypi_support = {}
    all_minors = set()
    for version in poetry_versions:
        info = _fetch_json(args.version_url_template.format(version=version))["info"]
        minimum = _requires_python_min(info.get("requires_python"))
        minors = {
            minor
            for minor in _pypi_minors(info["classifiers"])
            if _sort_key(minor) >= _sort_key(minimum)
        }
        pypi_support[version] = minors
        all_minors.update(minors)

    edition_pattern = "|".join(ALLOWED_EDITIONS)
    available_tags = set()
    for minor in sorted(all_minors, key=_sort_key, reverse=True)[:MAX_PYTHON_MINORS]:
        url = args.tags_url_template.format(minor=minor)
        tag_pattern = re.compile(rf"{re.escape(minor)}-(?:{edition_pattern})")
        for _ in range(3):
            if not url:
                break
            data = _fetch_json(url)
            for tag in data.get("results", []):
                if tag_pattern.fullmatch(tag["name"]):
                    available_tags.add(tag["name"])
            url = data.get("next")

    existing = _already_present(versions)

    candidates = [
        {"poetry_version": poetry_version, "python_version": python_tag}
        for poetry_version, minors in pypi_support.items()
        for minor in sorted(minors, key=_sort_key, reverse=True)
        for edition in ALLOWED_EDITIONS
        for python_tag in (f"{minor}-{edition}",)
        if python_tag in available_tags
        and (poetry_version, python_tag) not in existing
    ]
    candidates.sort(
        key=lambda c: (
            _sort_key(c["poetry_version"]),
            _python_sort_key(c["python_version"]),
        ),
        reverse=True,
    )
    candidates = candidates[:MAX_CANDIDATES]

    if args.output:
        Path(args.output).write_text(
            json.dumps(candidates, indent=2) + "\n", encoding="utf-8"
        )

    print(f"discovered {len(candidates)} candidate(s)")
    github_output = os.environ.get("GITHUB_OUTPUT")
    if github_output:
        with open(github_output, "a", encoding="utf-8") as f:
            f.write(f"candidates={json.dumps(candidates, separators=(',', ':'))}\n")
            f.write(f"has_candidates={'true' if candidates else 'false'}\n")


def apply(args):
    with open(VERSIONS_FILE, "r", encoding="utf-8") as f:
        original = f.read()
    mapping = json.loads(original)["poetry"]

    verified = set()
    for path in sorted(Path(args.verified_dir).glob("verified-*.json")):
        for entry in json.loads(path.read_text(encoding="utf-8")):
            verified.add((entry["poetry_version"], entry["python_version"]))

    if not verified:
        print("no verified combinations; versions.json unchanged")
        return

    existing_keys = list(mapping)
    new_keys = sorted(
        {poetry_version for poetry_version, _ in verified} - set(existing_keys),
        key=_sort_key,
        reverse=True,
    )

    updated = {}
    for poetry_version in new_keys:
        updated[poetry_version] = sorted(
            {
                python_version
                for pv, python_version in verified
                if pv == poetry_version
            },
            key=_python_sort_key,
            reverse=True,
        )

    changed = bool(new_keys)
    for poetry_version in existing_keys:
        python_versions = mapping[poetry_version]
        additions = {
            python_version
            for pv, python_version in verified
            if pv == poetry_version
        } - set(python_versions)
        if additions:
            python_versions = sorted(
                python_versions + list(additions), key=_python_sort_key, reverse=True
            )
            changed = True
        updated[poetry_version] = python_versions

    if not changed:
        print("no new verified combinations; versions.json unchanged")
        return

    content = json.dumps({"poetry": updated}, indent=4, ensure_ascii=False) + "\n"
    if content != original:
        with open(VERSIONS_FILE, "w", encoding="utf-8") as f:
            f.write(content)
        print("updated versions.json")


def main():
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)

    discover_parser = subparsers.add_parser("discover")
    discover_parser.add_argument("--pypi-url", default=PYPI_URL)
    discover_parser.add_argument("--version-url-template", default=PYPI_VERSION_URL)
    discover_parser.add_argument("--tags-url-template", default=DOCKERHUB_TAGS_URL)
    discover_parser.add_argument("--output")

    apply_parser = subparsers.add_parser("apply")
    apply_parser.add_argument("--verified-dir", default="verified")

    args = parser.parse_args()
    if args.command == "discover":
        discover(args)
    else:
        apply(args)


if __name__ == "__main__":
    main()
