# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

import pytest
from click.testing import CliRunner

from tests.cli.common import cli_invoke_in_thread


@pytest.mark.postgresql
async def test_human_accesses():
    runner = CliRunner()

    cmd = "human_accesses --db MOCKED --with-testbed coolorg --organization CoolorgOrgTemplate"
    result = await cli_invoke_in_thread(cmd, runner)
    assert result.exit_code == 0
    assert "Found 3 result(s)" in result.output

    result = await cli_invoke_in_thread(cmd + " --filter alice", runner)
    assert result.exit_code == 0
    assert "Found 1 result(s)" in result.output
