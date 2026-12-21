#!/usr/bin/env python
# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

"""
Helper that help changing the version of a tool across the repository.
"""

from __future__ import annotations

import dataclasses as dt
import enum
import glob
import re
import tomllib
from argparse import ArgumentParser
from collections.abc import Callable, Generator
from fileinput import FileInput
from pathlib import Path
from re import Pattern

import releaser  # type: ignore (pyright struggles with this when run from server folder)

ReplacementPattern = str | Callable[[str], str]

RawRegexes = list["ReplaceRegex"]

ROOT_DIR = Path(__file__).parent.parent.resolve()
VERSIONS_FILE = (Path(__file__).parent / "versions.toml").resolve()
TOOLS_VERSION: dict[Tool, str] | None = None


@dt.dataclass
class ReplaceRegex:
    regex: str
    replaced: ReplacementPattern

    def compile(self, version: str) -> tuple[Pattern[str], str]:
        regex = re.compile(self.regex)
        replace = (
            self.replaced.format(version=version)
            if isinstance(self.replaced, str)
            else self.replaced(version)
        )

        return (regex, replace)


def hide_patch_version(template: str, separator: str = ".") -> Callable[[str], str]:
    def _hide_patch_version(version: str) -> str:
        return template.format(version=separator.join(version.split(".")[:2]))

    return _hide_patch_version


def convert_to_pep440(template: str, separator: str = ".") -> Callable[[str], str]:
    def _convert_to_pep440(version: str) -> str:
        return template.format(version=releaser.Version.parse(version).to_pep440())

    return _convert_to_pep440


def only_major_version(template: str, separator: str = ".") -> Callable[[str], str]:
    def _only_major_version(version: str) -> str:
        return template.format(version=version.split(separator)[0])

    return _only_major_version


def major_minor_no_separator(template: str, separator: str = ".") -> Callable[[str], str]:
    def _major_minor_no_separator(version: str) -> str:
        return template.format(version="".join(version.split(separator)[:2]))

    return _major_minor_no_separator


PYTHON_GA_VERSION = ReplaceRegex(
    r"python-version: [0-9.]+", hide_patch_version("python-version: {version}")
)
UV_INSTALL_SCRIPT = ReplaceRegex(
    r"https://astral.sh/uv/[0-9.]+/install.sh", "https://astral.sh/uv/{version}/install.sh"
)
UV_VERSION_MARKER = ReplaceRegex(r"[0-9.]+ # marker:uv-version", "{version} # marker:uv-version")
NODE_GA_VERSION = ReplaceRegex(r"node-version: [0-9.]+", "node-version: {version}")
NODE_NVMRC_VERSION = ReplaceRegex(r"^[0-9.]+", "{version}")
WASM_PACK_GA_VERSION = ReplaceRegex(r"wasm-pack-version: [0-9.]+", "wasm-pack-version: {version}")
PYTHON_DOCKER_VERSION = ReplaceRegex(r"python:\d.\d+", hide_patch_version("python:{version}"))
PYTHON_SMALL_VERSION = ReplaceRegex(r"python\d.\d+", hide_patch_version("python{version}"))
TOML_VERSION_FIELD = ReplaceRegex(r'version = ".*"', 'version = "{version}"')
JSON_LICENSE_FIELD = ReplaceRegex(r'"license": ".*"', '"license": "{version}"')
JSON_VERSION_FIELD = ReplaceRegex(r'"version": ".*"', '"version": "{version}"')
CI_WINFSP_VERSION = ReplaceRegex(r"WINFSP_VERSION: .*", "WINFSP_VERSION: {version}")
WINFSP_RELEASE_DOWNLOAD = ReplaceRegex(
    r"winfsp/releases/download/v\d+.\d+/",
    hide_patch_version("winfsp/releases/download/v{version}/"),
)
TESTBED_VERSION = ReplaceRegex(
    r"ghcr.io/scille/parsec-cloud/parsec-testbed-server:[^\s]+",
    "ghcr.io/scille/parsec-cloud/parsec-testbed-server:{version}",
)
RUSTUP_INSTALL = ReplaceRegex(
    r"curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \| sh -s -- -y --default-toolchain [0-9.]+",
    "curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --default-toolchain {version}",
)
PARSEC_REPO_SRC_BASE_URL = ReplaceRegex(
    r"github.com/Scille/parsec-cloud/tree/v.*?/",
    "github.com/Scille/parsec-cloud/tree/v{version}/",
)
CARGO_BUSL_LICENSE = ReplaceRegex(r"license.* = .*", 'license = "BUSL-1.1"')
PYTHON_LINUX_REQUIREMENTS = ReplaceRegex(
    r"download/v.+/python-linux-requirements.txt",
    "download/v{version}/python-linux-requirements.txt",
)


