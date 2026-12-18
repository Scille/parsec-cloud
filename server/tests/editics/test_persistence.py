# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Any, Literal, cast

import pytest

from parsec._parsec import DateTime, ParsecAddr, RealmArchivingConfiguration, RealmRole
from parsec.asgi.editics import EditicsHttpStatus
from parsec.components.editics import BaseEditicsComponent, EditicsFetchInitialContentBadOutcome
from parsec.components.editics.durable_purge_monitor import run_durable_purge_cycle
from parsec.components.memory.editics import MemoryEditicsComponent
from parsec.components.postgresql.editics import PGEditicsComponent
from parsec.config import BackendConfig
from parsec.editics_protocol import (
    AuthChangeRecord,
    EditicsClientEventAuth,
    EditicsClientEventAuthReconnect,
    EditicsClientEventClose,
    EditicsClientEventGetLock,
    EditicsClientEventMessage,
    EditicsClientEventParsecPersistOutcome,
    EditicsClientEventSaveChanges,
    EditicsClientEventUnLockDocument,
    EditicsParticipantSessionID,
    EditicsServerEventAuth,
    EditicsServerEventAuthChanges,
    EditicsServerEventError,
    EditicsServerEventGetLock,
    EditicsServerEventMessage,
    EditicsServerEventParsecAssignPersist,
    EditicsServerEventParsecPersisted,
    EditicsServerEventUnSaveLock,
    EditicsTimestampMs,
)
from tests.common import (
    INITIAL_CONTENT_MEDIA_TYPE,
    Backend,
    CoolorgRpcClients,
    EditicsClock,
    EditicsSessionClient,
    RpcTransportError,
    patch_backend_config,
    wksp1_alice_gives_role,
    wksp1_alice_update_archiving_config,
)

NEVER_MS: EditicsTimestampMs = 10**12

INITIAL_CONTENT_PARTS = [
    b"<Editor.bin ciphertext>",
    b"<media/img1.png ciphertext>",
    b"<media/img2.png ciphertext>",
]


def patch_backend_config_for_editics_persistence[T: Callable[..., Any]](
    *,
    min_wait_ms: EditicsTimestampMs = 50,
    max_wait_ms: EditicsTimestampMs = NEVER_MS,
    heartbeat_timeout_ms: EditicsTimestampMs = 2_000,
    stalled_timeout_ms: EditicsTimestampMs = 10_000,
) -> Callable[[T], T]:
    def _build_hook(backend_config: BackendConfig) -> BackendConfig:
        backend_config.editics_server_addrs = {
            ParsecAddr(hostname="editics0.parsec.invalid", port=None, use_ssl=True)
        }
        backend_config.editics_persist_min_wait = min_wait_ms
        backend_config.editics_persist_max_wait = max_wait_ms
        backend_config.editics_durable_purge_heartbeat_timeout = heartbeat_timeout_ms
        backend_config.editics_durable_purge_stalled_session_timeout = stalled_timeout_ms
        return backend_config

    return patch_backend_config(_build_hook)


def _auth_event(
    *,
    mode: Literal["view", "edit"],
    reconnect: tuple[EditicsParticipantSessionID, EditicsTimestampMs | None] | None = None,
) -> EditicsClientEventAuth:
    return EditicsClientEventAuth(
        mode=mode,
        reconnect=EditicsClientEventAuthReconnect(
            participantSessionId=reconnect[0],
            lastOtherSaveTime=reconnect[1],
        )
        if reconnect
        else None,
    )


def _save_changes_event(
    *,
    delete_index: int | None = None,
    changes: list[tuple[int, bytes]] | None = None,
) -> EditicsClientEventSaveChanges:
    return EditicsClientEventSaveChanges(
        encryptedChanges=[] if changes is None else changes,
        deleteIndex=delete_index,
        startSaveChanges=True,
        endSaveChanges=True,
        excelAdditionalInfoIndexCols=None,
        excelAdditionalInfoIndexRows=None,
        encryptedCursorAdditionalInfo=None,
        releaseLocks=False,
    )


def _simulate_server_restart(backend: Backend) -> None:
    """
    Simulate an editics server restart: all in-memory session state
    (participants, SSE streams, locks, chat messages, pending persists) is
    discarded while durable storage (MemoryDatamodel or PostgreSQL) remains
    intact.
    """
    for session in backend.editics._document_sessions.values():
        for participant in session.participants.values():
            if participant.sse_channel_sender is not None:
                participant.sse_channel_sender.close()
    backend.editics._document_sessions.clear()


