# GitHub Actions Workflows & Composite Actions Guide

This directory contains all GitHub Actions workflows for Parsec. Our automation is split into two primary pipelines,
**Continuous Integration (CI)** and **Release & Packaging**, supported by **PR Maintenance** workflows and **Local
Composite Actions**.

> [!IMPORTANT]
> **Before adding or modifying workflows:**
>
> * **New CI job?** Register it in `ci-is-happy.needs` inside `ci.yml` (or it won't block PRs).
> * **New release binary?** Register its filename in `artifacts.yml` and add a row in `releaser.yml`.
> * See [Shared Design Conventions](#shared-design-conventions) for concurrency, caching, and secret rules.

---

## Table of Contents

- [Table of Contents](#table-of-contents)
- [Continuous Integration (CI) Pipeline](#continuous-integration-ci-pipeline)
  - [CI Architecture](#ci-architecture)
  - [CI Workflow Inventory](#ci-workflow-inventory)
- [Release \& Packaging Pipeline](#release--packaging-pipeline)
  - [Release Architecture](#release-architecture)
  - [Release \& Packaging Workflow Inventory](#release--packaging-workflow-inventory)
- [PR \& Repository Maintenance Workflows](#pr--repository-maintenance-workflows)
- [Custom Composite Actions](#custom-composite-actions)
  - [`.github/actions/use-prek`](#githubactionsuse-prek)
  - [`.github/actions/system-info`](#githubactionssystem-info)
- [Shared Design Conventions](#shared-design-conventions)
  - [1. Single Required Status Check (`⭐ CI is happy ⭐`)](#1-single-required-status-check--ci-is-happy-)
  - [2. Unified `artifacts.yml` Release Contract](#2-unified-artifactsyml-release-contract)
  - [3. Concurrency Strategy](#3-concurrency-strategy)
  - [4. Caching Policy (`master`-Only Saves)](#4-caching-policy-master-only-saves)
  - [5. Dependabot \& Fork Secret Guardrails](#5-dependabot--fork-secret-guardrails)
  - [6. Action Pinning \& Service Containers](#6-action-pinning--service-containers)
  - [7. Manual Trigger Caveat (`workflow_dispatch`)](#7-manual-trigger-caveat-workflow_dispatch)

---

## Continuous Integration (CI) Pipeline

Our CI uses a **dispatcher-and-gatekeeper pattern**: `ci.yml` evaluates changed files via
`dorny/paths-filter`, triggers only the relevant sub-workflows, and aggregates all outcomes into a
single required branch-protection check (`⭐ CI is happy ⭐`).

### CI Architecture

```mermaid
flowchart TD
    Trigger([PR / Merge Group / Push to master & releases/*]) --> Dispatch[dispatch<br/>dorny/paths-filter]
    Trigger --> QA[📊 Q&A<br/>Commit sigs, newsfragments, pre-commit]
    Trigger --> Spell[cspell<br/>Incremental on PR, full on master]

    Dispatch -->|python / style-only| Py[ci-python.yml<br/>Ruff, Pyright, Pytest + Postgres 16]
    Dispatch -->|rust / wasm / cargo-deny| Rs[ci-rust.yml<br/>Linux, macOS, Windows + Wasm]
    Dispatch -->|web| Web[ci-web.yml<br/>Lint, Unit, Sharded Playwright E2E]
    Dispatch -->|docs| Docs[ci-docs.yml<br/>Sphinx, PO translations, lint]

    Dispatch --> Gate([⭐ CI is happy ⭐<br/>Required Branch Protection Check])
    QA --> Gate
    Spell --> Gate
    Py --> Gate
    Rs --> Gate
    Web --> Gate
    Docs --> Gate
```

### CI Workflow Inventory

| Workflow File | Name | Triggers | Purpose |
| :--- | :--- | :--- | :--- |
| `ci.yml` | `ci` | `pull_request`, `merge_group`, `push` (`master`, `releases/*`), `workflow_dispatch` | **Main CI orchestrator.** Filters changed paths, runs baseline Q&A/spelling, calls sub-workflows, and enforces the `⭐ CI is happy ⭐` gate. |
| `ci-python.yml` | `CI Python` | `workflow_call`, `workflow_dispatch` | Lints Python/SQL (`ruff`, `pyright`, `sqlfluff`), builds `libparsec` bindings, and runs `pytest` (standard + PostgreSQL 16). |
| `ci-rust.yml` | `CI Rust` | `workflow_call`, `workflow_dispatch` | Runs `cargo clippy`, `fmt`, `nextest` across Linux, macOS, and Windows, plus optional Wasm browser tests and `cargo-deny`/`udeps`. |
| `ci-web.yml` | `CI Web` | `workflow_call`, `workflow_dispatch` | Lints Vue/TS (`eslint`, `vue-tsc`, `prettier`, `knip`), builds Wasm web bindings, runs unit tests, and executes 2-shard Playwright E2E tests. |
| `ci-web-coverage.yml` | `CI Web Coverage` | `workflow_dispatch` | Manual entry point that triggers `ci-web.yml` with `enable-coverage: true` to generate and upload an HTML E2E coverage report. |
| `ci-docs.yml` | `CI Docs` | `workflow_call`, `workflow_dispatch` | Validates French `.po` translations (no fuzzy entries or uncommitted diffs), runs `sphinx-lint`, and builds HTML docs with `--fail-on-warning`. |
| `cspell.yml` | `cspell` | `workflow_call`, `workflow_dispatch` | Spellchecks repository files using `.cspell/cspell.config.yml` (changed files only on PRs; full repo on `master` and merge queues). |

---

## Release & Packaging Pipeline

Our release pipeline uses an **orchestrator-and-builder pattern** centered around `releaser.yml`. A
single `version.patch` artifact is generated once and shared across all packaging workflows so every
binary, wheel, and bundle embeds identical version metadata.

### Release Architecture

```mermaid
flowchart TD
    Trigger([Tag v* / Tag nightly / Cron 22:30 / Dispatch]) --> Nightly{Nightly or<br/>Schedule?}
    Nightly -->|Yes| NB[_releaser_nightly_build.yml<br/>Bumps nightly commit & version]
    Nightly -->|No| Parse[_parse_version.yml<br/>Parses version & uploads version.patch]
    NB --> Parse

    Parse --> PkgServer[package-server.yml<br/>Linux, macOS, Windows Wheels + SBOM]
    Parse --> PkgWeb[package-webapp.yml<br/>Webapp ZIP + Wasm + SBOM]
    Parse --> PkgDesktop[package-desktop.yml<br/>Snap, AppImage, DMG, EXE + Hardened]
    Parse --> PkgCLI[package-cli.yml<br/>Linux musl/gnu + Windows EXE]

    PkgServer --> Releaser[🚛 Releaser<br/>Merges artifacts.yml, checksums.sha256 & GitHub Release]
    PkgWeb --> Releaser
    PkgDesktop --> Releaser
    PkgCLI --> Releaser

    Releaser --> Publish[publish.yml<br/>Uploads Wheels to PyPI & Snaps to Snapcraft]
```

### Release & Packaging Workflow Inventory

| Workflow File | Name | Triggers | Purpose |
| :--- | :--- | :--- | :--- |
| `releaser.yml` | `Releaser` | `push` (`v*`, `nightly`), `schedule` (`22:30 UTC`), `workflow_dispatch`, `pull_request` | **Main release orchestrator.** Coordinates version parsing, triggers all 4 packaging workflows in parallel, verifies `artifacts.yml` manifests, generates `checksums.sha256`, creates the GitHub Release, and calls `publish.yml`. |
| `_releaser_nightly_build.yml` | `Releaser nightly build` | `workflow_call`, `pull_request` | Runs `misc/releaser.py build --nightly` to compute the nightly commit SHA and version string for scheduled/manual nightly releases. |
| `_parse_version.yml` | `Parse Version` | `workflow_call`, `workflow_dispatch`, `pull_request` | Parses version components (`full`, `pep440`, `type`, etc.) via `misc/releaser.py`, updates version strings with `misc/version_updater.py`, and uploads `version.patch` + `version.ini`. |
| `package-server.yml` | `package-server` | `workflow_call`, `workflow_dispatch`, `pull_request` | Builds Python wheels via `cibuildwheel` on Linux, macOS, and Windows, generates locked `requirements.txt` with SHA256 hashes, and creates SPDX SBOMs. |
| `package-webapp.yml` | `Package webapp` | `workflow_call`, `workflow_dispatch`, `pull_request` | Builds Wasm web bindings and the Vite production bundle (`BASE_URL=/client`), zips the output, and generates an SPDX SBOM. |
| `package-desktop.yml` | `Package desktop` | `workflow_call`, `workflow_dispatch`, `pull_request` | Builds Linux Snap (via LXD), Linux AppImage, Windows EXE (standard & hardened, Azure Trusted Signed), and macOS DMG/ZIP (Intel & ARM, standard & hardened, signed & notarized). |
| `package-cli.yml` | `package-cli` | `workflow_call`, `workflow_dispatch`, `pull_request` | Cross-compiles `parsec-cli` for `x86_64-unknown-linux-musl` (static), `x86_64-unknown-linux-gnu` (dynamic), and `x86_64-pc-windows-msvc` (Azure Trusted Signed). |
| `publish.yml` | `Publish package` | `release` (`published`), `workflow_call`, `workflow_dispatch`, `pull_request` | Downloads release artifacts from GitHub Releases, publishes non-local wheels to PyPI (`gh-action-pypi-publish`), and uploads/releases Snaps to Snapcraft channels. |

---

## PR & Repository Maintenance Workflows

| Workflow Name | Triggers | Purpose |
| :--- | :--- | :--- |
| `Update Slack PRs changelog canvas` | `pull_request` (`closed` on `master`, `releases/*`) | Serializes merged PRs (`cancel-in-progress: false`) and runs `.github/scripts/update_slack_prs_changelog_canvas.py` to append PR notes to the WIP changelog Slack canvas. |
| `PR targeting releases branch is closed` | `pull_request` (`closed` on `releases/*`) | Queries GraphQL `closingIssuesReferences` when a PR merges into a `releases/*` branch and closes linked GitHub issues (since GitHub only auto-closes issues on the default branch). |

---

## Custom Composite Actions

Local reusable actions live under `.github/actions/` and standardize environment inspection and
linter execution across workflows.

### `.github/actions/use-prek`

Installs `prek` (a fast Rust-based `pre-commit` replacement), manages its hook environment cache,
computes changed-file flags, and optionally executes hooks.

| Input | Required | Default | Description |
| :--- | :--- | :--- | :--- |
| `config-file` | No | `.pre-commit-config.yaml` | Path to the pre-commit configuration file (also used to compute the cache key). |
| `extra-args` | No | `""` | Additional CLI flags forwarded to `prek run`. |
| `install-only` | No | `"false"` | When `"true"`, installs `prek` and prepares hook environments without executing hooks (used by `ci-python.yml` to run specific hooks manually). |
| `save-cache` | No | `${{ github.event_name != 'merge_group' }}` | Controls whether the prepared `prek` environment cache is saved. |

| Output | Description |
| :--- | :--- |
| `cache-hit` | Whether an exact cache hit occurred when restoring `prek` environments. |
| `suggested-args` | Scopes runs to `--from-ref=origin/<base_ref> --to-ref=HEAD` on `pull_request` events, or `--all-files` otherwise. |

---

### `.github/actions/system-info`

Normalizes runner OS, release version, and CPU architecture via `system-info.py` so downstream
caching steps (e.g., `Swatinem/rust-cache` and `libparsec` build caches) share consistent keys
across Linux, macOS, and Windows.

| Output | Example Values | Description |
| :--- | :--- | :--- |
| `platform` | `linux`, `darwin`, `win32` | Python `sys.platform` identifier. |
| `os` | `ubuntu`, `macos`, `windows` | Normalized OS name. |
| `release` | `24.04`, `15.3`, `10` | OS release version (`VERSION_ID` on Linux, `mac_ver` on macOS, `win32_ver` on Windows). |
| `id` | `ubuntu-24.04`, `macos-15.3` | Combined `<os>-<release>` string. |
| `arch` | `x86_64`, `arm64`, `AMD64` | Host CPU architecture from `platform.machine()`. |

---

## Shared Design Conventions

### 1. Single Required Status Check (`⭐ CI is happy ⭐`)

GitHub branch protection is configured to require **only** the `ci-is-happy` job in `ci.yml`.

* Because dynamically skipped jobs report as `skipped` (which GitHub treats as passing),
  `ci-is-happy` runs a Python verification script against `needs.dispatch.outputs` to confirm that
  every job flagged as `true` actually ended in `success`.
* **Rule for maintainers:** Whenever you add a new sub-workflow or job to `ci.yml`, you must add it
  to `ci-is-happy.needs` (and update `NOT_A_JOB` if a dispatch output does not map 1:1 to a job
  name).

### 2. Unified `artifacts.yml` Release Contract

Every `package-*.yml` workflow outputs an `artifacts.yml` YAML fragment mapping platform,
architecture, and artifact type to its exact filename (e.g., `.linux-gnu.x86_64.cli`).

* `releaser.yml` deep-merges all `artifacts.yml` files using `yq eval-all`, verifies every listed
  file exists on disk, and uses the merged tree to render the GitHub Release download table.
* **Rule for maintainers:** Whenever you add a new platform binary or installer to a `package-*.yml`
  workflow, register its filename in `artifacts.yml` and add a matching row in `releaser.yml`'s
  `Generate summary` step.

### 3. Concurrency Strategy

CI and packaging workflows share a branch-aware concurrency group:

```yaml
concurrency:
  group: <prefix>- github.workflow -{{ github.head_ref || github.run_id }}
  cancel-in-progress: true
```

* **On Pull Requests:** `github.head_ref` is populated, so rapid pushes cancel stale in-progress
  runs.
* **On `master` / `releases/*`:** `github.head_ref` is empty, falling back to the unique
  `github.run_id` so every merge commit runs to completion without cancelling previous builds.
* **Exception (`Update Slack PRs changelog canvas`):** Uses a static group with `cancel-in-progress:
  false` to serialize read-modify-write updates to the Slack canvas.

### 4. Caching Policy (`master`-Only Saves)

To stay within GitHub's 10 GB cache limit and avoid cache thrashing across feature branches, heavy
caches (Rust `Swatinem/rust-cache` and `npm` caches) use `save-if: ${{ github.ref ==
'refs/heads/master' }}`. Pull requests restore from `master` caches but do not overwrite them.

### 5. Dependabot & Fork Secret Guardrails

Packaging workflows run on `pull_request` when workflow files or build scripts change, where
repository secrets are unavailable to Dependabot.

* Code signing (`azure/artifact-signing-action`, macOS `codesign`), Sentry sourcemap uploads, and
  `publish.yml` explicitly skip or fall back to unsigned builds when `github.event_name ==
  'pull_request' && github.actor == 'dependabot[bot]'`.

### 6. Action Pinning & Service Containers

* **Action Pinning:** All third-party actions are pinned to full commit SHAs with version comments
  (e.g., `# v7.0.1`) for supply-chain security.
* **Testbed Service Container:** `ci-rust.yml` and `ci-web.yml` spin up
  `ghcr.io/scille/parsec-cloud/parsec-testbed-server` on port `6777`. When introducing breaking
  server API changes, update this image tag in both files.

### 7. Manual Trigger Caveat (`workflow_dispatch`)

Triggering `workflow_dispatch` on packaging workflows executes the workflow definition from the
**default branch (`master`)**, even if you select a feature or release branch in the GitHub UI
dropdown.
