# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import pytest

from parsec._parsec import DateTime
from parsec.webhooks import generate_signature_header
from tests.common.webhook import verify_signature


def test_ok():
    key = bytes.fromhex("0218fe4a60f3e42284da5d440d299a46c23761f1864385f7429f552f19f1a4aa")
    now = DateTime.now()
    data = b"hello world"
    header_value = generate_signature_header(key, now, data)
    valid, signature_date = verify_signature(key, header_value.encode(), data)

    assert valid
    assert signature_date == now

    valid, signature_date = verify_signature(
        key,
        header_value.encode(),
        # H is now uppercase
        b"Hello world",
    )
    assert not valid
    assert signature_date == now


@pytest.mark.parametrize(
    "header_value",
    [
        pytest.param(
            b"HMAC-SHA256=mcPkfiO/OoIIqVMAqtYzPlvDGE5pc/OVgv6Fjr7TwIo=", id="missing-timestamp"
        ),
        pytest.param(b"t=1797242653910199", id="missing-signature"),
    ],
)
def test_invalid_header(header_value: bytes):
    key = bytes.fromhex("0218fe4a60f3e42284da5d440d299a46c23761f1864385f7429f552f19f1a4aa")

    valid, date = verify_signature(key, header_value, b"hello world")

    assert not valid
    assert date is None