async def _persist_changes(
    editics_clock: EditicsClock,
    editor: EditicsSessionClient,
    *,
    advance_ms: EditicsTimestampMs = 1_000,
) -> EditicsTimestampMs:
    await editics_clock.run_monitor_cycle(advance_ms=advance_ms)
    assign = await editor.recv()
    assert isinstance(assign, EditicsServerEventParsecAssignPersist)
    rep = await editor.send(
        EditicsClientEventParsecPersistOutcome(
            persistTime=assign.persistTime,
            outcome="success",
        )
    )
    assert rep is None
    persisted = await editor.recv()
    assert isinstance(persisted, EditicsServerEventParsecPersisted)
    assert persisted.persistTime == assign.persistTime
    return assign.persistTime


@patch_backend_config_for_editics_persistence()
async def test_server_restart_recovers_initial_content_and_changes(
    editics_clock: EditicsClock,
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
) -> None:
    await wksp1_alice_gives_role(
        coolorg, backend, coolorg.bob.user_id, new_role=RealmRole.CONTRIBUTOR, wait_events=True
    )

    t0 = 1_000_000
    editics_clock.set_now(t0)

    # 1) Alice opens the document, uploads multi-part initial content, makes
    #    changes, sends a chat message, takes a region lock, and does NOT persist.
    async with alice_editics.listen():
        rep = await alice_editics.send(_auth_event(mode="edit"))
        assert rep is None
        auth_alice = await alice_editics.recv()
        assert isinstance(auth_alice, EditicsServerEventAuth)
        assert auth_alice.participantIndexUser == 1
        assert auth_alice.openedAt == t0
        assert auth_alice.lastPersistedTime == t0

        await alice_editics.upload_initial_content(key_index=2, parts=INITIAL_CONTENT_PARTS)

        t1 = editics_clock.advance(1_000)
        rep = await alice_editics.send(_save_changes_event(changes=[(2, b"<change 1>")]))
        assert rep == EditicsServerEventUnSaveLock(index=0, time=t1, syncChangesIndex=1)

        t2 = editics_clock.advance(1_000)
        rep = await alice_editics.send(
            _save_changes_event(changes=[(2, b"<change 2a>"), (2, b"<change 2b>")])
        )
        assert rep == EditicsServerEventUnSaveLock(index=1, time=t2, syncChangesIndex=3)

        # Chat messages and region locks live in memory only
        rep = await alice_editics.send(EditicsClientEventMessage(encryptedMessage=(2, b"<hello>")))
        assert isinstance(rep, EditicsServerEventMessage)
        rep = await alice_editics.send(EditicsClientEventGetLock(block=["para-1"]))
        assert isinstance(rep, EditicsServerEventGetLock)

        # 2) Server restarts abruptly while Alice is still connected
        _simulate_server_restart(backend)

    # 3) Alice tries to quick-reconnect with her previous participant session ID:
    #    the restarted server has no memory of her participant, so it rejects
    #    with error 4010 so her editor restarts cleanly.
    async with alice_editics.listen():
        rep = await alice_editics.send(
            _auth_event(mode="edit", reconnect=(alice_editics.participant_session_id, t2))
        )
        assert rep == EditicsServerEventError(
            code=4010, description="Restore error. Document modified."
        )

    # 4) Initial content is still fetchable directly from durable storage
    assert await bob_editics.fetch_initial_content() == (2, INITIAL_CONTENT_PARTS)

    # 5) Bob joins fresh: recovers initialContentUploaded, all unpersisted changes,
    #    original openedAt/lastPersistedTime, empty locks/messages, and gets a
    #    participant index that does not collide with Alice's stored author_index.
    async with bob_editics.listen():
        rep = await bob_editics.send(_auth_event(mode="edit"))
        assert rep is None

        auth_changes = await bob_editics.recv()
        assert auth_changes == EditicsServerEventAuthChanges(
            changes=[
                AuthChangeRecord(
                    index=1,
                    author=(coolorg.alice.device_id, 1),
                    time=t1,
                    encryptedChange=(2, b"<change 1>"),
                ),
                AuthChangeRecord(
                    index=2,
                    author=(coolorg.alice.device_id, 1),
                    time=t2,
                    encryptedChange=(2, b"<change 2a>"),
                ),
                AuthChangeRecord(
                    index=3,
                    author=(coolorg.alice.device_id, 1),
                    time=t2,
                    encryptedChange=(2, b"<change 2b>"),
                ),
            ]
        )

        auth_bob = await bob_editics.recv()
        assert isinstance(auth_bob, EditicsServerEventAuth)
        assert auth_bob.initialContentUploaded is True
        assert auth_bob.openedAt == t0
        assert auth_bob.lastPersistedTime == t0
        assert auth_bob.locks == []
        assert auth_bob.messages == []
        assert auth_bob.participantIndexUser == 2

        # 6) Persist monitor assigns Bob to persist Alice's recovered changes
        persist_time = await _persist_changes(editics_clock, bob_editics, advance_ms=1_000)

        # 7) Another server restart: `lastPersistedTime` survives and no new
        #    persist round is triggered when Bob rejoins.
        _simulate_server_restart(backend)

    async with bob_editics.listen():
        rep = await bob_editics.send(_auth_event(mode="edit"))
        assert rep is None
        assert isinstance(await bob_editics.recv(), EditicsServerEventAuthChanges)
        auth_bob_2 = await bob_editics.recv()
        assert isinstance(auth_bob_2, EditicsServerEventAuth)
        assert auth_bob_2.lastPersistedTime == persist_time

        await editics_clock.run_monitor_cycle(advance_ms=1_000)
        session = backend.editics._document_sessions[
            (coolorg.organization_id, coolorg.wksp1_id, bob_editics.document_id)
        ]
        assert session.pending_persist is None
        assert session.first_change_or_truncate_since_persist_timestamp is None


