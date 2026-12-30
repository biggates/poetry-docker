#!/usr/bin/env python3

# This script updates the generated sections of README.md from ./versions.json.
# This script should be run from the root of the repository.

import json

README_FILE = "README.md"
BADGES_START = "<!-- generated:badges-start -->"
BADGES_END = "<!-- generated:badges-end -->"
TAGS_START = "<!-- generated:tags-start -->"
TAGS_END = "<!-- generated:tags-end -->"


def _tag_to_markdown(tag):
    return f"![{tag} badge](https://img.shields.io/docker/v/biggates/poetry/{tag}?label=biggates%2Fpoetry&logo=docker)"


def _replace_section(content, start, end, replacement):
    start_index = content.index(start) + len(start)
    end_index = content.index(end)
    return content[:start_index] + replacement + content[end_index:]


if __name__ == "__main__":
    with open("versions.json", "r") as f:
        versions = json.load(f)

    latest_poetry_tag = next(iter(versions["poetry"]))
    python_tags = versions["poetry"][latest_poetry_tag]

    all_tags = [f"{latest_poetry_tag}-py{python_tag}" for python_tag in python_tags]

    all_images = " ".join([_tag_to_markdown(tag) for tag in all_tags])
    all_markdown = (
        "\n["
        + all_images
        + "](https://hub.docker.com/r/biggates/poetry)"
        + " [![Docker Publish Badge](https://github.com/biggates/poetry-docker/actions/workflows/docker-publish.yml/badge.svg?branch=master)](https://github.com/biggates/poetry-docker/actions/workflows/docker-publish.yml)\n"
    )

    all_supported_tags = (
        "\n\n## Supported tags\n\n"
        + "\n".join([f"- `{tag}`" for tag in all_tags])
        + "\n"
    )

    with open(README_FILE, "r") as f:
        old_content = f.read()

    new_content = _replace_section(old_content, BADGES_START, BADGES_END, all_markdown)
    new_content = _replace_section(new_content, TAGS_START, TAGS_END, all_supported_tags)

    if old_content != new_content:
        with open(README_FILE, "w") as f:
            f.write(new_content)
