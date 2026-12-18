# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator, AsyncIterable, Awaitable, Callable, Iterable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path
from struct import pack, unpack_from
from typing import Any
from uuid import uuid4

import anyio
import httpx_sse
import py_mini_racer
import pytest
from py_mini_racer import JSPromise
from pydantic import BaseModel

from parsec._parsec import VlobID
from parsec.components.auth import AuthenticatedToken
from parsec.editics_protocol import (
    EDITICS_API_VERSION,
    EditicsClientEvent,
    EditicsParticipantSessionID,
    EditicsServerEvent,
    EditicsServerEventAdapter,
    EditicsServerEventParsecAssignPersist,
    EditicsServerEventParsecInitialContentUploaded,
    EditicsServerEventParsecPersisted,
    EditicsTimestampMs,
)
from tests.common.backend import Backend
from tests.common.client import AuthenticatedRpcClient, CoolorgRpcClients, RpcTransportError

type EditicsSessionSendClientEvent = Callable[[EditicsClientEvent], Awaitable[BaseModel | None]]

INITIAL_CONTENT_MEDIA_TYPE = "application/vnd.parsec.bundled-initial-content"


def pack_initial_content_bundle(key_index: int, parts: list[bytes]) -> bytes:
    """
    Wire format of the initial content bundle:

        bundle = <key_index as u32 big endian> + <part 0> + <part 1> + ...
        part = <part size as u32 big endian> + <part ciphertext>
    """
    return pack("!I", key_index) + b"".join(pack("!I", len(part)) + part for part in parts)


def unpack_initial_content_bundle(body: bytes) -> tuple[int, list[bytes]]:
    """
    Reverse of `pack_initial_content_bundle` (the server is trusted, so no
    validation of the outer envelope is done here).
    """
    (key_index,) = unpack_from("!I", body, 0)
    parts = []
    offset = 4
    while offset < len(body):
        (part_size,) = unpack_from("!I", body, offset)
        offset += 4
        parts.append(body[offset : offset + part_size])
        offset += part_size
    return (key_index, parts)