@pytest.mark.parametrize(
    "kind",
    ("save_changes_undo", "unlock_document_undo", "undo_back_to_baseline"),
)
@patch_backend_config_for_editics_persistence()
async def test_server_restart_preserves_truncation_and_undo(
    editics_clock: EditicsClock,
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
    kind: str,
) -> None:
    await wksp1_alice_gives_role(
        coolorg, backend, coolorg.bob.user_id, new_role=RealmRole.CONTRIBUTOR, wait_events=True
    )

    t0 = 1_000_000
    editics_clock.set_now(t0)

    async with alice_editics.listen():
        rep = await alice_editics.send(_auth_event(mode="edit"))
        assert rep is None
        assert isinstance(await alice_editics.recv(), EditicsServerEventAuth)
        await alice_editics.upload_initial_content(key_index=1, parts=[b"<bin>"])

        t1 = editics_clock.advance(1_000)
        rep = await alice_editics.send(
            _save_changes_event(changes=[(1, b"<change 1>"), (1, b"<change 2>")])
        )
        assert rep == EditicsServerEventUnSaveLock(index=0, time=t1, syncChangesIndex=2)

        persisted_at = await _persist_changes(editics_clock, alice_editics, advance_ms=1_000)

        t_undo = editics_clock.advance(1_000)
        match kind:
            case "save_changes_undo":
                rep = await alice_editics.send(_save_changes_event(delete_index=1))
                assert rep == EditicsServerEventUnSaveLock(
                    index=None, time=t_undo, syncChangesIndex=1
                )
            case "unlock_document_undo":
                rep = await alice_editics.send(
                    EditicsClientEventUnLockDocument(
                        isSave=False, unlock=False, deleteIndex=1, releaseLocks=False
                    )
                )
                assert rep == EditicsServerEventUnSaveLock(
                    index=None, time=t_undo, syncChangesIndex=1
                )
            case "undo_back_to_baseline":
                rep = await alice_editics.send(_save_changes_event(delete_index=0))
                assert rep == EditicsServerEventUnSaveLock(
                    index=None, time=t_undo, syncChangesIndex=0
                )
            case unknown:
                assert False, unknown

        _simulate_server_restart(backend)

    async with bob_editics.listen():
        rep = await bob_editics.send(_auth_event(mode="edit"))
        assert rep is None

        if kind != "undo_back_to_baseline":
            auth_changes = await bob_editics.recv()
            assert auth_changes == EditicsServerEventAuthChanges(
                changes=[
                    AuthChangeRecord(
                        index=1,
                        author=(coolorg.alice.device_id, 1),
                        time=t1,
                        encryptedChange=(1, b"<change 1>"),
                    )
                ]
            )

        auth_bob = await bob_editics.recv()
        assert isinstance(auth_bob, EditicsServerEventAuth)
        assert auth_bob.initialContentUploaded is True
        assert auth_bob.lastPersistedTime == persisted_at

        # Even `undo_back_to_baseline` (empty changes list) must still trigger a
        # persist round after restart so the workspace file reverts to baseline.
        await editics_clock.run_monitor_cycle(advance_ms=1_000)
        assign = await bob_editics.recv()
        assert isinstance(assign, EditicsServerEventParsecAssignPersist)
        assert assign.lastChangeTime == t_undo
        assert assign.reason == "autoSave"


