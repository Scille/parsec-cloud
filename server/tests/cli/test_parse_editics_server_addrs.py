# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

import pytest
from click import BadParameter

from parsec._parsec import ParsecAddr
from parsec.cli.run import _parse_editics_server_addrs


@pytest.mark.parametrize("kind", ("none", "single_addr", "multi_addr"))
def test_parse_ok(kind: str) -> None:
    match kind:
        case "none":
            raw_param = None
            expected = set()

        case "single_addr":
            raw_param = "parsec3://editics.parsec.invalid"
            expected = {ParsecAddr.from_url("parsec3://editics.parsec.invalid")}

        case "multi_addr":
            raw_param = "parsec3://editics1.parsec.invalid,parsec3://editics2.parsec.invalid,parsec3://editics3.parsec.invalid,"
            expected = {
                ParsecAddr.from_url("parsec3://editics1.parsec.invalid"),
                ParsecAddr.from_url("parsec3://editics2.parsec.invalid"),
                ParsecAddr.from_url("parsec3://editics3.parsec.invalid"),
            }

        case unknown:
            assert False, unknown

    assert _parse_editics_server_addrs(raw_param) == expected


@pytest.mark.parametrize("kind", ("http", "parsec", "parsec3_and_parsec"))
def test_parse_bad_scheme(kind: str) -> None:
    match kind:
        case "http":
            raw_param = "http://editics.parsec.invalid"

        case "parsec":
            raw_param = "parsec://editics.parsec.invalid"

        case "parsec3_and_parsec":
            raw_param = "parsec3://good.parsec.invalid,parsec://bad.parsec.invalid"

        case unknown:
            assert False, unknown

    with pytest.raises(BadParameter, match="Invalid URL scheme, expected `parsec3`"):
        _parse_editics_server_addrs(raw_param)