class EditicsSessionClient:
    """
    Connect to the server to join an editics session.
    """

    def __init__(
        self,
        backend: Backend,
        who: AuthenticatedRpcClient,
        realm_id: VlobID,
        document_id: VlobID,
        participant_session_id: EditicsParticipantSessionID | None = None,
        server_url: str | None = None,
    ):
        self.raw_client = who.raw_client
        self.realm_id = realm_id
        self.document_id = document_id

        token = AuthenticatedToken.generate_raw(
            device_id=who.device_id,
            timestamp=who.now_factory(),
            key=who.signing_key,
            scope=f"editics/{realm_id.hex}/{document_id.hex}".encode(),
        )
        authorization = f"Bearer {token.decode()}"

        if server_url is None:
            netloc = backend.editics.get_sharding_netloc_for_document(
                who.organization_id, realm_id, document_id
            )
            assert netloc is not None
            server_url = f"http://{netloc}"

        # `base_url`/`base_params`/`base_headers` are public so the tests can
        # easily craft their own raw requests toward the editics routes.
        self.base_url = f"{server_url.rstrip('/')}/authenticated/{who.organization_id}/editics/{realm_id.hex}/{document_id.hex}"
        self.base_params = {"psid": participant_session_id or uuid4().hex}
        self.base_headers = {
            "Authorization": authorization,
            "Api-Version": str(EDITICS_API_VERSION),
        }

        self._sse_event_source_iter = None

    @property
    def participant_session_id(self) -> str:
        return self.base_params["psid"]

    @asynccontextmanager
    async def listen(
        self,
    ) -> AsyncGenerator[None, None]:
        """
        Open the editics SSE + RPC connection for an editics session.

        Yields `(send_client_event, sse_listen_server_events)`
        """
        assert self._sse_event_source_iter is None

        async with httpx_sse.aconnect_sse(
            self.raw_client,
            "GET",
            f"{self.base_url}/listen",
            params=self.base_params,
            headers={
                **self.base_headers,
                "Accept": "text/event-stream",
            },
        ) as sse_event_source:
            self._sse_event_source_iter = sse_event_source.aiter_sse()
            try:
                yield
            finally:
                self._sse_event_source_iter = None

    async def upload_initial_content(self, key_index: int, parts: list[bytes]) -> None:
        rep = await self.raw_client.post(
            f"{self.base_url}/initial_content",
            params=self.base_params,
            headers={
                **self.base_headers,
                "Content-Type": INITIAL_CONTENT_MEDIA_TYPE,
            },
            content=pack_initial_content_bundle(key_index, parts),
        )
        match rep.status_code:
            case 204:
                return None
            case _:
                raise RpcTransportError(rep)

    async def fetch_initial_content(self) -> tuple[int, list[bytes]]:
        rep = await self.raw_client.get(
            f"{self.base_url}/initial_content",
            params=self.base_params,
            headers={
                **self.base_headers,
                "Accept": "application/octet-stream",
            },
        )
        match rep.status_code:
            case 200:
                assert rep.headers["Content-Type"] == INITIAL_CONTENT_MEDIA_TYPE
                return unpack_initial_content_bundle(await rep.aread())
            case _:
                raise RpcTransportError(rep)

    async def send(self, event: EditicsClientEvent) -> EditicsServerEvent | None:
        match await self.send_event_raw(event.model_dump_json()):
            case None:
                return None
            case raw_server_event:
                return EditicsServerEventAdapter.validate_json(raw_server_event)

    async def send_event_raw(
        self, raw_event: str | bytes | Iterable[bytes] | AsyncIterable[bytes]
    ) -> str | None:
        "Take and return the events in JSON encoded format"

        rep = await self.raw_client.post(
            f"{self.base_url}/send",
            params=self.base_params,
            headers={
                **self.base_headers,
                "Content-Type": "application/json",
            },
            content=raw_event,
        )
        match rep.status_code:
            case 200:
                return rep.text
            case 204:
                return None
            case _:
                raise RpcTransportError(rep)

    async def recv(self) -> EditicsServerEvent:
        raw_event = await self.recv_raw()
        return EditicsServerEventAdapter.validate_json(raw_event)

    async def recv_raw(self) -> str:
        "Returns the event in JSON encoded format"
        assert self._sse_event_source_iter is not None
        while True:
            sse = await self._sse_event_source_iter.__anext__()
            if sse.event == "keepalive":
                continue
            if not sse.data:
                continue
            return sse.data  # Expected to be a JSON-encoded ServerEvent


@pytest.fixture(scope="session")
def editics_js_runtime() -> EditicsJSRuntime:
    return EditicsJSRuntime()