@enum.unique
class Tool(enum.Enum):
    CargoDeny = "cargo-deny"
    CargoUdeps = "cargo-udeps"
    Cross = "cross"
    UV = "uv"
    License = "license"
    ServerLicense = "server_license"
    Nextest = "nextest"
    Node = "node"
    Parsec = "parsec"
    PostgreSQL = "postgres"
    Python = "python"
    Rust = "rust"
    Testbed = "testbed"
    WasmPack = "wasm-pack"
    WinFSP = "winfsp"

    def post_update_hook(self, updated_files: set[Path]) -> set[Path]:
        updated: set[Path] = set()
        match self:
            case Tool.Parsec:
                updated |= refresh_cargo_lock(updated_files)
                updated |= refresh_npm_package_lock(updated_files)
                updated |= refresh_uv_lock(updated_files)
            case Tool.License:
                updated |= refresh_npm_package_lock(updated_files)
            case _:
                pass
        return updated


def refresh_cargo_lock(updated_files: set[Path]) -> set[Path]:
    a_cargo_file_has_been_updated = any(file.name == "Cargo.toml" for file in updated_files)
    if not a_cargo_file_has_been_updated:
        return set()

    print("Refreshing Cargo.lock file...")
    cargo_lock = ROOT_DIR / "Cargo.lock"

    lines: list[str] = []
    previous_line = None
    regex, replace = TOML_VERSION_FIELD.compile(get_tool_version(Tool.Parsec))
    for line in cargo_lock.read_text().splitlines():
        if previous_line and (
            previous_line.startswith('name = "libparsec')
            or previous_line.startswith('name = "parsec')
        ):
            match = regex.search(line)
            assert match, f"Expected to find a version field after a name field in {line!r}"
            prefix = line[: match.start()]
            suffix = line[match.end() :]
            lines.append(f"{prefix}{replace}{suffix}")
        else:
            lines.append(line)
        previous_line = line

    content = ("\n".join(lines) + "\n").encode("utf8")
    cargo_lock.write_bytes(content)  # Use write_bytes to keep \n on Windows
    return {cargo_lock}


def refresh_npm_package_lock(update_files: set[Path]) -> set[Path]:
    updated: set[Path] = set()

    for file in update_files:
        if file.name != "package.json":
            continue

        lock_file = file.parent / "package-lock.json"

        print(f"Refreshing npm lock file {lock_file}...")
        input_lines = lock_file.read_text().splitlines()

        # The project's license field is the first "license" field in the file
        regex, replace = JSON_LICENSE_FIELD.compile(get_tool_version(Tool.License))
        step1_lines: list[str] = []
        found_license_count = 0
        for line in input_lines:
            match = regex.search(line)
            if match and found_license_count < 1:
                found_license_count += 1
                prefix = line[: match.start()]
                suffix = line[match.end() :]
                step1_lines.append(f"{prefix}{replace}{suffix}")
            else:
                step1_lines.append(line)
        assert found_license_count == 1, "No license field found in package.json"

        # The project's version field is present twice at the beginning of the file
        found_version_count = 0
        step2_lines: list[str] = []
        regex, replace = JSON_VERSION_FIELD.compile(get_tool_version(Tool.Parsec))
        for line in step1_lines:
            match = regex.search(line)
            if match and found_version_count < 2:
                found_version_count += 1
                prefix = line[: match.start()]
                suffix = line[match.end() :]
                step2_lines.append(f"{prefix}{replace}{suffix}")
            else:
                step2_lines.append(line)
        assert found_version_count == 2, "Expected two version fields to modify in package.json"

        content = ("\n".join(step2_lines) + "\n").encode("utf8")
        lock_file.write_bytes(content)  # Use write_bytes to keep \n on Windows
        updated.add(lock_file)

    return updated