@patch_backend_config_for_editics_persistence()
async def test_failed_initial_content_upload_rolls_back_storage(
    backend: Backend,
    alice_editics: EditicsSessionClient,
) -> None:
    backend.config.editics_max_document_size = 16

    # Streamed upload that exceeds max document size mid-stream
    async def _oversized_stream() -> AsyncIterator[bytes]:
        yield b"\x00\x00\x00\x01\x00\x00\x00\x10" + b"a" * 8
        yield b"b" * 16

    rep = await alice_editics.raw_client.post(
        f"{alice_editics.base_url}/initial_content",
        params=alice_editics.base_params,
        headers={**alice_editics.base_headers, "Content-Type": INITIAL_CONTENT_MEDIA_TYPE},
        content=_oversized_stream(),
    )
    assert rep.status_code == EditicsHttpStatus.ContentTooLarge.value

    # Nothing was persisted in storage
    with pytest.raises(RpcTransportError) as exc:
        await alice_editics.fetch_initial_content()
    assert exc.value.rep.status_code == EditicsHttpStatus.InitialContentMissing.value

    # A subsequent valid upload succeeds and survives a restart
    backend.config.editics_max_document_size = 1024
    await alice_editics.upload_initial_content(key_index=1, parts=INITIAL_CONTENT_PARTS)
    _simulate_server_restart(backend)
    assert await alice_editics.fetch_initial_content() == (1, INITIAL_CONTENT_PARTS)


@patch_backend_config_for_editics_persistence(
    heartbeat_timeout_ms=2_000,
    stalled_timeout_ms=10_000,
)
async def test_durable_purge_persisted_session_after_close(
    editics_clock: EditicsClock,
    backend: Backend,
    alice_editics: EditicsSessionClient,
) -> None:
    editics_clock.set_now(1_000_000)

    async with alice_editics.listen():
        rep = await alice_editics.send(_auth_event(mode="edit"))
        assert rep is None
        assert isinstance(await alice_editics.recv(), EditicsServerEventAuth)
        await alice_editics.upload_initial_content(key_index=1, parts=INITIAL_CONTENT_PARTS)

        editics_clock.advance(1_000)
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change>")]))
        assert isinstance(rep, EditicsServerEventUnSaveLock)
        await _persist_changes(editics_clock, alice_editics, advance_ms=1_000)

        # While Alice is connected, durable purge never destroys the session, even past
        # both heartbeat and stalled timeouts.
        await editics_clock.run_durable_purge_cycle(advance_ms=20_000)
        assert await alice_editics.fetch_initial_content() == (1, INITIAL_CONTENT_PARTS)

        # Alice closes voluntarily: in-memory session is dropped, storage is
        # marked as having no participants, and the next purge cycle destroys it.
        rep = await alice_editics.send(EditicsClientEventClose())
        assert rep is None
        assert backend.editics._document_sessions == {}

    # Still in storage until the durable purge monitor runs
    assert await alice_editics.fetch_initial_content() == (1, INITIAL_CONTENT_PARTS)

    # Next durable purge cycle immediately destroys it (no need to wait for timeouts)
    await editics_clock.run_durable_purge_cycle(advance_ms=0)
    with pytest.raises(RpcTransportError) as exc:
        await alice_editics.fetch_initial_content()
    assert exc.value.rep.status_code == EditicsHttpStatus.InitialContentMissing.value