class EditicsJSRuntime:
    """
    Start a JavaScript runtime (V8 using PyMiniRacer) and load inside it the
    collaborative editics client (i.e. `client/editics/collaborative_protocol.js`).

    Only a single instance of it is needed for the whole tests run: internally it
    will create independent instances of the protocol object for each test.
    """

    def __init__(self):
        protocol_js_path = (
            Path(__file__).parent / "../../../client/editics/collaborative_protocol.js"
        )

        src = protocol_js_path.read_text()
        # V8 (PyMiniRacer) does not implement ESM `export`, so patch `collaborative_protocol.js`
        # to use a global assignment is instead.
        assert "export { EditicsTranslator };" in src
        src = src.replace(
            "export { EditicsTranslator };",
            "globalThis.__EditicsTranslator = EditicsTranslator;",
        )
        # The API version constant is not used by the tests, but V8 would choke
        # on its ESM `export` keyword.
        assert "export const EDITICS_API_VERSION" in src
        src = src.replace(
            "export const EDITICS_API_VERSION",
            "const EDITICS_API_VERSION",
        )
        # Module-level initialization is not supported without ESM support, and
        # also the V8 runtime provided by PyMiniRacer comes with none of the
        # standard Web APIs (so no `TextEncoder`/`TextDecoder`).
        assert "const [textEncoder, textDecoder] = [new TextEncoder(), new TextDecoder()];" in src
        src = src.replace(
            "const [textEncoder, textDecoder] = [new TextEncoder(), new TextDecoder()];", ""
        )

        self._js_runtime = py_mini_racer.MiniRacer()
        self._js_runtime.eval(src)

        self._js_runtime.eval(
            """
            globalThis.__editics_instances = {};

            // PyMiniRacer doesn't provide a way to export `console.log` & co,
            // so we roll our own by storing messages in a global array that we
            // manually retrieve and print.
            globalThis.__console_messages = [];
            globalThis.__console_fmt = (v) => typeof v === "string" ? v
                : (() => { try { return JSON.stringify(v) } catch (e) { return String(v) } })();
            globalThis.__console_push = (level) => (...args) =>
                globalThis.__console_messages.push(
                    JSON.stringify({level: level, msg: args.map(globalThis.__console_fmt).join(" ")}));
            for (const level of ["log", "info", "warn", "error", "debug", "trace"]) {
                console[level] = globalThis.__console_push(level);
            }
            globalThis.__console_retrieve_messages = () => {
                const logs = globalThis.__console_messages;
                globalThis.__console_messages = [];
                return logs;
            };

            // The V8 runtime provided by PyMiniRacer comes with none of the standard
            // Web APIs. So `collaborative_protocol.js` only use those APIs in wrapper
            // functions that we are going to mock here.

            // Original `bytesFromStr` relies on `TextEncoder.encode`
            globalThis.bytesFromStr = (s) => {
                // Manual UTF-8 <-> bytes conversion, this is probably overkill
                // since the string we encode are ASCII-only.
                const out = [];
                for (let i = 0; i < s.length; i++) {
                    let c = s.charCodeAt(i);
                    if (c < 0x80) {
                        out.push(c);
                    } else if (c < 0x800) {
                        out.push(0xc0 | (c >> 6));
                        out.push(0x80 | (c & 0x3f));
                    } else if (c >= 0xd800 && c <= 0xdbff) {
                        // Surrogate pair (U+10000..U+10FFFF).
                        const next = s.charCodeAt(++i);
                        c = 0x10000 + ((c - 0xd800) << 10) + (next - 0xdc00);
                        out.push(0xf0 | (c >> 18));
                        out.push(0x80 | ((c >> 12) & 0x3f));
                        out.push(0x80 | ((c >> 6) & 0x3f));
                        out.push(0x80 | (c & 0x3f));
                    } else {
                        out.push(0xe0 | (c >> 12));
                        out.push(0x80 | ((c >> 6) & 0x3f));
                        out.push(0x80 | (c & 0x3f));
                    }
                }
                return new Uint8Array(out);
            };
            //  Original `bytesToStr` relies on `TextDecoder.decode`
            globalThis.bytesToStr = (bytes) => {
                let s = "";
                let i = 0;
                while (i < bytes.length) {
                    const b = bytes[i++];
                    if (b < 0x80) {
                        s += String.fromCharCode(b);
                    } else if (b < 0xe0) {
                        s += String.fromCharCode(((b & 0x1f) << 6) | (bytes[i++] & 0x3f));
                    } else if (b < 0xf0) {
                        s += String.fromCharCode(((b & 0x0f) << 12) | ((bytes[i++] & 0x3f) << 6) | (bytes[i++] & 0x3f));
                    } else {
                        const cp = ((b & 0x07) << 18) | ((bytes[i++] & 0x3f) << 12) | ((bytes[i++] & 0x3f) << 6) | (bytes[i++] & 0x3f);
                        // Convert to a surrogate pair.
                        const adj = cp - 0x10000;
                        s += String.fromCharCode(0xd800 + (adj >> 10), 0xdc00 + (adj & 0x3ff));
                    }
                }
                return s;
            };
            """
        )

    @asynccontextmanager
    async def new_client(
        self,
        backend: Backend,
        who: AuthenticatedRpcClient,
        realm_id: VlobID,
        document_id: VlobID,
        is_word_editor: bool = True,
        participant_session_id: EditicsParticipantSessionID | None = None,
    ) -> AsyncGenerator[EditicsJSClient, None]:
        participant_session_id = participant_session_id or uuid4().hex

        self._js_runtime.eval(
            f"""
            globalThis.__editics_instances['{participant_session_id}'] = new globalThis.__EditicsTranslator(
                {{
                    workspaceId: '{realm_id.hex}',
                    vlobId: '{document_id.hex}',
                    isWordEditor: {"true" if is_word_editor else "false"},
                }},
                {{
                    getHumanLabelFromDeviceId: async (deviceId) => {{
                        // Hardcoded common values used for the test
                        switch (deviceId) {{
                            case "de10a11cec0010000000000000000000":
                                return {{ok: true, value: "Alice"}};
                            case "de10808c001000000000000000000000":
                                return {{ok: true, value: "Bob"}};
                            case "de103a11031c00100000000000000000":
                                return {{ok: true, value: "Mallory"}};
                            default:
                                return {{ok: false, kind: 'libparsec', error: `Unknown device ID (you may want to patch the test code): ${{ deviceId }}`}}
                        }}
                    }},
                    // Simulate encryption: the payloads travel as a single flat
                    // buffer (the i-th payload is
                    // `flat[offsets[i]..offsets[i+1]]`), and all the ciphertexts
                    // of a batch are sealed with a single key index.
                    encryptBatch: async (flatCleartexts, offsets) => {{
                        const keyIndex = 3;  // Dummy but realistic-looking value
                        const ciphertexts = [];
                        for (let i = 0; i < offsets.length - 1; i++) {{
                            const cleartext = flatCleartexts.subarray(offsets[i], offsets[i + 1]);
                            ciphertexts.push(
                                bytesFromStr(JSON.stringify({{"keyIndex": keyIndex, "cleartext": cleartext.toBase64()}})),
                            );
                        }}
                        const flatCiphertexts = new Uint8Array(
                            ciphertexts.reduce((acc, ciphertext) => acc + ciphertext.byteLength, 0),
                        );
                        const ciphertextOffsets = [0];
                        let pos = 0;
                        for (const ciphertext of ciphertexts) {{
                            flatCiphertexts.set(ciphertext, pos);
                            pos += ciphertext.byteLength;
                            ciphertextOffsets.push(pos);
                        }}
                        return {{keyIndex, flatCiphertexts, offsets: ciphertextOffsets}};
                    }},
                    decryptBatch: async (keyIndex, flatCiphertexts, offsets) => {{
                        const cleartexts = [];
                        for (let i = 0; i < offsets.length - 1; i++) {{
                            const ciphertext = flatCiphertexts.subarray(offsets[i], offsets[i + 1]);
                            let content;
                            try {{
                                content = JSON.parse(bytesToStr(ciphertext));
                            }} catch(err) {{
                                return {{ok: false, kind: 'libparsec', error: `Decryption failed: ${{err}}`}};
                            }}
                            if (content.keyIndex != keyIndex) {{
                                return {{ok: false, kind: 'libparsec', error: "Decryption failed: keyIndex mismatch (expected: ${{keyIndex}}, got: ${{content.keyIndex}}"}};
                            }}
                            cleartexts.push(Uint8Array.fromBase64(content.cleartext));
                        }}
                        const flatCleartexts = new Uint8Array(
                            cleartexts.reduce((acc, cleartext) => acc + cleartext.byteLength, 0),
                        );
                        const cleartextOffsets = [0];
                        let pos = 0;
                        for (const cleartext of cleartexts) {{
                            flatCleartexts.set(cleartext, pos);
                            pos += cleartext.byteLength;
                            cleartextOffsets.push(pos);
                        }}
                        return {{ok: true, value: {{flatCleartexts, offsets: cleartextOffsets}}}};
                    }},
                }},
            );
            """,
        )
        client = EditicsJSClient(
            js_runtime=self,
            backend=backend,
            who=who,
            realm_id=realm_id,
            document_id=document_id,
            participant_session_id=participant_session_id,
        )
        try:
            yield client
        finally:
            if client.connected:
                await client.server_disconnect()
            self._js_runtime.eval(
                f"""delete globalThis.__editics_instances['{participant_session_id}'];"""
            )

    async def async_eval(self, code: str) -> Any:
        """
        MiniRacer runs its own asyncio loop in a background thread (created when the
        session-scoped fixture is initialized) and convert the Javascript promise to an
        asyncio future, so doing `await js_runtime.eval(...)` is theoretically possible
        but fails with a `Future <Future pending> attached to a different loop` error.

        Hence this helper that allows awaiting the future from our own asyncio event loop.
        """
        assert self._js_runtime._ctx is not None
        loop = self._js_runtime._ctx.event_loop

        async def _run() -> Any:
            value = await self._js_runtime.eval_cancelable(code)
            if isinstance(value, JSPromise):
                value = await value
            # It is important to get the console messages after each run, otherwise
            # we may end up with messages from a previous test since we reuse the
            # javascript runtime between tests!
            logs = self._js_runtime.call("__console_retrieve_messages")
            assert isinstance(logs, list)
            for log in logs:
                print(f"js> {log}")
            return value

        future = asyncio.run_coroutine_threadsafe(_run(), loop)
        return future.result()