def refresh_uv_lock(updated_files: set[Path]) -> set[Path]:
    for file in updated_files:
        if file.name != "pyproject.toml":
            continue

        lock_file = file.parent / "uv.lock"
        print(f"Refreshing uv lock file {lock_file}...")
        lines: list[str] = []
        previous_line = None
        regex, replace = TOML_VERSION_FIELD.compile(
            # Patch Parsec version in uv.lock because uv only supports PEP 440
            releaser.Version.parse(get_tool_version(Tool.Parsec)).to_pep440()
        )
        for line in lock_file.read_text().splitlines():
            if previous_line == 'name = "parsec-cloud"':
                match = regex.search(line)
                assert match, f"Expected to find a version field after a name field in {line!r}"
                prefix = line[: match.start()]
                suffix = line[match.end() :]
                lines.append(f"{prefix}{replace}{suffix}")
            else:
                lines.append(line)
            previous_line = line

        content = ("\n".join(lines) + "\n").encode("utf8")
        lock_file.write_bytes(content)  # Use write_bytes to keep \n on Windows
        return {lock_file}

    return set()


def get_tools_version() -> dict[Tool, str]:
    global TOOLS_VERSION
    if TOOLS_VERSION is None:
        with open(VERSIONS_FILE, "br") as f:
            data = tomllib.load(f)
        TOOLS_VERSION = {Tool(tool): version for tool, version in data.items()}
    return TOOLS_VERSION


def get_tool_version(tool: Tool) -> str:
    return get_tools_version()[tool]


def set_tool_version(tool: Tool, version: str) -> None:
    tools_version = get_tools_version()
    tools_version[tool] = version


@dt.dataclass(frozen=True)
class Matcher:
    includes: tuple[Path, ...] = dt.field(default_factory=tuple)
    excludes: tuple[Path, ...] = dt.field(default_factory=tuple)

    @classmethod
    def simple(cls, path: Path) -> Matcher:
        return cls(includes=(path,))

    def excludes_regex(self) -> Generator[re.Pattern[str]]:
        return (
            re.compile(glob.translate(str(exclude), recursive=True)) for exclude in self.excludes
        )

    def glob(self) -> list[Path]:
        matched = []
        excludes_regex = tuple(self.excludes_regex())

        for include in self.includes:
            include_matched = glob.glob(str(include), recursive=True)

            matched += [
                Path(match)
                for match in include_matched
                if not any(regex.match(match) for regex in excludes_regex)
            ]

        return matched


RUST_CRATE_BUSL_LICENSED = (
    ROOT_DIR / "server/Cargo.toml",
    *(
        ROOT_DIR / f"libparsec/crates/{crate}/Cargo.toml"
        for crate in ("testbed", "tests_lite", "tests_macros", "tests_fixtures")
    ),
)

