# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from pathlib import Path

import httpx
from httpx import ASGITransport, AsyncClient

from parsec._parsec import (
    DateTime,
    DeviceID,
    OrganizationID,
    RealmNameCertificate,
    VlobID,
)
from parsec.asgi import app_factory
from parsec.events import EVENT_VLOB_MAX_BLOB_SIZE, EventVlob

from .common import Backend, MinimalorgRpcClients


async def test_main_page(client: httpx.AsyncClient) -> None:
    response = await client.get("http://parsec.invalid/")
    assert response.status_code == 200
    assert "Parsec server is running!" in response.text


async def test_404(client: httpx.AsyncClient) -> None:
    response = await client.get("http://parsec.invalid/unknown")
    assert response.status_code == 404
    assert "The page you requested does not exist." in response.text


async def test_static(client: httpx.AsyncClient) -> None:
    favicon_name = next(
        (Path(__file__).parent.parent / "parsec/static/").glob("favicon-*.ico")
    ).name
    response = await client.get(f"http://parsec.invalid/static/{favicon_name}")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "max-age=31536000, public, immutable"
    assert response.content.startswith(b"\x89PNG")


async def test_static_404(client: httpx.AsyncClient) -> None:
    response = await client.get("http://parsec.invalid/static/unknown")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}


async def test_cors(backend: Backend) -> None:
    app = app_factory(backend, cors_allow_origins=["https://parsec.invalid"])
    async with AsyncClient(transport=ASGITransport(app=app)) as client:
        # CORS headers are set by a middleware, so any route can be used
        rep = await client.get(
            "http://parsec.invalid/", headers={"Origin": "https://parsec.invalid"}
        )
        assert rep.status_code == 200
        assert rep.headers["Access-Control-Allow-Origin"] == "https://parsec.invalid"
        assert (
            rep.headers["Access-Control-Expose-Headers"]
            == "X-App-Server, Api-Version, Supported-Api-Versions"
        )

        rep = await client.options(
            "http://parsec.invalid/",
            headers={
                "Origin": "https://parsec.invalid",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "api-version",
            },
        )
        assert rep.status_code == 200
        assert rep.headers["Access-Control-Allow-Methods"] == "OPTIONS, GET, POST, PATCH"
        assert rep.headers["Access-Control-Max-Age"] == "600"
        assert rep.headers["Access-Control-Allow-Origin"] == "https://parsec.invalid"
        assert (
            rep.headers["Access-Control-Allow-Headers"]
            == "Accept, Accept-Language, Api-Version, Authorization, Content-Language, Content-Type, Last-Event-ID, User-Agent"
        )

        # Also test request from a not allowed origin

        rep = await client.get("http://parsec.invalid/", headers={"Origin": "https://evil.invalid"})
        assert rep.status_code == 200
        assert "Access-Control-Allow-Origin" not in rep.headers

        rep = await client.options(
            "http://parsec.invalid/", headers={"Origin": "https://evil.invalid"}
        )
        assert rep.status_code == 405
        assert "Access-Control-Allow-Origin" not in rep.headers


# Currently only format version v0 is supported in production, however
# we used to have a vFF format for dev purpose that disabled zstd compression.
# Hence this test that ensures v0 format is still the main format used when
# doing serialization !
def test_serialization_uses_v0_format(minimalorg: MinimalorgRpcClients):
    now = DateTime.now()
    data = RealmNameCertificate(
        author=minimalorg.alice.device_id,
        timestamp=now,
        realm_id=VlobID.new(),
        key_index=1,
        encrypted_name=b"foo",
    )
    signed = data.dump_and_sign(minimalorg.alice.signing_key)
    # In this test we don't care about the signature, so remove it...
    serialized = minimalorg.alice.signing_key.verify_key.verify(signed)
    # ...what we care about is the serialization format version
    assert serialized[0] == 0x00
    # Format v0 uses Zstd compression, so we should find its magic header number
    # Magic number is 4 Bytes, little-endian format. Value : 0xFD2FB528
    # see https://github.com/facebook/zstd/blob/dev/doc/zstd_compression_format.md#zstandard-frames
    assert serialized[1:5] == b"\x28\xb5\x2f\xfd"


def test_vlob_event_max_size_compatible_with_postgresql_notify(minimalorg: MinimalorgRpcClients):
    big_ts = DateTime.from_rfc3339("9999-12-31T12:59:59.999999Z")
    event = EventVlob(
        organization_id=OrganizationID("o" * 32),
        author=DeviceID.new(),
        realm_id=VlobID.new(),
        timestamp=big_ts,
        vlob_id=VlobID.new(),
        version=2**32 - 1,
        blob=b"x" * EVENT_VLOB_MAX_BLOB_SIZE,
        last_common_certificate_timestamp=big_ts,
        last_realm_certificate_timestamp=big_ts,
    )
    dumped = event.dump_as_apiv5_sse_payload()
    assert len(dumped) < 8000