@patch_backend_config_for_editics_persistence(
    heartbeat_timeout_ms=2_000,
    stalled_timeout_ms=10_000,
)
async def test_durable_purge_unpersisted_session_kept_until_stalled_timeout(
    editics_clock: EditicsClock,
    backend: Backend,
    alice_editics: EditicsSessionClient,
) -> None:
    editics_clock.set_now(1_000_000)

    async with alice_editics.listen():
        rep = await alice_editics.send(_auth_event(mode="edit"))
        assert rep is None
        assert isinstance(await alice_editics.recv(), EditicsServerEventAuth)
        await alice_editics.upload_initial_content(key_index=1, parts=INITIAL_CONTENT_PARTS)

        editics_clock.advance(1_000)
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<unpersisted>")]))
        assert isinstance(rep, EditicsServerEventUnSaveLock)

        # Close without persisting
        rep = await alice_editics.send(EditicsClientEventClose())
        assert rep is None
        assert backend.editics._document_sessions == {}

    # Past heartbeat_timeout, but before stalled_timeout -> MUST NOT be purged
    await editics_clock.run_durable_purge_cycle(advance_ms=5_000)
    assert await alice_editics.fetch_initial_content() == (1, INITIAL_CONTENT_PARTS)

    # Past stalled_timeout -> MUST be purged as a stalled document
    await editics_clock.run_durable_purge_cycle(advance_ms=6_000)
    with pytest.raises(RpcTransportError) as exc:
        await alice_editics.fetch_initial_content()
    assert exc.value.rep.status_code == EditicsHttpStatus.InitialContentMissing.value


@pytest.mark.parametrize("persisted", (True, False))
@patch_backend_config_for_editics_persistence(
    heartbeat_timeout_ms=2_000,
    stalled_timeout_ms=10_000,
)
async def test_durable_purge_disconnected_participant_without_close(
    editics_clock: EditicsClock,
    backend: Backend,
    alice_editics: EditicsSessionClient,
    persisted: bool,
) -> None:
    editics_clock.set_now(1_000_000)

    async with alice_editics.listen():
        rep = await alice_editics.send(_auth_event(mode="edit"))
        assert rep is None
        assert isinstance(await alice_editics.recv(), EditicsServerEventAuth)
        await alice_editics.upload_initial_content(key_index=1, parts=INITIAL_CONTENT_PARTS)

        editics_clock.advance(1_000)
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change>")]))
        assert isinstance(rep, EditicsServerEventUnSaveLock)
        if persisted:
            await _persist_changes(editics_clock, alice_editics, advance_ms=1_000)
    # SSE dropped without sending `close`

    # Before heartbeat_timeout: stays in memory and storage
    await editics_clock.run_durable_purge_cycle(advance_ms=1_000)
    assert len(backend.editics._document_sessions) == 1
    assert await alice_editics.fetch_initial_content() == (1, INITIAL_CONTENT_PARTS)

    # Past heartbeat_timeout (total +3_000ms > 2_000ms), before stalled_timeout:
    # evicted from memory in both cases; purged from storage only if persisted.
    await editics_clock.run_durable_purge_cycle(advance_ms=2_000)
    assert backend.editics._document_sessions == {}
    if persisted:
        with pytest.raises(RpcTransportError) as exc:
            await alice_editics.fetch_initial_content()
        assert exc.value.rep.status_code == EditicsHttpStatus.InitialContentMissing.value
    else:
        assert await alice_editics.fetch_initial_content() == (1, INITIAL_CONTENT_PARTS)

        # Past stalled_timeout -> now purged from storage too
        await editics_clock.run_durable_purge_cycle(advance_ms=8_000)
        with pytest.raises(RpcTransportError) as exc:
            await alice_editics.fetch_initial_content()
        assert exc.value.rep.status_code == EditicsHttpStatus.InitialContentMissing.value


@pytest.mark.parametrize("persisted", (True, False))
@patch_backend_config_for_editics_persistence(
    heartbeat_timeout_ms=2_000,
    stalled_timeout_ms=10_000,
)
async def test_durable_purge_orphaned_session_after_server_restart(
    editics_clock: EditicsClock,
    backend: Backend,
    alice_editics: EditicsSessionClient,
    persisted: bool,
) -> None:
    editics_clock.set_now(1_000_000)

    async with alice_editics.listen():
        rep = await alice_editics.send(_auth_event(mode="edit"))
        assert rep is None
        assert isinstance(await alice_editics.recv(), EditicsServerEventAuth)
        await alice_editics.upload_initial_content(key_index=1, parts=INITIAL_CONTENT_PARTS)

        editics_clock.advance(1_000)
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change>")]))
        assert isinstance(rep, EditicsServerEventUnSaveLock)
        if persisted:
            await _persist_changes(editics_clock, alice_editics, advance_ms=1_000)

        _simulate_server_restart(backend)

    # Before heartbeat_timeout: still kept (might be hosted on another instance)
    await editics_clock.run_durable_purge_cycle(advance_ms=1_000)
    assert await alice_editics.fetch_initial_content() == (1, INITIAL_CONTENT_PARTS)

    # Past heartbeat_timeout: persisted orphan is purged, unpersisted stays
    await editics_clock.run_durable_purge_cycle(advance_ms=2_000)
    if persisted:
        with pytest.raises(RpcTransportError) as exc:
            await alice_editics.fetch_initial_content()
        assert exc.value.rep.status_code == EditicsHttpStatus.InitialContentMissing.value
    else:
        assert await alice_editics.fetch_initial_content() == (1, INITIAL_CONTENT_PARTS)

        # Past stalled_timeout: unpersisted orphan is purged too
        await editics_clock.run_durable_purge_cycle(advance_ms=8_000)
        with pytest.raises(RpcTransportError) as exc:
            await alice_editics.fetch_initial_content()
        assert exc.value.rep.status_code == EditicsHttpStatus.InitialContentMissing.value