FILES_WITH_VERSION_INFO: dict[Matcher, dict[Tool, RawRegexes]] = {
    Matcher.simple(ROOT_DIR / ".github/dependabot.yml"): {
        Tool.Python: [
            ReplaceRegex(
                '">=.*" # marker:python', hide_patch_version('">={version}" # marker:python')
            )
        ]
    },
    Matcher.simple(ROOT_DIR / ".github/workflows/_releaser_nightly_build.yml"): {
        Tool.Python: [PYTHON_GA_VERSION]
    },
    Matcher.simple(ROOT_DIR / ".github/workflows/ci-python.yml"): {
        Tool.UV: [UV_VERSION_MARKER],
        Tool.PostgreSQL: [
            ReplaceRegex(
                r"postgresql-version: \d+",
                only_major_version("postgresql-version: {version}"),
            )
        ],
    },
    Matcher.simple(ROOT_DIR / ".github/workflows/ci-rust.yml"): {
        Tool.CargoDeny: [ReplaceRegex(r"cargo-deny@[0-9.]+", "cargo-deny@{version}")],
        Tool.CargoUdeps: [ReplaceRegex(r"cargo-udeps@[0-9.]+", "cargo-udeps@{version}")],
        Tool.Nextest: [ReplaceRegex(r"nextest@[0-9.]+", "nextest@{version}")],
        Tool.Testbed: [TESTBED_VERSION],
        Tool.WasmPack: [ReplaceRegex(r"wasm-pack@[0-9.]+", "wasm-pack@{version}")],
        Tool.WinFSP: [CI_WINFSP_VERSION, WINFSP_RELEASE_DOWNLOAD],
    },
    Matcher.simple(ROOT_DIR / ".github/workflows/ci-web.yml"): {
        Tool.Node: [NODE_GA_VERSION],
        Tool.Testbed: [TESTBED_VERSION],
    },
    Matcher.simple(ROOT_DIR / ".github/workflows/ci.yml"): {
        Tool.Python: [PYTHON_GA_VERSION],
    },
    Matcher.simple(ROOT_DIR / ".github/workflows/ci-docs.yml"): {
        Tool.UV: [UV_VERSION_MARKER],
    },
    Matcher.simple(ROOT_DIR / ".github/workflows/_parse_version.yml"): {
        Tool.Python: [PYTHON_GA_VERSION],
    },
    Matcher.simple(ROOT_DIR / ".github/workflows/codeql.yml"): {
        Tool.UV: [UV_VERSION_MARKER],
        Tool.Node: [NODE_GA_VERSION],
    },
    Matcher.simple(ROOT_DIR / ".github/workflows/docker-server.yml"): {
        Tool.Python: [PYTHON_GA_VERSION],
    },
    Matcher.simple(ROOT_DIR / ".github/workflows/docker-testbed.yml"): {
        Tool.Python: [PYTHON_GA_VERSION],
    },
    Matcher.simple(ROOT_DIR / ".github/workflows/package-server.yml"): {
        Tool.UV: [UV_VERSION_MARKER],
    },
    Matcher.simple(ROOT_DIR / ".github/workflows/package-cli.yml"): {
        Tool.Cross: [ReplaceRegex(r"cross-version: .*", "cross-version: {version}")],
        Tool.WinFSP: [CI_WINFSP_VERSION, WINFSP_RELEASE_DOWNLOAD],
    },
    Matcher.simple(ROOT_DIR / ".github/workflows/package-desktop.yml"): {
        Tool.Node: [NODE_GA_VERSION],
        Tool.WinFSP: [CI_WINFSP_VERSION, WINFSP_RELEASE_DOWNLOAD],
    },
    Matcher.simple(ROOT_DIR / ".github/workflows/package-webapp.yml"): {
        Tool.Node: [NODE_GA_VERSION],
        Tool.WasmPack: [WASM_PACK_GA_VERSION],
    },
    Matcher.simple(ROOT_DIR / ".github/workflows/update-slack-changelog-canvas.yml"): {
        Tool.UV: [UV_VERSION_MARKER],
    },
    Matcher.simple(ROOT_DIR / "bindings/electron/package.json"): {
        Tool.License: [JSON_LICENSE_FIELD],
        Tool.Parsec: [JSON_VERSION_FIELD],
    },
    Matcher.simple(ROOT_DIR / "bindings/web/package.json"): {
        Tool.License: [JSON_LICENSE_FIELD],
        Tool.Parsec: [JSON_VERSION_FIELD],
    },
    Matcher.simple(ROOT_DIR / "cli/tests/integration/version.rs"): {
        Tool.Parsec: [ReplaceRegex(r'"parsec-cli .*", ', '"parsec-cli {version}", ')]
    },
    Matcher.simple(ROOT_DIR / "client/electron/assets/installer.nsh"): {
        Tool.WinFSP: [ReplaceRegex(r'WINFSP_VERSION ".*"', 'WINFSP_VERSION "{version}"')],
    },
    Matcher.simple(ROOT_DIR / "client/electron/scripts/before-pack.cjs"): {
        Tool.WinFSP: [
            ReplaceRegex(r"WINFSP_VERSION = '.*'", "WINFSP_VERSION = '{version}'"),
            ReplaceRegex(
                r"WINFSP_RELEASE_BRANCH = 'v.*'",
                hide_patch_version("WINFSP_RELEASE_BRANCH = 'v{version}'"),
            ),
        ]
    },
    Matcher.simple(ROOT_DIR / "client/electron/snap/snapcraft.yaml"): {
        Tool.Parsec: [ReplaceRegex(r"version: .*", "version: {version}")],
        Tool.Rust: [RUSTUP_INSTALL],
    },
    Matcher.simple(ROOT_DIR / "client/electron/assets/electron-publisher-custom.js"): {
        Tool.Parsec: [ReplaceRegex(r"VERSION = '.*';", "VERSION = '{version}';")]
    },
    Matcher.simple(ROOT_DIR / "client/electron/package.cjs"): {
        Tool.Parsec: [ReplaceRegex(r"buildVersion: '.*',", "buildVersion: '{version}',")],
    },
    Matcher.simple(ROOT_DIR / "client/electron/package.json"): {
        Tool.License: [JSON_LICENSE_FIELD],
        Tool.Parsec: [JSON_VERSION_FIELD],
    },
    Matcher.simple(ROOT_DIR / "client/electron/scripts/sign-windows-package.ps1"): {
        Tool.Node: [
            ReplaceRegex(
                r'expected_node_version = "v.*"',
                'expected_node_version = "v{version}"',
            )
        ],
    },
    Matcher.simple(ROOT_DIR / "client/package.json"): {
        Tool.License: [JSON_LICENSE_FIELD],
        Tool.Parsec: [JSON_VERSION_FIELD],
    },
    Matcher.simple(ROOT_DIR / "docs/development/guide-release-parsec.md"): {
        Tool.Python: [ReplaceRegex(r"Python .*\+", hide_patch_version("Python {version}+"))]
    },
    Matcher.simple(ROOT_DIR / "docs/development/README.md"): {
        Tool.Rust: [
            ReplaceRegex(r"Rust v[0-9.]+", "Rust v{version}"),
            RUSTUP_INSTALL,
        ],
        Tool.UV: [ReplaceRegex(r"uv >=[0-9.]+", "uv >={version}"), UV_INSTALL_SCRIPT],
        Tool.Node: [
            ReplaceRegex(r"Node [0-9.]+", "Node {version}"),
            ReplaceRegex(r"nvm install [0-9.]+", "nvm install {version}"),
            ReplaceRegex(r"nvm use [0-9.]+", "nvm use {version}"),
            ReplaceRegex(r"nvm alias default [0-9.]+", "nvm alias default {version}"),
        ],
        Tool.WasmPack: [ReplaceRegex(r"wasm-pack@[0-9.]+", "wasm-pack@{version}")],
    },
    Matcher.simple(ROOT_DIR / "docs/hosting/deployment/server-deploy.rst"): {
        Tool.PostgreSQL: [
            ReplaceRegex(r"PostgreSQL v\d+", only_major_version("PostgreSQL v{version}"))
        ],
        Tool.Python: [
            ReplaceRegex(r"- Python v[0-9.]+", hide_patch_version("- Python v{version}")),
        ],
        Tool.Parsec: [
            ReplaceRegex(
                r"--branch v.+ ",
                "--branch v{version} ",
            ),
            PYTHON_LINUX_REQUIREMENTS,
        ],
    },
    Matcher.simple(ROOT_DIR / "docs/hosting/deployment/webapp/index.rst"): {
        Tool.Parsec: [
            ReplaceRegex(
                r"download/v.+/parsec-web-.+\.zip", "download/v{version}/parsec-web-{version}.zip"
            )
        ],
    },
    Matcher.simple(ROOT_DIR / "docs/hosting/deployment/parsec-server.docker.yaml"): {
        Tool.Parsec: [
            ReplaceRegex(
                r"ghcr.io/scille/parsec-cloud/parsec-server:.+$",
                "ghcr.io/scille/parsec-cloud/parsec-server:{version}",
            )
        ],
        Tool.PostgreSQL: [
            ReplaceRegex(
                r"image: postgres:\d+.\d+-alpine",
                hide_patch_version("image: postgres:{version}-alpine"),
            )
        ],
    },
    Matcher.simple(ROOT_DIR / "docs/hosting/upgrades/base-steps.rst"): {
        Tool.Parsec: [PYTHON_LINUX_REQUIREMENTS]
    },
    Matcher.simple(ROOT_DIR / "docs/hosting/custom-branding.rst"): {
        Tool.Parsec: [PARSEC_REPO_SRC_BASE_URL]
    },
    Matcher.simple(ROOT_DIR / "docs/cli/install-cli.rst"): {
        Tool.Parsec: [
            ReplaceRegex(
                r".. _Parsec CLI: https://github.com/Scille/parsec-cloud/releases/download/v.*/parsec-cli_.*_linux-x86_64-musl",
                ".. _Parsec CLI: https://github.com/Scille/parsec-cloud/releases/download/v{version}/parsec-cli_{version}_linux-x86_64-musl",
            ),
            ReplaceRegex(
                r"parsec-cli_.*_linux-x86_64-musl",
                "parsec-cli_{version}_linux-x86_64-musl",
            ),
            ReplaceRegex(r"replace:: ``parsec-cli .*``", "replace:: ``parsec-cli {version}``"),
        ]
    },
    Matcher.simple(ROOT_DIR / "docs/conf.py"): {
        Tool.Parsec: [ReplaceRegex(r'version = ".*"', 'version = "{version}"')]
    },
    Matcher.simple(ROOT_DIR / "docs/pyproject.toml"): {
        Tool.Python: [
            ReplaceRegex(r'^requires-python = "~=.*"', 'requires-python = "~={version}"')
        ],
        Tool.License: [ReplaceRegex(r'^license = *".*"', 'license = "{version}"')],
    },
    Matcher.simple(ROOT_DIR / "libparsec/version"): {
        Tool.Parsec: [ReplaceRegex(r"^.*$", "{version}")]
    },
    Matcher.simple(ROOT_DIR / "LICENSE-BUSL"): {
        Tool.Parsec: [
            ReplaceRegex(r"^Licensed Work:  Parsec v.*$", "Licensed Work:  Parsec v{version}")
        ]
    },
    Matcher.simple(ROOT_DIR / "misc/versions.toml"): {
        tool: [ReplaceRegex(rf'^{tool.value} = ".*"', f'{tool.value} = "{{version}}"')]
        for tool in Tool
    },
    Matcher.simple(ROOT_DIR / "misc/setup-rust.sh"): {
        Tool.Rust: [RUSTUP_INSTALL],
    },
    Matcher.simple(ROOT_DIR / "server/packaging/server/in-docker-build.sh"): {
        Tool.Rust: [RUSTUP_INSTALL],
        Tool.UV: [UV_INSTALL_SCRIPT],
    },
    Matcher.simple(ROOT_DIR / "server/packaging/server/server.dockerfile"): {
        Tool.Python: [PYTHON_DOCKER_VERSION]
    },
    Matcher.simple(ROOT_DIR / "server/packaging/testbed-server/in-docker-build.sh"): {
        Tool.Rust: [RUSTUP_INSTALL],
        Tool.Python: [PYTHON_SMALL_VERSION],
        Tool.UV: [UV_INSTALL_SCRIPT],
    },
    Matcher.simple(ROOT_DIR / "server/packaging/testbed-server/README.md"): {
        Tool.Testbed: [TESTBED_VERSION],
    },
    Matcher.simple(ROOT_DIR / "server/packaging/testbed-server/testbed-server.dockerfile"): {
        Tool.Python: [PYTHON_DOCKER_VERSION]
    },
    Matcher.simple(ROOT_DIR / "server/parsec/_version.py"): {
        Tool.Parsec: [ReplaceRegex(r'^__version__ = ".*"$', '__version__ = "{version}"')]
    },
    Matcher.simple(ROOT_DIR / "server/pyproject.toml"): {
        Tool.Python: [
            ReplaceRegex(
                r'"Programming Language :: Python :: .*"',
                hide_patch_version('"Programming Language :: Python :: {version}"'),
            ),
            ReplaceRegex(r'^requires-python = "~=.*"', 'requires-python = "~={version}"'),
            ReplaceRegex(
                r'build = "cp\d+-{manylinux,macos,win}\*"',
                hide_patch_version('build = "cp{version}-{{manylinux,macos,win}}*"', separator=""),
            ),
            ReplaceRegex(
                'pythonVersion = ".*"', hide_patch_version(r'pythonVersion = "{version}"')
            ),
        ],
        Tool.Parsec: [
            ReplaceRegex(r'^version = ".*"$', convert_to_pep440('version = "{version}"'))
        ],
        Tool.ServerLicense: [ReplaceRegex(r'^license = *".*"', 'license = "{version}"')],
    },
    Matcher.simple(ROOT_DIR / ".nvmrc"): {
        Tool.Node: [NODE_NVMRC_VERSION],
    },
    Matcher.simple(ROOT_DIR / ".pre-commit-config.yaml"): {
        Tool.Rust: [ReplaceRegex(r"rust: [0-9.]+", "rust: {version}")],
        Tool.Node: [ReplaceRegex(r"node: [0-9.]+", "node: {version}")],
    },
    Matcher.simple(ROOT_DIR / ".readthedocs.yml"): {
        Tool.Python: [ReplaceRegex(r'python: "[0-9.]+"', hide_patch_version('python: "{version}"'))]
    },
    Matcher.simple(ROOT_DIR / ".ruff.toml"): {
        Tool.Python: [
            ReplaceRegex(
                r'target-version = "py[0-9]+"',
                major_minor_no_separator('target-version = "py{version}"'),
            )
        ]
    },
    Matcher.simple(ROOT_DIR / "rust-toolchain.toml"): {
        Tool.Rust: [ReplaceRegex(r'channel = ".*"', 'channel = "{version}"')]
    },
    # Cargo workspace members should use the license value defined in the root cargo manifest
    # But special case for "tests" crate that are licensed using BUSL-1.1
    Matcher(includes=RUST_CRATE_BUSL_LICENSED): {
        Tool.License: [ReplaceRegex(r"license.* = .*", 'license = "BUSL-1.1"')]
    },
    Matcher(includes=(ROOT_DIR / "*/**/Cargo.toml",), excludes=RUST_CRATE_BUSL_LICENSED): {
        Tool.License: [ReplaceRegex(r"license.workspace = true", "license.workspace = true")]
    },
    Matcher.simple(ROOT_DIR / "Cargo.toml"): {
        Tool.License: [ReplaceRegex(r'license = ".*"', 'license = "{version}"')],
        Tool.Parsec: [
            ReplaceRegex(
                r'^version = ".*" # __PARSEC_VERSION__$',
                'version = "{version}" # __PARSEC_VERSION__',
            )
        ],
    },
}


