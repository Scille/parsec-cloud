# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from parsec import __version__ as parsec_version
from parsec._parsec import authenticated_cmds
from tests.common import Backend, CoolorgRpcClients, HttpCommonErrorsTester, MinimalorgRpcClients


async def test_authenticated_server_version_ok(
    minimalorg: MinimalorgRpcClients, backend: Backend
) -> None:
    rep = await minimalorg.alice.server_version()
    assert rep == authenticated_cmds.latest.server_version.RepOk(version=parsec_version)


async def test_authenticated_server_version_http_common_errors(
    coolorg: CoolorgRpcClients, authenticated_http_common_errors_tester: HttpCommonErrorsTester
) -> None:
    async def do():
        await coolorg.alice.server_version()

    await authenticated_http_common_errors_tester(do)