@patch_backend_config_for_editics_persistence(
    heartbeat_timeout_ms=2_000,
    stalled_timeout_ms=10_000,
)
async def test_durable_purge_on_another_server_instance_preserves_live_session(
    editics_clock: EditicsClock,
    backend: Backend,
    alice_editics: EditicsSessionClient,
) -> None:
    editics_clock.set_now(1_000_000)

    async with alice_editics.listen():
        rep = await alice_editics.send(_auth_event(mode="edit"))
        assert rep is None
        assert isinstance(await alice_editics.recv(), EditicsServerEventAuth)
        # Session with no unpersisted changes (most vulnerable if heartbeats weren't checked)
        await alice_editics.upload_initial_content(key_index=1, parts=INITIAL_CONTENT_PARTS)

        # Instance 1 refreshes Alice's heartbeat at +1_500ms
        await editics_clock.run_durable_purge_cycle(advance_ms=1_500)

        # Instance 2 shares the same storage backend, has no knowledge of Alice's
        # in-memory session, and runs a purge cycle at +2_500ms (past the
        # initial upload + heartbeat_timeout, but within instance 1's refreshed
        # heartbeat!).
        now_ms = editics_clock.advance(1_000)
        editics = backend.editics
        if isinstance(editics, MemoryEditicsComponent):
            assert backend.mocked_data is not None
            async with MemoryEditicsComponent.run(
                backend.mocked_data, backend.config, backend.event_bus
            ) as other_instance:
                await run_durable_purge_cycle(other_instance, now_ms)
        else:
            pg_editics = cast(PGEditicsComponent, editics)
            async with PGEditicsComponent.run(
                pg_editics.pool, backend.config, backend.event_bus
            ) as other_instance:
                await run_durable_purge_cycle(other_instance, now_ms)

        # Alice's session must still be intact in durable storage
        assert await alice_editics.fetch_initial_content() == (1, INITIAL_CONTENT_PARTS)


@patch_backend_config_for_editics_persistence()
async def test_realm_deletion_purges_editics_sessions(
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
) -> None:
    async with alice_editics.listen():
        rep = await alice_editics.send(_auth_event(mode="edit"))
        assert rep is None
        assert isinstance(await alice_editics.recv(), EditicsServerEventAuth)
        await alice_editics.upload_initial_content(key_index=1, parts=INITIAL_CONTENT_PARTS)
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<unpersisted>")]))
        assert isinstance(rep, EditicsServerEventUnSaveLock)

    session_key = (coolorg.organization_id, coolorg.wksp1_id, alice_editics.document_id)
    assert isinstance(backend.editics, BaseEditicsComponent)

    # Plan realm deletion and delete the realm's metadata
    deletion_date = DateTime.now().add(days=31)
    await wksp1_alice_update_archiving_config(
        coolorg,
        backend,
        RealmArchivingConfiguration.deletion_planned(deletion_date),
    )

    delete_outcome = await backend.realm.delete_2_do_delete_metadata(
        organization_id=coolorg.organization_id,
        realm_id=coolorg.wksp1_id,
        now=deletion_date.add(seconds=1),
    )
    assert delete_outcome is None

    # The editics session in durable storage was removed along with the realm
    assert (
        await backend.editics._storage_fetch_initial_content(session_key)
        is EditicsFetchInitialContentBadOutcome.NOT_UPLOADED
    )
    assert await backend.editics._storage_load_session(session_key, now_ms=0) is None
