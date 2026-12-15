# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from pathlib import Path
from typing import IO

import pytest

try:
    import fcntl
except ModuleNotFoundError:  # Not available on Windows
    fcntl = None
import subprocess
import sys
from contextlib import contextmanager
from time import sleep

import anyio

# Required because the top-level module of anyio does not correctly load the submodule to_thread
# see https://github.com/microsoft/pyright/issues/10912
import anyio.to_thread
import click
from click.testing import CliRunner, Result

from parsec.cli import cli

# TODO
# from tests.common import (
#     LocalDevice,
#     asgi_app_handle_client_factory,
# )


# Resolve server dir (assuming tests/cli/common.py is 2 levels below)
SERVER_DIR = str(Path(__file__).resolve().parents[2])

CWD = Path(__file__).resolve().parents[1]

# Starting parsec cli as a new subprocess can be very slow (typically a couple
# of seconds on my beafy machine !), so we use an unusually large value here to
# avoid issues in the CI.
SUBPROCESS_TIMEOUT = 30


# Helper to set up cli runtime environment
def _build_env(extra_env: dict[str, str] | None = None) -> dict[str, str]:
    existing_pythonpath = os.environ.get("PYTHONPATH", "")
    pythonpath = (
        f"{SERVER_DIR}{os.pathsep}{existing_pythonpath}" if existing_pythonpath else SERVER_DIR
    )
    return {
        **os.environ.copy(),
        "DEBUG": "true",
        "PYTHONPATH": pythonpath,
        **(extra_env or {}),
    }


def _short_cmd(cmd: str) -> str:
    if len(cmd) < 40:
        return cmd
    else:
        return f"{cmd[:40]}…"


class LiveStream:
    def __init__(self, stream: IO[bytes]):
        self.stream = stream
        self._already_read_data = ""

    def read(self) -> str:
        new_data = self.stream.read()
        if new_data is not None:
            self._already_read_data += new_data.decode()
        return self._already_read_data


class LivePopen(subprocess.Popen[bytes]):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        assert self.stdout is not None
        assert self.stderr is not None
        self.live_stdout = LiveStream(self.stdout)
        self.live_stderr = LiveStream(self.stderr)

    def wait_for(self, wait_txt: str) -> str:
        for _ in range(SUBPROCESS_TIMEOUT * 10):
            sleep(0.1)
            stdout = self.live_stdout.read()
            if wait_txt in stdout:
                return stdout
        raise AssertionError("Too slow")

    def wait_for_regex(self, regex: str, stderr: bool = False) -> re.Match[str]:
        for _ in range(SUBPROCESS_TIMEOUT * 10):
            sleep(0.1)
            output = self.live_stderr.read() if stderr else self.live_stdout.read()
            match = re.search(regex, output, re.MULTILINE)
            if match:
                return match
        raise AssertionError("Too slow")


@contextmanager
def cli_running(cmd: str, wait_for: str | None = None, env: dict[str, str] | None = None):
    if fcntl is None:
        # since this is used in tests, we can skip instead of raising a standard exception
        # so Windows test runs skip those tests rather than failing
        pytest.skip("cli_running requires fcntl, which is not supported on Windows")

    # Use sys.executable instead of "python" to stay in the active virtualenv
    # Note that using a list also safely handles Windows or macOS paths to sys.executable that
    # might contain spaces, whereas string concatenation followed by .split() would break them.
    cooked_cmd = [sys.executable, "-m", "parsec", *cmd.split()]
    env = _build_env(env)
    p = LivePopen(
        cooked_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.PIPE,
        cwd=CWD,
        env=env,
    )
    # Turn stdin/stdout/stderr non-blocking
    for stream in [p.stdin, p.stdout, p.stderr]:
        assert stream is not None
        fl = fcntl.fcntl(stream, fcntl.F_GETFL)
        fcntl.fcntl(stream, fcntl.F_SETFL, fl | os.O_NONBLOCK)
    try:
        if wait_for:
            printed_len = 0
            for _ in range(SUBPROCESS_TIMEOUT * 10):  # 10ms sleep steps
                if p.poll() is not None:
                    raise RuntimeError("Command exited before we found 'wait_for' in output")
                full_out = p.live_stdout.read()
                if len(full_out) > printed_len:
                    print(full_out[printed_len:], end="")
                    printed_len = len(full_out)
                if wait_for in full_out:
                    break
                sleep(0.1)
            else:
                raise RuntimeError("Command took too much time to start")

        yield p

    finally:
        print(f"**************************** TERM to {p.pid} ({_short_cmd(cmd)})")
        # Use SIGKILL to ensure we skip the gracious shutdown entirely (otherwise
        # any pending connection remaining from the test would lead to wait until
        # the graceful shutdown timeouts).
        p.kill()
        p.wait()
        print(p.live_stdout.read())
        print(p.live_stderr.read())


async def cli_invoke_in_thread(
    cmd: str | Sequence[str],
    runner: CliRunner | None = None,
    input: str | None = None,
    env: dict[str, str] | None = None,
    command: click.Command = cli,
) -> Result:
    runner = runner or CliRunner()
    # We must run the command from another thread given it will create it own asyncio loop
    # Pass DEBUG environment variable for better output on crash
    return await anyio.to_thread.run_sync(
        lambda: runner.invoke(command, cmd, input=input, env={"DEBUG": "1", **(env or {})})
    )