@dt.dataclass
class VersionUpdateResult:
    errors: list[str]
    updated: set[Path]


def check_tool_version(
    filename: Path, raw_regexes: RawRegexes, version: str
) -> VersionUpdateResult:
    try:
        regexes = compile_regexes(raw_regexes, version)
    except re.error:
        raise ValueError(f"Failed to compile regexes for file `{filename}`")
    matched = {regex[0].pattern: False for regex in regexes}
    errors: list[str] = []

    for line_nu, line in enumerate(filename.read_text().splitlines()):
        for regex, expected_line in regexes:
            res = regex.search(line)
            if res is not None:
                matched[regex.pattern] = True
                matched_part = res.group(0)
                if matched_part != expected_line:
                    effective_line = line_nu + 1
                    effective_col_start = res.start(0) + 1
                    errors.append(
                        f"{filename}:{effective_line}:{effective_col_start}: Wrong version detected, got `{matched_part}` but expected `{expected_line}`"
                    )

    errors += does_every_regex_where_used(filename, matched)
    return VersionUpdateResult(
        errors,
        set(),  # No file are updated in check mode
    )


def update_tool_version(
    filename: Path, raw_regexes: RawRegexes, version: str
) -> VersionUpdateResult:
    try:
        regexes = compile_regexes(raw_regexes, version)
    except re.error:
        raise ValueError(f"Failed to compile regexes for file `{filename}`")
    matched = {regex[0].pattern: False for regex in regexes}
    updated: set[Path] = set()

    with FileInput(filename, inplace=True, encoding="utf-8") as f:
        for old_line in f:
            line = old_line
            for regex, replaced_line in regexes:
                line, substitution_count = regex.subn(replaced_line, line, count=1)
                if substitution_count >= 1:
                    matched[regex.pattern] = True
                    if line != old_line:
                        updated.add(filename)
            print(line, end="")

    return VersionUpdateResult(does_every_regex_where_used(filename, matched), updated)


