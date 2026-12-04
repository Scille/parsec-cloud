#!/usr/bin/env python
# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS
# /// script
# dependencies = [
#    "pydantic>=2.12.4, <3",
# ]
# ///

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
import sys
import urllib.request
from typing import Any

from pydantic import BaseModel

SLACK_API_URL = "https://scille.slack.com/api"


def _required_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"Missing the `{name}` environment variable.")
    return value


# ----------------------------------------------------------------------------- #
# Canvas content: build the new markdown from the old one + the merged PR
# ----------------------------------------------------------------------------- #


class PRData(BaseModel):
    """
    https://docs.github.com/en/webhooks/webhook-events-and-payloads?actionType=closed#pull_request
    """

    title: str
    html_url: str
    base: PRBase
    user: GitHubUser
    commits: int
    additions: int
    deletions: int
    changed_files: int


class PRBase(BaseModel):
    ref: str


class GitHubUser(BaseModel):
    name: str | None = None
    login: str
    html_url: str


def build_canvas_markdown(existing_markdown: str, data: PRData) -> str:
    """
    Build the new canvas markdown:
    - keep the existing PR lines as-is (in particular their checked state),
    - append the merged PR if it is not on the canvas yet (prefixed with
      `→ <PR_TARGET>` when the PR was merged into a `releases/*` branch),
    - keep the changelog section untouched.

    Any other content on the canvas (text outside the two sections, or
    non-checkbox lines inside the `## PRs` section) is dropped.
    """

    lines = existing_markdown.splitlines()[
        2:
    ]  # Skip the first 2 lines that are the canvas title repeated 2 times

    if data.html_url not in existing_markdown:
        # Escape brackets so that a PR title cannot break out of the link
        # syntax and inject arbitrary markdown into the canvas.
        escaped_title = data.title.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")
        prefix = "" if data.base.ref == "master" else f"→`{data.base.ref}` "
        lines.append(
            f"- [ ] {prefix}[{escaped_title}]({data.html_url}) by [{data.user.name or data.user.login}]({data.user.html_url})\n"
            f"    (`{data.additions:+4},{-data.deletions:+4}`, commits: `{data.commits}`, files: `{data.changed_files}`)"
        )

    return "\n".join(lines)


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
    raw_pr_data = _required_env("PR_DATA")

    pr_data = PRData.model_validate_json(raw_pr_data)

    slack_token = _required_env("SLACK_BOT_TOKEN") if not args.dry_run else "<dummy token>"
    existing_markdown = get_canvas_markdown(slack_token, canvas_id, dry_run=args.dry_run)

    new_markdown = build_canvas_markdown(existing_markdown, pr_data)

    print("existing_markdown", repr(existing_markdown))
    print("new_markdown", repr(new_markdown))

    replace_canvas_markdown(slack_token, canvas_id, new_markdown, dry_run=args.dry_run)
    print(f"Canvas {canvas_id} updated.\n\n--- New canvas markdown ---")
    print(new_markdown)

    return 0


if __name__ == "__main__":
    sys.exit(main())
