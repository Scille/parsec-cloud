#!/usr/bin/env python
# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

"""
Update the Slack canvas used to redact the WIP changelog.

The canvas layout is:

    ## PRs
    - [ ] [Add feature X](https://github.com/Scille/parsec-cloud/pull/123)
    - [x] [Fix bug Y](https://github.com/Scille/parsec-cloud/pull/122)
    - [ ] →`releases/2.19` [Fix bug Z](https://github.com/Scille/parsec-cloud/pull/121)

    ## Changelog
    <free text, a.k.a. the WIP changelog>

The intended workflow:

1. Each time a PR is merged, this script adds a new *unchecked* checkbox to
   the `## PRs` section (the `## Changelog` section is left untouched).
2. During sprint retrospective meeting, the team redacts/updates the WIP changelog
   in the `## Changelog` section.
3. Once a PR has been taken into account in the WIP changelog, its checkbox is
   ticked in the `## PRs` section.

The script is idempotent: a PR already present on the canvas (by URL) is not
added twice, and checkboxes that are already ticked stay ticked.

Usage:

    python .github/scripts/update_slack_prs_changelog_canvas.py [--dry-run]

Environment variables:

- SLACK_BOT_TOKEN: the Slack bot token (required unless --dry-run)
- SLACK_CANVAS_ID: the ID of the canvas to update (required)
- PR_TITLE:         the title of the merged PR (required)
- PR_URL:           the URL of the merged PR (required)
- PR_TARGET:        the base branch the PR was merged into (required)

Note on Slack:
- the bot must installed in the Slack org and part of the channel containing the Canvas
- the Canvas API methods used here (https://api.slack.com/methods/canvases.getContent
  and .edit) require the bot token to have the `canvases:read` and `canvases:write` scopes.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from typing import Any

SLACK_API_URL = "https://scille.slack.com/api"

PRS_HEADING = "## PRs"
CHANGELOG_HEADING = "## Changelog"

# Match a task list item, e.g. `- [ ] [Some title](https://github.com/.../pull/123)`
# or - [ ] →`releases/2.19` [Some title](https://github.com/.../pull/123)
PR_LINE_RE = re.compile(
    r"^\s*[-*]\s+\[(?P<checked>[ xX])\]\s+(?:→`(?P<target>\S+)`\s+)?\[(?P<title>.*?)\]\((?P<url>\S+)\)\s*$"
)


def _required_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"Missing the `{name}` environment variable.")
    return value


# ----------------------------------------------------------------------------- #
# Canvas content: build the new markdown from the old one + the merged PR
# ----------------------------------------------------------------------------- #


def parse_existing_canvas(existing_markdown: str) -> tuple[list[str], str]:
    """
    Extract the existing PR lines and the changelog section from the current
    canvas markdown.

    Returns a tuple `(pr_lines, changelog)` where `changelog` is the raw text
    of the `## Changelog` section (empty string if not present).
    """
    pr_lines: list[str] = []
    changelog_lines: list[str] = []
    in_changelog = False
    for line in existing_markdown.splitlines():
        if line.strip() == CHANGELOG_HEADING:
            in_changelog = True
            continue
        if in_changelog:
            changelog_lines.append(line)
        elif line.strip() == PRS_HEADING:
            continue
        elif PR_LINE_RE.match(line):
            pr_lines.append(line)

    changelog = "\n".join(changelog_lines).strip("\n")
    return pr_lines, changelog


def build_canvas_markdown(
    existing_markdown: str,
    pr_title: str,
    pr_url: str,
    pr_target: str,
) -> str:
    """
    Build the new canvas markdown:
    - keep the existing PR lines as-is (in particular their checked state),
    - append the merged PR if it is not on the canvas yet (prefixed with
      `→ <PR_TARGET>` when the PR was merged into a `releases/*` branch),
    - keep the changelog section untouched.

    Any other content on the canvas (text outside the two sections, or
    non-checkbox lines inside the `## PRs` section) is dropped.
    """
    pr_lines, changelog = parse_existing_canvas(existing_markdown)
    existing_urls = {match.group("url") for line in pr_lines if (match := PR_LINE_RE.match(line))}

    if pr_url not in existing_urls:
        # Escape brackets so that a PR title cannot break out of the link
        # syntax and inject arbitrary markdown into the canvas.
        escaped_title = pr_title.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")
        prefix = "" if pr_target == "master" else f"→`{pr_target}` "
        pr_lines.append(f"- [ ] {prefix}[{escaped_title}]({pr_url})")

    parts = [PRS_HEADING, *pr_lines, "", CHANGELOG_HEADING, changelog.rstrip()]
    return "\n".join(parts).rstrip() + "\n"


# ----------------------------------------------------------------------------- #
# Slack Canvas API
# ----------------------------------------------------------------------------- #


class SlackError(RuntimeError):
    pass


def _slack_api(method: str, token: str, dry_run: bool, **params) -> dict[str, Any]:
    url = f"{SLACK_API_URL}/{method}"
    data = json.dumps(params)
    if dry_run:
        print(f"> HTTP POST {url} {data}")
        return {}

    req = urllib.request.Request(
        url,
        data=data.encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=utf-8",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        resp_data = json.load(resp)
    if not resp_data.get("ok"):
        raise SlackError(
            f"Slack API call to `{method}` failed: {resp_data.get('error')} ({resp_data.get('errors')})"
        )
    return resp_data


def get_canvas_markdown(token: str, canvas_id: str, dry_run: bool) -> str:
    """Fetch the current canvas content as markdown."""
    data = _slack_api(
        "canvases.getContent", token, canvas_id=canvas_id, content_type="markdown", dry_run=dry_run
    )
    return data.get("content", "")


def replace_canvas_markdown(token: str, canvas_id: str, markdown: str, dry_run: bool) -> None:
    """
    Replace the whole canvas content with `markdown`.

    A `replace` operation without `section_id` replaces the entire canvas
    (see https://api.slack.com/methods/canvases.edit).
    """
    changes = [
        {"operation": "replace", "document_content": {"type": "markdown", "markdown": markdown}}
    ]
    _slack_api("canvases.edit", token, canvas_id=canvas_id, changes=changes, dry_run=dry_run)


# ----------------------------------------------------------------------------- #
# Main
# ----------------------------------------------------------------------------- #


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Update the Slack canvas used to redact the WIP changelog."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the new canvas markdown instead of sending it to Slack.",
    )
    args = parser.parse_args()

    canvas_id = _required_env("SLACK_CHANGELOG_CANVAS_ID")
    pr_title = _required_env("PR_TITLE")
    pr_url = _required_env("PR_URL")
    pr_target = _required_env("PR_TARGET")

    slack_token = _required_env("SLACK_BOT_TOKEN") if not args.dry_run else "<dummy token>"
    existing_markdown = get_canvas_markdown(slack_token, canvas_id, dry_run=args.dry_run)

    new_markdown = build_canvas_markdown(existing_markdown, pr_title, pr_url, pr_target)

    print("existing_markdown", repr(existing_markdown))
    print("new_markdown", repr(new_markdown))

    replace_canvas_markdown(slack_token, canvas_id, new_markdown, dry_run=args.dry_run)
    print(f"Canvas {canvas_id} updated.\n\n--- New canvas markdown ---")
    print(new_markdown)

    return 0


if __name__ == "__main__":
    sys.exit(main())