def compile_regexes(regexes: RawRegexes, version: str) -> list[tuple[Pattern[str], str]]:
    return [regex.compile(version) for regex in regexes]


def does_every_regex_where_used(filename: Path, have_matched: dict[str, bool]) -> list[str]:
    errors: list[str] = []
    for pattern, matched in have_matched.items():
        if not matched:
            errors.append(f"{filename}: Regex `{pattern}` found no matches")

    return errors


def check_tool(tool: Tool, update: bool) -> VersionUpdateResult:
    version = get_tool_version(tool)
    update_res = VersionUpdateResult([], set())

    for glob_path, tools_in_file in FILES_WITH_VERSION_INFO.items():
        regexes = tools_in_file.get(tool, None)
        if regexes is None:
            continue

        matched_files = glob_path.glob()
        if not matched_files:
            update_res.errors.append(f"No match with regex `{glob_path}`")
            continue

        for file in map(Path, matched_files):
            if update:
                res = update_tool_version(file, regexes, version)
                update_res.errors += res.errors
                update_res.updated.update(res.updated)
            else:
                update_res.errors += check_tool_version(file, regexes, version).errors

    if not update_res.errors and update_res.updated:
        update_res.updated |= tool.post_update_hook(update_res.updated)

    return update_res


if __name__ == "__main__":
    parser = ArgumentParser("version_updater")
    parser.add_argument(
        "--tool",
        choices=[e.value for e in Tool],
        help="Check or Update for the specific tool, if no provided it will check for all tools",
    )
    parser.add_argument(
        "--version",
        help="Overwrite the configured version of the tool (must be used with --tool)",
        type=str,
        default=None,
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check only for the version, no change will be done",
    )
    args = parser.parse_args()
    failed = False

    errors: list[str] = []

    if args.tool is not None:
        tool = Tool(args.tool)
        if args.version is not None:
            set_tool_version(tool, args.version)

        errors += check_tool(tool, update=not args.check).errors
    else:
        if args.version is not None:
            raise SystemExit("Parameter --version requires --tool to be set")
        for tool in Tool:
            errors += check_tool(tool, update=not args.check).errors

    if errors:
        raise SystemExit("\n".join(errors))