class EditicsJSClient:
    """
    Combine an (optional) connection to the server (using `EditicsSessionClient`)
    with an instance of the collaborative editics client running in the JavaScript
    runtime.

    The client starts disconnected: `server_connect()` opens the transport-level
    connection (i.e. the SSE + send routes, which in OnlyOffice corresponds to
    the websocket connection) and `server_disconnect()` closes it.

    This should be used to test the OnlyOffice protocol going in and out of the
    OnlyOffice editor (as this validates both our server-reimplementation and
    the client-side OnlyOffice-to-editics-protocol translation layer).
    """

    def __init__(
        self,
        js_runtime: EditicsJSRuntime,
        backend: Backend,
        who: AuthenticatedRpcClient,
        realm_id: VlobID,
        document_id: VlobID,
        participant_session_id: EditicsParticipantSessionID,
    ):
        self.js_runtime = js_runtime
        self.who = who
        self.realm_id = realm_id
        self.document_id = document_id
        self.backend = backend
        self.participant_session_id = participant_session_id
        self.editics_session_client: EditicsSessionClient | None = None
        self._listen_cm: AbstractAsyncContextManager[None] | None = None

    @property
    def connected(self) -> bool:
        return self.editics_session_client is not None

    async def server_connect(self) -> None:
        assert not self.connected

        editics_session_client = EditicsSessionClient(
            backend=self.backend,
            who=self.who,
            realm_id=self.realm_id,
            document_id=self.document_id,
            participant_session_id=self.participant_session_id,
        )
        listen_cm = editics_session_client.listen()
        await listen_cm.__aenter__()
        self._listen_cm = listen_cm
        self.editics_session_client = editics_session_client

    async def server_disconnect(self) -> None:
        assert self.connected
        assert self._listen_cm is not None

        await self._listen_cm.__aexit__(None, None, None)
        self._listen_cm = None
        self.editics_session_client = None

    async def inject_oo_client_event(
        self, oo_client_event: dict[str, Any]
    ) -> dict[str, Any] | None:
        """
        Simulate the OnlyOffice editor (running on the client) wants to send a new
        event to the server.
        """
        assert self.connected
        assert self.editics_session_client is not None

        raw_editics_client_event: str | None = await self.js_runtime.async_eval(
            f"""
            globalThis.__editics_instances['{self.participant_session_id}']
                .cookClientEvent({json.dumps(oo_client_event)})
                .then((result) => {{
                    if (!result.ok) throw new Error(result.error);
                    return result.value !== null ? JSON.stringify(result.value) : null;
                }})
            """
        )
        if raw_editics_client_event is None:
            # Ignored OnlyOffice event (e.g. `rpc`)
            return

        maybe_raw_editics_server_event = await self.editics_session_client.send_event_raw(
            raw_editics_client_event
        )
        match maybe_raw_editics_server_event:
            case None:
                return None

            case raw_editics_server_event:
                # Sanity check to detect incorrect server output (since the Javascript
                # part doesn't actually validate the schema)
                EditicsServerEventAdapter.validate_json(raw_editics_server_event)
                raw_oo_client_event = await self.js_runtime.async_eval(
                    f"""
                    globalThis.__editics_instances['{self.participant_session_id}']
                        .cookServerEvent({raw_editics_server_event})
                        .then((result) => {{
                            if (!result.ok) throw new Error(result.error);
                            return result.value !== null
                                ? JSON.stringify(result.value)
                                : null;
                        }})
                    """
                )
                assert raw_oo_client_event is not None, (
                    f"Editics server event failed to be translated: {raw_editics_server_event}"
                )
                return json.loads(raw_oo_client_event)

    async def listen_oo_server_event(self) -> dict[str, Any]:
        """
        Wait for a new event arriving to the OnlyOffice editor.
        """
        assert self.connected
        assert self.editics_session_client is not None

        raw_editics_server_event = await self.editics_session_client.recv_raw()
        # Sanity check to detect incorrect server output (since the Javascript
        # part doesn't actually validate the schema)
        event = EditicsServerEventAdapter.validate_json(raw_editics_server_event)

        # `parsecInitialContentUploaded` event is not supposed to get translated:
        # instead it should trigger a full reload of the OnlyOffice editor!
        # So just ignore it and look for the next received event.
        #
        # The persist events are handled at the editics session
        # level (not translated into the OnlyOffice co-authoring protocol):
        # just ignore them and look for the next received event.
        if isinstance(
            event,
            EditicsServerEventParsecInitialContentUploaded
            | EditicsServerEventParsecAssignPersist
            | EditicsServerEventParsecPersisted,
        ):
            return await self.listen_oo_server_event()

        oo_server_event = await self.js_runtime.async_eval(
            f"""
            globalThis.__editics_instances['{self.participant_session_id}'].cookServerEvent({raw_editics_server_event})
                .then((result) => {{
                    if (!result.ok) throw new Error(result.error);
                    return result.value !== null
                        ? JSON.stringify(result.value)
                        : null;
                }})
            """
        )
        assert oo_server_event is not None, (
            f"Editics server event failed to be translated: {raw_editics_server_event}"
        )
        return json.loads(oo_server_event)


