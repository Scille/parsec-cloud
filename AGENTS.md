# Parsec Cloud — Agent Guide

Parsec is a zero-trust, client-side end-to-end encrypted, cloud file-sharing solution. This monorepo contains the core cryptographic & business logic library (`libparsec`), server, desktop/web clients, CLI, language bindings, and documentation.

## Components

- `libparsec/` — core business logic Rust library (cryptography, sync engine, RPC protocol, mountpoint logic)
- `bindings/` — libparsec bindings exposed to clients (Electron, Web, Android)
- `server/` — backend API & meta-data server (Python, packaged with maturin-bound Rust)
- `client/` — GUI for desktop & web apps (Vue 3, Capacitor, Electron)
- `cli/` — CLI client (Rust, `parsec-cli` cargo package)
- `json_schema/` — JSON schemas for `libparsec/crates/protocol/schema/` & `libparsec/crates/types/schema/`
- `docs/` — comprehensive documentation (Sphinx, ReadTheDocs)

## Read the docs first

Docs are written once, for humans and agents alike: before modifying a component, read its `README.md` and, in `libparsec/`, read also the `README.md` of the crate you touch (`protocol`, `types`, `serialization_format`, …).

For anything not covered there, look in `docs/development/`:

- `README.md` — hacking quickstart (toolchain setup, per-component install, starting the testbed server)
- `guide-development-workflow.md` — branch/PR/commit conventions & PR checklist (commit titles are also enforced by commitlint, see `@.commitlintrc.yml`)
- `how-to-*.md` — step-by-step guides (adding an RPC command, adding a type with bindings, SQL queries, benchmarks, …)
- `glossary-EN.md` — domain terms (workspace, realm, certificate, manifest, …)
- `design-*.md` — architecture & design docs

## Rules

Code rules are enforced by the linters/formatters wired in `@.pre-commit-config.yaml` (clippy, ruff, eslint/vue-tsc, cspell, license headers, …): fix the code rather than the lint, and when in doubt run `prek run --all-files` (a.k.a. `pre-commit run --all-files`).

On top of that:

- **Security & cryptography**: **Never** weaken, bypass, or alter cryptographic primitives, signature verification, or key-management flows in `libparsec/` without explicit instruction. Parsec is ANSSI CSPN-certified; treat all crypto/auth changes as high-risk.
- **Generated & lock files**: **Never** hand-edit `Cargo.lock`, `package-lock.json` or bindings code — regenerate them instead (`python make.py --help` lists the targets, e.g. `r` for the Python bindings, `er`/`wr` for Electron/Web).
