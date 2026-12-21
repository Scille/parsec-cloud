# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import pytest

from parsec._parsec import (
    AdvisoryDeviceFilePrimaryProtection,
    AdvisoryDeviceFileProtection,
    anonymous_server_cmds,
)
from parsec._version import __version__ as parsec_version
from parsec.config import AccountConfig, CryptpadConfig, OpenBaoAuthConfig, OpenBaoConfig
from tests.common import AnonymousServerRpcClient, Backend, HttpCommonErrorsTester


@pytest.mark.parametrize("kind", ("default", "custom", "with_advisory_device_file_protection"))
async def test_anonymous_server_server_config_ok(
    backend: Backend,
    anonymous_server: AnonymousServerRpcClient,
    kind: str,
) -> None:
    v_major, v_minor, _ = parsec_version.split(".", 2)
    server_version = f"parsec/{v_major}.{v_minor}"

    match kind:
        case "default":
            expected_rep = anonymous_server_cmds.latest.server_config.RepOk(
                account=anonymous_server_cmds.latest.server_config.AccountConfig.DISABLED,
                organization_bootstrap=anonymous_server_cmds.latest.server_config.OrganizationBootstrapConfig.WITH_BOOTSTRAP_TOKEN,
                cryptpad=anonymous_server_cmds.latest.server_config.CryptPadConfigDisabled(),
                openbao=anonymous_server_cmds.latest.server_config.OpenBaoConfigDisabled(),
                advisory_device_file_protection=[],
                server_version=server_version,
            )

        case "custom":
            backend.config.organization_spontaneous_bootstrap = True
            backend.config.account_config = AccountConfig.ENABLED_WITH_VAULT
            backend.config.cryptpad_config = CryptpadConfig(
                server_url="https://cryptpad.parsec.invalid",
            )
            backend.config.openbao_config = OpenBaoConfig(
                server_url="https://openbao.parsec.invalid",
                secret_mount_path="secret",
                transit_mount_path="transit",
                auths=[
                    OpenBaoAuthConfig(
                        id="HEXAGONE",
                        mount_path="auth/hexagone",
                        name="Hexagone",
                        help_link=None,
                        icon=None,
                    ),
                    OpenBaoAuthConfig(
                        id="PRO_CONNECT",
                        mount_path="auth/pro_connect",
                        name="ProConnect",
                        help_link="https://proconnect.parsec.invalid/help",
                        icon="https://proconnect.parsec.invalid/icon.svg",
                    ),
                ],
            )

            expected_rep = anonymous_server_cmds.latest.server_config.RepOk(
                account=anonymous_server_cmds.latest.server_config.AccountConfig.ENABLED_WITH_VAULT,
                organization_bootstrap=anonymous_server_cmds.latest.server_config.OrganizationBootstrapConfig.SPONTANEOUS,
                cryptpad=anonymous_server_cmds.latest.server_config.CryptPadConfigEnabled(
                    server_url="https://cryptpad.parsec.invalid"
                ),
                openbao=anonymous_server_cmds.latest.server_config.OpenBaoConfigEnabled(
                    server_url="https://openbao.parsec.invalid",
                    secret=anonymous_server_cmds.latest.server_config.OpenBaoSecretConfigKV2(
                        "secret"
                    ),
                    transit_mount_path="transit",
                    auths=[
                        anonymous_server_cmds.latest.server_config.OpenBaoAuthConfig(
                            id="HEXAGONE",
                            mount_path="auth/hexagone",
                            name="Hexagone",
                            help_link=None,
                            icon=None,
                        ),
                        anonymous_server_cmds.latest.server_config.OpenBaoAuthConfig(
                            id="PRO_CONNECT",
                            mount_path="auth/pro_connect",
                            name="ProConnect",
                            help_link="https://proconnect.parsec.invalid/help",
                            icon="https://proconnect.parsec.invalid/icon.svg",
                        ),
                    ],
                ),
                advisory_device_file_protection=[],
                server_version=server_version,
            )

        case "with_advisory_device_file_protection":
            backend.config.advisory_device_file_protection = (
                AdvisoryDeviceFileProtection(
                    primary=AdvisoryDeviceFilePrimaryProtection.PASSWORD, with_totp=True
                ),
                AdvisoryDeviceFileProtection(
                    primary=AdvisoryDeviceFilePrimaryProtection.PKI, with_totp=False
                ),
            )

            expected_rep = anonymous_server_cmds.latest.server_config.RepOk(
                account=anonymous_server_cmds.latest.server_config.AccountConfig.DISABLED,
                organization_bootstrap=anonymous_server_cmds.latest.server_config.OrganizationBootstrapConfig.WITH_BOOTSTRAP_TOKEN,
                cryptpad=anonymous_server_cmds.latest.server_config.CryptPadConfigDisabled(),
                openbao=anonymous_server_cmds.latest.server_config.OpenBaoConfigDisabled(),
                advisory_device_file_protection=["PASSWORD+TOTP", "PKI"],
                server_version=server_version,
            )

        case unknown:
            assert False, unknown

    rep = await anonymous_server.server_config()
    assert rep == expected_rep


async def test_anonymous_server_server_config_http_common_errors(
    anonymous_server: AnonymousServerRpcClient,
    anonymous_server_http_common_errors_tester: HttpCommonErrorsTester,
) -> None:
    async def do():
        await anonymous_server.server_config()

    await anonymous_server_http_common_errors_tester(do)