# Editics doesn't require the document ID to correspond to a vlob in the workspace
EDITICS_DOCUMENT_ID = VlobID.from_hex("00000000000000000000000000000d0c")


@pytest.fixture
async def alice_editics(coolorg: CoolorgRpcClients, backend: Backend) -> EditicsSessionClient:
    return EditicsSessionClient(
        backend=backend,
        who=coolorg.alice,
        realm_id=coolorg.wksp1_id,
        document_id=EDITICS_DOCUMENT_ID,
    )


@pytest.fixture
async def bob_editics(coolorg: CoolorgRpcClients, backend: Backend) -> EditicsSessionClient:
    return EditicsSessionClient(
        backend=backend,
        who=coolorg.bob,
        realm_id=coolorg.wksp1_id,
        document_id=EDITICS_DOCUMENT_ID,
    )


class EditicsClock:
    """
    Deterministic replacement for the Editics component's clock:

    - `_editics_now` is replaced by a constant this object controls (`set_now`
      and `advance`), so the session timestamps and the monitor's decisions
      no longer depend on the actual speed of the machine running the tests.
    - `_persist_monitor_sleep` and `_durable_purge_monitor_sleep` are replaced
      by sleeps blocking until `run_monitor_cycle` / `run_durable_purge_cycle`
      is called: instead of actively waiting for the monitors' own polling to
      catch up, the tests run exactly the monitor cycles they need, and wait
      for their completion.
    """

    def __init__(self) -> None:
        # Base timestamp is arbitrary: everything is relative within a test
        self._now_ms: EditicsTimestampMs = 0
        # Persist monitor synchronization events
        self._persist_entered = anyio.Event()
        self._persist_wake: anyio.Event | None = None
        self._persist_cycle_done: anyio.Event | None = None
        # Durable purge monitor synchronization events
        self._durable_purge_entered = anyio.Event()
        self._durable_purge_wake: anyio.Event | None = None
        self._durable_purge_cycle_done: anyio.Event | None = None

    def set_now(self, now_ms: EditicsTimestampMs) -> None:
        self._now_ms = now_ms

    def advance(self, ms: EditicsTimestampMs = 1_000) -> EditicsTimestampMs:
        """Advance the mocked now by `ms` (by default: a 1s step) and return the new now."""
        self._now_ms += ms
        return self._now_ms

    @property
    def now(self) -> EditicsTimestampMs:
        return self._now_ms

    # Mocks set in place by the `editics_clock` fixture

    def _editics_now(self) -> EditicsTimestampMs:
        return self._now_ms

    async def _persist_monitor_sleep(self) -> EditicsTimestampMs:
        # Entering the sleep again means the previous monitor cycle is over
        # (its body contains no await point)
        if self._persist_cycle_done is not None:
            self._persist_cycle_done.set()
        self._persist_cycle_done = anyio.Event()
        self._persist_wake = anyio.Event()
        self._persist_entered.set()
        await self._persist_wake.wait()
        return self._now_ms

    async def _durable_purge_monitor_sleep(self) -> EditicsTimestampMs:
        if self._durable_purge_cycle_done is not None:
            self._durable_purge_cycle_done.set()
        self._durable_purge_cycle_done = anyio.Event()
        self._durable_purge_wake = anyio.Event()
        self._durable_purge_entered.set()
        await self._durable_purge_wake.wait()
        return self._now_ms

    async def run_monitor_cycle(self, *, advance_ms: EditicsTimestampMs = 0) -> EditicsTimestampMs:
        """
        Advance the mocked now by `advance_ms` (by default: not at all), then
        run a single persist monitor cycle and wait for its completion (the
        cycle body contains no await point, so it is over once the monitor
        goes back to sleep).

        Returns the new now.
        """
        self._now_ms += advance_ms
        with anyio.fail_after(5):
            # The monitor task starts along with the backend, so it may not
            # have reached its first sleep yet
            await self._persist_entered.wait()
            assert self._persist_wake is not None
            self._persist_wake.set()
            assert self._persist_cycle_done is not None
            await self._persist_cycle_done.wait()
            return self._now_ms

    async def run_durable_purge_cycle(
        self, *, advance_ms: EditicsTimestampMs = 0
    ) -> EditicsTimestampMs:
        """
        Advance the mocked now by `advance_ms` (by default: not at all), then
        run a single durable purge monitor cycle and wait for its completion.

        Returns the new now.
        """
        self._now_ms += advance_ms
        with anyio.fail_after(5):
            await self._durable_purge_entered.wait()
            assert self._durable_purge_wake is not None
            self._durable_purge_wake.set()
            assert self._durable_purge_cycle_done is not None
            await self._durable_purge_cycle_done.wait()
            return self._now_ms


@pytest.fixture
async def editics_clock(monkeypatch: pytest.MonkeyPatch) -> EditicsClock:
    # Note this fixture must be set up *before* the `backend` fixture (i.e. come
    # first in the test signature): the persist/durable purge monitor tasks start
    # along with the backend, and patching earlier guarantees their very first
    # sleep is already the mock (otherwise the already-started real sleep would
    # deliver a stray cycle with the real current time, up to 1s later).
    clock = EditicsClock()
    monkeypatch.setattr(
        "parsec.components.editics.document_session._editics_now", clock._editics_now
    )
    monkeypatch.setattr(
        "parsec.components.editics.persist_monitor._persist_monitor_sleep",
        clock._persist_monitor_sleep,
    )
    monkeypatch.setattr(
        "parsec.components.editics.durable_purge_monitor._durable_purge_monitor_sleep",
        clock._durable_purge_monitor_sleep,
    )
    return clock
