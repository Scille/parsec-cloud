# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal, cast

import anyio
import pytest

from parsec._parsec import ParsecAddr, RealmRole, VlobID
from parsec.asgi.editics import EditicsHttpStatus
from parsec.components.editics import (
    EditicsComponent,
    EditicsDocumentSession,
    PersistAffinity,
)
from parsec.config import BackendConfig
from parsec.editics_protocol import (
    EditicsClientEventAuth,
    EditicsClientEventAuthReconnect,
    EditicsClientEventClose,
    EditicsClientEventParsecRequestWorkspacePersist,
    EditicsClientEventParsecWorkspacePersistOutcome,
    EditicsClientEventSaveChanges,
    EditicsClientEventUnLockDocument,
    EditicsParticipantSessionID,
    EditicsServerEventAuth,
    EditicsServerEventAuthChanges,
    EditicsServerEventConnectState,
    EditicsServerEventDisconnectReason,
    EditicsServerEventParsecAssignWorkspacePersist,
    EditicsServerEventParsecInitialContentUploaded,
    EditicsServerEventParsecWorkspacePersisted,
    EditicsServerEventSaveChanges,
    EditicsServerEventUnSaveLock,
    EditicsServerEventWaitAuth,
    EditicsServerEventWarning,
    EditicsTimestampMs,
)
from tests.common import (
    Backend,
    CoolorgRpcClients,
    EditicsSessionClient,
    RpcTransportError,
    patch_backend_config,
    wksp1_alice_gives_role,
)

# Waiting limit never reached by the tests' sessions
NEVER_MS: EditicsTimestampMs = 10**12  # ~31years

type WorkspacePersistOutcome = Literal[
    "success",
    "notReady",
]


class PersistClock:
    """
    Deterministic replacement for the persist monitor's timekeeping and pacing
    (see `EditicsComponent._persist_monitor`):

    - `_editics_now` is replaced by a constant this object controls (`set_now`
      and `advance`), so the session timestamps and the monitor's decisions
      no longer depend on the actual speed of the machine running the tests.
    - `EditicsComponent._persist_monitor_sleep` is replaced by a sleep blocking
      until `run_monitor_cycle` is called: instead of actively waiting for the
      monitor's own polling to catch up, the tests run exactly the monitor
      cycles they need, and wait for their completion.
    """

    def __init__(self) -> None:
        # Base timestamp is arbitrary: everything is relative within a test
        self._now_ms: EditicsTimestampMs = 0
        # Set once the persist monitor has entered its (mocked) sleep
        self._entered = anyio.Event()
        # Set by `run_monitor_cycle` to release the sleeping monitor, rebuilt
        # at each monitor cycle
        self._wake: anyio.Event | None = None
        # Set once the monitor cycle triggered by `run_monitor_cycle` has
        # completed (i.e. the monitor went back to sleep), rebuilt at each
        # monitor cycle
        self._cycle_done: anyio.Event | None = None

    def set_now(self, now_ms: EditicsTimestampMs) -> None:
        self._now_ms = now_ms

    def advance(self, ms: EditicsTimestampMs = 1_000) -> None:
        """Advance the mocked now by `ms` (by default: a 1s step)."""
        self._now_ms += ms

    # Mocks set in place by the `persist_clock` fixture

    def _editics_now(self) -> EditicsTimestampMs:
        return self._now_ms

    async def _persist_monitor_sleep(self) -> EditicsTimestampMs:
        # Entering the sleep again means the previous monitor cycle is over
        # (its body contains no await point)
        if self._cycle_done is not None:
            self._cycle_done.set()
        self._cycle_done = anyio.Event()
        self._wake = anyio.Event()
        self._entered.set()
        await self._wake.wait()
        return self._now_ms

    async def run_monitor_cycle(self, *, advance_ms: EditicsTimestampMs = 0) -> None:
        """
        Advance the mocked now by `advance_ms` (by default: not at all), then
        run a single persist monitor cycle and wait for its completion (the
        cycle body contains no await point, so it is over once the monitor
        goes back to sleep).
        """
        self._now_ms += advance_ms
        with anyio.fail_after(5):
            # The monitor task starts along with the backend, so it may not
            # have reached its first sleep yet
            await self._entered.wait()
            assert self._wake is not None
            self._wake.set()
            assert self._cycle_done is not None
            await self._cycle_done.wait()


@pytest.fixture
async def persist_clock(monkeypatch: pytest.MonkeyPatch) -> PersistClock:
    # Note this fixture must be set up *before* the `backend` fixture (i.e. come
    # first in the test signature): the persist monitor task starts along
    # with the backend, and patching earlier guarantees its very first sleep
    # is already the mock (otherwise the already-started real sleep would
    # deliver a stray cycle with the real current time, up to 1s later).
    clock = PersistClock()
    monkeypatch.setattr("parsec.components.editics._editics_now", clock._editics_now)
    monkeypatch.setattr(EditicsComponent, "_persist_monitor_sleep", clock._persist_monitor_sleep)
    return clock


def patch_backend_config_for_editics_persist[T: Callable[..., Any]](
    *,
    min_wait_ms: EditicsTimestampMs = NEVER_MS,
    max_wait_ms: EditicsTimestampMs = NEVER_MS,
    attempt_timeout_ms: EditicsTimestampMs = 60_000,
) -> Callable[[T], T]:
    def _build_hook(backend_config: BackendConfig) -> BackendConfig:
        backend_config.editics_server_addrs = {
            ParsecAddr(hostname="editics0.parsec.invalid", port=None, use_ssl=True)
        }
        backend_config.editics_persist_min_wait = min_wait_ms
        backend_config.editics_persist_max_wait = max_wait_ms
        backend_config.editics_persist_attempt_timeout = attempt_timeout_ms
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
    *, delete_index: int | None = None, changes: list[tuple[int, bytes]] | None = None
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


def _workspace_persist_outcome_event(
    *, persist_time: EditicsTimestampMs, outcome: WorkspacePersistOutcome
) -> EditicsClientEventParsecWorkspacePersistOutcome:
    return EditicsClientEventParsecWorkspacePersistOutcome(
        persistTime=persist_time,
        outcome=outcome,
    )


async def _auth_as_editor(editics: EditicsSessionClient) -> None:
    """
    Complete the `auth` handshake as an editor, and upload the initial content
    (the editors cannot modify the document before it exists).
    """
    rep = await editics.send(_auth_event(mode="edit"))
    assert rep is None
    assert isinstance(await editics.recv(), EditicsServerEventAuth)
    await editics.upload_initial_content(key_index=1, parts=[b"<bin>"])


async def _auth_as_viewer(editics: EditicsSessionClient) -> None:
    rep = await editics.send(_auth_event(mode="view"))
    assert rep is None
    assert isinstance(await editics.recv(), EditicsServerEventAuth)


async def _establish_co_editing(
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
    *,
    upload_initial_content: bool = True,
) -> None:
    """
    Setup Alice and Bob as co-editors: Alice takes the auth lock as the first
    editor, Bob gets parked behind it, then Alice releases the lock.

    `upload_initial_content=False` when the initial content has already been
    uploaded before anyone connected (see
    `test_persist_assignee_departure_reelects`, whose pre-connect upload also
    makes Alice the session's oldest participant).
    """
    # The initial content must be uploaded before any editor modification
    if upload_initial_content:
        await alice_editics.upload_initial_content(key_index=1, parts=[b"<bin>"])

    rep = await alice_editics.send(_auth_event(mode="edit"))
    assert rep is None
    assert isinstance(await alice_editics.recv(), EditicsServerEventAuth)

    rep = await bob_editics.send(_auth_event(mode="edit"))
    assert isinstance(rep, EditicsServerEventWaitAuth)
    rep = await alice_editics.send(
        EditicsClientEventUnLockDocument(
            isSave=False, unlock=True, deleteIndex=None, releaseLocks=False
        )
    )
    assert rep is None

    assert isinstance(await bob_editics.recv(), EditicsServerEventAuth)
    # Alice is notified of Bob's completed handshake
    assert isinstance(await alice_editics.recv(), EditicsServerEventConnectState)


def _get_document_session(
    backend: Backend, coolorg: CoolorgRpcClients, document_id: VlobID
) -> EditicsDocumentSession:
    return backend.editics._document_sessions[
        (coolorg.alice.organization_id, coolorg.wksp1_id, document_id)
    ]


async def _assert_no_more_events(
    backend: Backend, coolorg: CoolorgRpcClients, editics: EditicsSessionClient
) -> None:
    """
    Assert the participant's SSE stream has no event left: the server is made
    to push a canary event on it, which must then be the very next event
    received (the SSE connection delivers the events in FIFO order, so any
    stale event would come before the canary).

    This is deterministic and instantaneous (unlike a timeout-based absence
    check), and the canary leaves the session state untouched.
    """
    canary = EditicsServerEventWarning(code=0, message="canary")
    session = _get_document_session(backend, coolorg, editics.document_id)
    participant = session.participants[editics.participant_session_id]
    participant.send_event(canary)
    assert await editics.recv() == canary


@patch_backend_config_for_editics_persist()
async def test_persist_user_request_round(
    persist_clock: PersistClock,
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
) -> None:
    # The end-user asking for a save (i.e. the save button/Ctrl+S) takes the
    # fast path: the request bypasses the auto-save waiting limits, and the
    # requester is the assignee (the HTTP reply is 204 no content, the
    # completion is learned through the `parsecWorkspacePersisted` broadcast).
    # Note both auto-save waiting limits are set to "never" here, so only a
    # participant-requested round can ever fire.
    async with alice_editics.listen():
        await _auth_as_editor(alice_editics)
        session = _get_document_session(backend, coolorg, alice_editics.document_id)

        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change 1>")]))
        assert rep == EditicsServerEventUnSaveLock(
            index=0, time=session.last_change_or_truncate_timestamp, syncChangesIndex=1
        )
        assert session.persist_requested_by_participant_up_to is None

        # The auto-save never fires (both waiting limits are set to "never"):
        # running a monitor cycle leaves the session untouched (where probing
        # the SSE stream for the absence of an assignment would break it).
        await persist_clock.run_monitor_cycle()
        assert session.pending_persist is None

        # The participant request goes through right away: it stands until a
        # persist covering the requested session state completes.
        rep = await alice_editics.send(EditicsClientEventParsecRequestWorkspacePersist())
        assert rep is None
        assert session.persist_requested_by_participant_up_to == (
            session.last_change_or_truncate_timestamp
        )
        await persist_clock.run_monitor_cycle()
        assign = await alice_editics.recv()
        assert assign == EditicsServerEventParsecAssignWorkspacePersist(
            persistTime=session.last_now,
            lastChangeTime=session.last_change_or_truncate_timestamp,
            reason="participantRequest",
        )
        assign = cast(EditicsServerEventParsecAssignWorkspacePersist, assign)

        rep = await alice_editics.send(
            _workspace_persist_outcome_event(persist_time=assign.persistTime, outcome="success")
        )
        assert rep is None
        assert await alice_editics.recv() == EditicsServerEventParsecWorkspacePersisted(
            persistTime=assign.persistTime, author=(coolorg.alice.device_id, 1)
        )
        # The round covered the whole session state: the workspace file is
        # up to date...
        assert session.first_change_or_truncate_since_persist_timestamp is None
        assert session.pending_persist is None
        # ...hence the request is consumed (a persist covering the requested
        # session state has completed)
        assert session.persist_requested_by_participant_up_to is None

        # The session is clean now: a new participant request is a no-op (the
        # healthy clients only ever request while they have unpersisted
        # changes, and the server doesn't second-guess them): the request is
        # not even recorded, given it is already fulfilled by definition.
        rep = await alice_editics.send(EditicsClientEventParsecRequestWorkspacePersist())
        assert rep is None
        assert session.persist_requested_by_participant_up_to is None
        await persist_clock.run_monitor_cycle()
        assert session.pending_persist is None
        await _assert_no_more_events(backend, coolorg, alice_editics)


@pytest.mark.parametrize(
    "kind",
    (
        "change_after_persist",
        "undo_after_persist",
        "undo_back_to_baseline",
        "unlock_document_truncation",
    ),
)
@patch_backend_config_for_editics_persist(min_wait_ms=50)
async def test_persist_needed_when(
    persist_clock: PersistClock,
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
    kind: str,
) -> None:
    # The session needs a persist whenever its state moved after the last
    # successful persist, comparing the *timestamps*: an undo truncating the
    # change history moves the state forward in time just like a change does
    # (unlike a change count, which it moves backward).
    async with alice_editics.listen():
        await _auth_as_editor(alice_editics)
        session = _get_document_session(backend, coolorg, alice_editics.document_id)

        # A first round persists the initial changes
        rep = await alice_editics.send(
            _save_changes_event(changes=[(1, b"<change 1>"), (1, b"<change 2>")])
        )
        assert rep == EditicsServerEventUnSaveLock(
            index=0, time=session.last_change_or_truncate_timestamp, syncChangesIndex=2
        )
        await persist_clock.run_monitor_cycle(advance_ms=1_000)
        assign_1 = await alice_editics.recv()
        assert assign_1 == EditicsServerEventParsecAssignWorkspacePersist(
            persistTime=session.last_now,
            lastChangeTime=session.last_change_or_truncate_timestamp,
            reason="autoSave",
        )
        assign_1 = cast(EditicsServerEventParsecAssignWorkspacePersist, assign_1)

        rep = await alice_editics.send(
            _workspace_persist_outcome_event(persist_time=assign_1.persistTime, outcome="success")
        )
        assert rep is None
        assert await alice_editics.recv() == EditicsServerEventParsecWorkspacePersisted(
            persistTime=assign_1.persistTime, author=(coolorg.alice.device_id, 1)
        )
        # The round covered the whole session state: the workspace file is up
        # to date
        assert session.first_change_or_truncate_since_persist_timestamp is None

        match kind:
            case "change_after_persist":
                rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change 3>")]))
                assert rep == EditicsServerEventUnSaveLock(
                    index=2, time=session.last_change_or_truncate_timestamp, syncChangesIndex=3
                )

            case "undo_after_persist":
                # Undo the last change: the change count moves backward (2 -> 1),
                # the session state still moves forward.
                rep = await alice_editics.send(_save_changes_event(delete_index=1))
                assert rep == EditicsServerEventUnSaveLock(
                    index=None,
                    time=session.last_change_or_truncate_timestamp,
                    syncChangesIndex=1,
                )
                assert len(session.changes) == 1

            case "undo_back_to_baseline":
                # Undo everything: the session state is back to the persisted
                # baseline. Even so, the persisted document may contain the
                # now-undone changes, so a new round is needed (it just ends up
                # as a noop).
                rep = await alice_editics.send(_save_changes_event(delete_index=0))
                assert rep == EditicsServerEventUnSaveLock(
                    index=None,
                    time=session.last_change_or_truncate_timestamp,
                    syncChangesIndex=0,
                )
                assert len(session.changes) == 0

            case "unlock_document_truncation":
                # The undo can also be requested through the
                # `unLockDocument{deleteIndex}` path (i.e. when entering
                # co-editing): the reply is the truncation acknowledgement
                # (see `test_save_time_bookkeeping`).
                rep = await alice_editics.send(
                    EditicsClientEventUnLockDocument(
                        isSave=False, unlock=False, deleteIndex=0, releaseLocks=False
                    )
                )
                assert rep == EditicsServerEventUnSaveLock(
                    index=None,
                    time=session.last_change_or_truncate_timestamp,
                    syncChangesIndex=0,
                )
                assert len(session.changes) == 0

            case unknown:
                assert False, unknown

        # Whatever the mutation, a new round is needed
        await persist_clock.run_monitor_cycle(advance_ms=1_000)
        assign_2 = await alice_editics.recv()
        assert assign_2 == EditicsServerEventParsecAssignWorkspacePersist(
            persistTime=session.last_now,
            lastChangeTime=session.last_change_or_truncate_timestamp,
            reason="autoSave",
        )
        assign_2 = cast(EditicsServerEventParsecAssignWorkspacePersist, assign_2)
        assert assign_2.persistTime > assign_1.persistTime


@patch_backend_config_for_editics_persist(min_wait_ms=50)
async def test_persist_change_during_pending_round(
    persist_clock: PersistClock,
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
) -> None:
    # A change landing while a round is pending has a timestamp greater than
    # the assignment's `persistTime`: the completed round is then immediately
    # found insufficient (this is what makes the persist logic eventually
    # consistent, the server never having to track what the assignee's export
    # did or didn't contain).
    async with alice_editics.listen():
        await _auth_as_editor(alice_editics)
        session = _get_document_session(backend, coolorg, alice_editics.document_id)

        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change 1>")]))
        assert rep == EditicsServerEventUnSaveLock(
            index=0, time=session.last_change_or_truncate_timestamp, syncChangesIndex=1
        )
        await persist_clock.run_monitor_cycle(advance_ms=1_000)
        assign_1 = await alice_editics.recv()
        assert assign_1 == EditicsServerEventParsecAssignWorkspacePersist(
            persistTime=session.last_now,
            lastChangeTime=session.last_change_or_truncate_timestamp,
            reason="autoSave",
        )
        assign_1 = cast(EditicsServerEventParsecAssignWorkspacePersist, assign_1)

        # The change lands while the round is pending...
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<late change>")]))
        assert rep == EditicsServerEventUnSaveLock(
            index=1, time=session.last_change_or_truncate_timestamp, syncChangesIndex=2
        )

        # ...so completing the round doesn't clean the session: the late change
        # is the first one the round didn't cover (the changes landing while a
        # round is pending are approximated through the session's last
        # change/truncate timestamp, their first timestamp not being tracked).
        rep = await alice_editics.send(
            _workspace_persist_outcome_event(persist_time=assign_1.persistTime, outcome="success")
        )
        assert rep is None
        assert await alice_editics.recv() == EditicsServerEventParsecWorkspacePersisted(
            persistTime=assign_1.persistTime, author=(coolorg.alice.device_id, 1)
        )
        assert (
            session.first_change_or_truncate_since_persist_timestamp
            == session.last_change_or_truncate_timestamp
        )

        await persist_clock.run_monitor_cycle(advance_ms=1_000)
        assign_2 = await alice_editics.recv()
        assert assign_2 == EditicsServerEventParsecAssignWorkspacePersist(
            persistTime=session.last_now,
            lastChangeTime=session.last_change_or_truncate_timestamp,
            reason="autoSave",
        )
        assign_2 = cast(EditicsServerEventParsecAssignWorkspacePersist, assign_2)
        assert assign_2.persistTime > assign_1.persistTime


@patch_backend_config_for_editics_persist()
async def test_persist_not_needed_when_clean(
    persist_clock: PersistClock,
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
) -> None:
    # A session whose state is fully persisted (here: a fresh session, whose
    # initial content comes from the workspace file by construction) never
    # gets any assignment, even with a connected editor and viewer.
    async with alice_editics.listen():
        await _auth_as_editor(alice_editics)

        async with bob_editics.listen():
            await _auth_as_viewer(bob_editics)
            # Alice is notified of Bob's join
            assert isinstance(await alice_editics.recv(), EditicsServerEventConnectState)

            session = _get_document_session(backend, coolorg, alice_editics.document_id)
            assert session.pending_persist is None
            # The monitor finds nothing to persist (probing the SSE stream for
            # the absence of an assignment would break it)
            await persist_clock.run_monitor_cycle()
            assert session.pending_persist is None
            await _assert_no_more_events(backend, coolorg, alice_editics)
            await _assert_no_more_events(backend, coolorg, bob_editics)


@patch_backend_config_for_editics_persist()
async def test_persisted_broadcast_reaches_viewers(
    persist_clock: PersistClock,
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
) -> None:
    async with bob_editics.listen(), alice_editics.listen():
        await _auth_as_viewer(bob_editics)
        await _auth_as_editor(alice_editics)

        # Bob is notified of Alice's join and of the initial content upload
        assert isinstance(await bob_editics.recv(), EditicsServerEventConnectState)
        assert await bob_editics.recv() == EditicsServerEventParsecInitialContentUploaded()

        session = _get_document_session(backend, coolorg, alice_editics.document_id)
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change 1>")]))
        assert rep == EditicsServerEventUnSaveLock(
            index=0, time=session.last_change_or_truncate_timestamp, syncChangesIndex=1
        )
        # The viewers also receive the changes broadcasts
        assert isinstance(await bob_editics.recv(), EditicsServerEventSaveChanges)

        rep = await alice_editics.send(EditicsClientEventParsecRequestWorkspacePersist())
        assert rep is None
        await persist_clock.run_monitor_cycle()
        assign = await alice_editics.recv()
        assert assign == EditicsServerEventParsecAssignWorkspacePersist(
            persistTime=session.last_now,
            lastChangeTime=session.last_change_or_truncate_timestamp,
            reason="participantRequest",
        )
        assign = cast(EditicsServerEventParsecAssignWorkspacePersist, assign)

        rep = await alice_editics.send(
            _workspace_persist_outcome_event(persist_time=assign.persistTime, outcome="success")
        )
        assert rep is None
        assert await alice_editics.recv() == EditicsServerEventParsecWorkspacePersisted(
            persistTime=assign.persistTime, author=(coolorg.alice.device_id, 2)
        )

        # The assign event only ever reached the assignee (otherwise Bob's
        # next event would be the assignment, not the completion broadcast),
        # but the completion broadcast reaches everyone, viewers included (so
        # every client handles the save state through a single code path).
        # Bob (the viewer) joined first, so Alice is participant #2.
        assert await bob_editics.recv() == EditicsServerEventParsecWorkspacePersisted(
            persistTime=assign.persistTime, author=(coolorg.alice.device_id, 2)
        )

        # Nothing else is left for Bob
        await _assert_no_more_events(backend, coolorg, bob_editics)


@pytest.mark.parametrize(
    "kind",
    (
        "bogus_persist_time",
        "outcome_from_non_assignee",
        "late_duplicate",
    ),
)
@patch_backend_config_for_editics_persist()
async def test_persist_outcome_must_match_assignment(
    persist_clock: PersistClock,
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
    kind: str,
) -> None:
    # The outcome is untrusted reporting: only an outcome echoing the pending
    # assignment's `persistTime` and coming from the assignee itself is
    # honored, anything else is ignored (the assignment stands).
    await wksp1_alice_gives_role(
        coolorg, backend, coolorg.bob.user_id, new_role=RealmRole.CONTRIBUTOR, wait_events=True
    )

    async with alice_editics.listen(), bob_editics.listen():
        await _establish_co_editing(alice_editics, bob_editics)
        session = _get_document_session(backend, coolorg, alice_editics.document_id)

        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change>")]))
        assert rep == EditicsServerEventUnSaveLock(
            index=0, time=session.last_change_or_truncate_timestamp, syncChangesIndex=1
        )

        rep = await alice_editics.send(EditicsClientEventParsecRequestWorkspacePersist())
        assert rep is None
        await persist_clock.run_monitor_cycle()
        assign = await alice_editics.recv()
        assert assign == EditicsServerEventParsecAssignWorkspacePersist(
            persistTime=session.last_now,
            lastChangeTime=session.last_change_or_truncate_timestamp,
            reason="participantRequest",
        )
        assign = cast(EditicsServerEventParsecAssignWorkspacePersist, assign)

        async def complete_round() -> None:
            rep = await alice_editics.send(
                _workspace_persist_outcome_event(persist_time=assign.persistTime, outcome="success")
            )
            assert rep is None
            assert await alice_editics.recv() == EditicsServerEventParsecWorkspacePersisted(
                persistTime=assign.persistTime, author=(coolorg.alice.device_id, 1)
            )
            assert session.first_change_or_truncate_since_persist_timestamp is None

        match kind:
            case "bogus_persist_time":
                # An outcome not echoing the assignment's `persistTime` is
                # ignored (it can only come from a buggy or malicious client)...
                rep = await alice_editics.send(
                    _workspace_persist_outcome_event(
                        persist_time=assign.persistTime - 1, outcome="success"
                    )
                )
                assert rep is None
                assert session.pending_persist is not None
                assert session.pending_persist.persist_time == assign.persistTime
                # ...so the correct outcome still completes the round: it
                # would have been ignored too (mismatched) had the bogus one
                # been accepted.
                await complete_round()

            case "outcome_from_non_assignee":
                # Ditto for an outcome coming from a participant that is not
                # the assignee, even with the right `persistTime`.
                rep = await bob_editics.send(
                    _workspace_persist_outcome_event(
                        persist_time=assign.persistTime, outcome="success"
                    )
                )
                assert rep is None
                assert session.pending_persist is not None
                await complete_round()

            case "late_duplicate":
                await complete_round()
                # A late duplicate outcome for the already completed round is
                # ignored (the bookkeeping is left untouched).
                rep = await alice_editics.send(
                    _workspace_persist_outcome_event(
                        persist_time=assign.persistTime, outcome="success"
                    )
                )
                assert rep is None
                assert session.first_change_or_truncate_since_persist_timestamp is None
                await _assert_no_more_events(backend, coolorg, alice_editics)

            case unknown:
                assert False, unknown


@pytest.mark.parametrize(
    "kind",
    ("request", "outcome"),
)
@patch_backend_config_for_editics_persist()
async def test_persist_client_events_from_viewer_are_rejected(
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
    kind: str,
) -> None:
    # The workspace persist client events are editor-only (the viewers' GUI has
    # no save button, so this can only come from a buggy/malicious client).
    async with alice_editics.listen():
        await _auth_as_editor(alice_editics)

    match kind:
        case "request":
            event = EditicsClientEventParsecRequestWorkspacePersist()
        case "outcome":
            event = _workspace_persist_outcome_event(persist_time=1, outcome="notReady")
        case unknown:
            assert False, unknown

    async with bob_editics.listen():
        await _auth_as_viewer(bob_editics)

        rep = await bob_editics.send(event)
        assert rep == EditicsServerEventDisconnectReason(code=4004, description="access deny")

        # The SSE connection is closed (drain what's buffered, then the
        # stream ends)...
        while True:
            try:
                await bob_editics.recv_raw()
            except StopAsyncIteration:
                break

        # ...and the participant is de-authenticated: only `auth` is
        # accepted now.
        with pytest.raises(RpcTransportError) as exc:
            await bob_editics.send(event)
        assert exc.value.rep.status_code == EditicsHttpStatus.ParticipantNotAuth.value


@patch_backend_config_for_editics_persist(min_wait_ms=50)
async def test_persist_assignee_affinity_and_tie_break(
    persist_clock: PersistClock,
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
) -> None:
    await wksp1_alice_gives_role(
        coolorg, backend, coolorg.bob.user_id, new_role=RealmRole.CONTRIBUTOR, wait_events=True
    )

    async with alice_editics.listen(), bob_editics.listen():
        await _establish_co_editing(alice_editics, bob_editics)
        session = _get_document_session(backend, coolorg, alice_editics.document_id)

        # 1) First round: both editors share the same (unknown) affinity, the
        #    tie is broken by taking the oldest participant (i.e. the smallest
        #    participant index: Alice, who joined first).
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change 1>")]))
        assert rep == EditicsServerEventUnSaveLock(
            index=0, time=session.last_change_or_truncate_timestamp, syncChangesIndex=1
        )
        await persist_clock.run_monitor_cycle(advance_ms=1_000)
        assign_1 = await alice_editics.recv()
        assert assign_1 == EditicsServerEventParsecAssignWorkspacePersist(
            persistTime=session.last_now,
            lastChangeTime=session.last_change_or_truncate_timestamp,
            reason="autoSave",
        )
        assign_1 = cast(EditicsServerEventParsecAssignWorkspacePersist, assign_1)
        # The pending assignment targets Alice (at most a single assignment can
        # be pending, so Bob was not assigned), whose stream delivered it
        assert session.pending_persist is not None
        assert session.pending_persist.assignee == alice_editics.participant_session_id
        # Bob only got the changes broadcast, not the assignment
        assert isinstance(await bob_editics.recv(), EditicsServerEventSaveChanges)

        rep = await alice_editics.send(
            _workspace_persist_outcome_event(persist_time=assign_1.persistTime, outcome="success")
        )
        assert rep is None
        assert await alice_editics.recv() == EditicsServerEventParsecWorkspacePersisted(
            persistTime=assign_1.persistTime, author=(coolorg.alice.device_id, 1)
        )
        assert await bob_editics.recv() == EditicsServerEventParsecWorkspacePersisted(
            persistTime=assign_1.persistTime, author=(coolorg.alice.device_id, 1)
        )
        assert (
            session.participants[alice_editics.participant_session_id].persist_affinity
            == PersistAffinity.LatestSuccess
        )

        # 2) A new change: Alice (the latest success) is now the preferred
        #    assignee over Bob (unknown affinity). Alice's stream first gets
        #    the broadcast of Bob's change, then the new assignment.
        rep = await bob_editics.send(_save_changes_event(changes=[(1, b"<change 2>")]))
        assert rep == EditicsServerEventUnSaveLock(
            index=1, time=session.last_change_or_truncate_timestamp, syncChangesIndex=2
        )
        assert isinstance(await alice_editics.recv(), EditicsServerEventSaveChanges)
        await persist_clock.run_monitor_cycle(advance_ms=1_000)
        assign_2 = await alice_editics.recv()
        assert assign_2 == EditicsServerEventParsecAssignWorkspacePersist(
            persistTime=session.last_now,
            lastChangeTime=session.last_change_or_truncate_timestamp,
            reason="autoSave",
        )
        assign_2 = cast(EditicsServerEventParsecAssignWorkspacePersist, assign_2)
        assert assign_2.persistTime > assign_1.persistTime

        # 3) Alice reports she is not ready (e.g. her document is still
        #    loading): her affinity drops below Bob's...
        rep = await alice_editics.send(
            _workspace_persist_outcome_event(persist_time=assign_2.persistTime, outcome="notReady")
        )
        assert rep is None
        assert (
            session.participants[alice_editics.participant_session_id].persist_affinity
            == PersistAffinity.PreviousNotReady
        )

        # ...so the next monitor cycle's re-election picks Bob, who completes
        # the round.
        await persist_clock.run_monitor_cycle(advance_ms=1_000)
        assign_3 = await bob_editics.recv()
        assert assign_3 == EditicsServerEventParsecAssignWorkspacePersist(
            persistTime=session.last_now,
            lastChangeTime=session.last_change_or_truncate_timestamp,
            reason="autoSave",
        )
        assign_3 = cast(EditicsServerEventParsecAssignWorkspacePersist, assign_3)
        assert assign_3.persistTime > assign_2.persistTime
        rep = await bob_editics.send(
            _workspace_persist_outcome_event(persist_time=assign_3.persistTime, outcome="success")
        )
        assert rep is None
        assert await bob_editics.recv() == EditicsServerEventParsecWorkspacePersisted(
            persistTime=assign_3.persistTime, author=(coolorg.bob.device_id, 2)
        )
        assert await alice_editics.recv() == EditicsServerEventParsecWorkspacePersisted(
            persistTime=assign_3.persistTime, author=(coolorg.bob.device_id, 2)
        )
        assert (
            session.participants[bob_editics.participant_session_id].persist_affinity
            == PersistAffinity.LatestSuccess
        )
        # Alice keeps her `PreviousNotReady` marker: she reported being not
        # ready *after* her round 1 success, and the `LatestSuccess` ->
        # `PreviousSuccess` demotion only applies to the participant currently
        # holding `LatestSuccess` (which Bob just took over, straight from
        # `Unknown`).
        assert (
            session.participants[alice_editics.participant_session_id].persist_affinity
            == PersistAffinity.PreviousNotReady
        )


@pytest.mark.parametrize("kind", ("viewer", "parked_editor"))
@patch_backend_config_for_editics_persist(min_wait_ms=50)
async def test_persist_is_never_assigned_to_non_editors(
    persist_clock: PersistClock,
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
    kind: str,
) -> None:
    # The assignment only ever targets an *established editor*: a viewer or a
    # newcomer parked behind the auth lock never gets one.
    match kind:
        case "viewer":
            async with bob_editics.listen(), alice_editics.listen():
                await _auth_as_viewer(bob_editics)
                await _auth_as_editor(alice_editics)
                # Bob is notified of Alice's join and of the initial content
                # upload
                assert isinstance(await bob_editics.recv(), EditicsServerEventConnectState)
                assert await bob_editics.recv() == EditicsServerEventParsecInitialContentUploaded()
                await _run_round_as_lone_editor(
                    persist_clock, backend, coolorg, alice_editics, bob_editics
                )

        case "parked_editor":
            await wksp1_alice_gives_role(
                coolorg,
                backend,
                coolorg.bob.user_id,
                new_role=RealmRole.CONTRIBUTOR,
                wait_events=True,
            )
            async with alice_editics.listen():
                # Alice joins as the first editor, hence taking the auth lock
                await _auth_as_editor(alice_editics)
                async with bob_editics.listen():
                    # Bob joins as an editor but is parked behind Alice's auth
                    # lock: he still receives the broadcasts, but cannot take
                    # part in the session until the lock is released.
                    rep = await bob_editics.send(_auth_event(mode="edit"))
                    assert isinstance(rep, EditicsServerEventWaitAuth)
                    # Alice is notified of Bob parking behind her auth lock
                    assert isinstance(await alice_editics.recv(), EditicsServerEventConnectState)
                    await _run_round_as_lone_editor(
                        persist_clock, backend, coolorg, alice_editics, bob_editics
                    )

        case unknown:
            assert False, unknown


async def _run_round_as_lone_editor(
    persist_clock: PersistClock,
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
) -> None:
    """
    Have Alice (the only established editor) save a change and run the persist
    round to completion: Bob only ever receives the broadcasts, never the
    assignment (had he been assigned, his next event below would be the
    assignment instead of the completion broadcast).
    """
    session = _get_document_session(backend, coolorg, alice_editics.document_id)
    alice = session.participants[alice_editics.participant_session_id]

    rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change>")]))
    assert rep == EditicsServerEventUnSaveLock(
        index=0, time=session.last_change_or_truncate_timestamp, syncChangesIndex=1
    )
    # Bob only receives the changes broadcast...
    assert isinstance(await bob_editics.recv(), EditicsServerEventSaveChanges)
    # ...while the assignment goes to Alice (the only established editor)
    await persist_clock.run_monitor_cycle(advance_ms=1_000)
    assign = await alice_editics.recv()
    assert assign == EditicsServerEventParsecAssignWorkspacePersist(
        persistTime=session.last_now,
        lastChangeTime=session.last_change_or_truncate_timestamp,
        reason="autoSave",
    )
    assign = cast(EditicsServerEventParsecAssignWorkspacePersist, assign)

    rep = await alice_editics.send(
        _workspace_persist_outcome_event(persist_time=assign.persistTime, outcome="success")
    )
    assert rep is None
    persisted = EditicsServerEventParsecWorkspacePersisted(
        persistTime=assign.persistTime, author=(alice.device_id, alice.index)
    )
    assert await alice_editics.recv() == persisted
    # Bob also receives the completion broadcast (the save state is handled
    # through a single code path on every client)
    assert await bob_editics.recv() == persisted

    # Nothing else was pushed to either participant
    await _assert_no_more_events(backend, coolorg, bob_editics)
    await _assert_no_more_events(backend, coolorg, alice_editics)


@patch_backend_config_for_editics_persist()
async def test_persist_not_ready_reelection(
    persist_clock: PersistClock,
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
) -> None:
    await wksp1_alice_gives_role(
        coolorg, backend, coolorg.bob.user_id, new_role=RealmRole.CONTRIBUTOR, wait_events=True
    )

    async with alice_editics.listen(), bob_editics.listen():
        await _establish_co_editing(alice_editics, bob_editics)
        session = _get_document_session(backend, coolorg, alice_editics.document_id)

        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change>")]))
        assert rep == EditicsServerEventUnSaveLock(
            index=0, time=session.last_change_or_truncate_timestamp, syncChangesIndex=1
        )
        rep = await alice_editics.send(EditicsClientEventParsecRequestWorkspacePersist())
        assert rep is None
        await persist_clock.run_monitor_cycle()
        assign_1 = await alice_editics.recv()
        assert assign_1 == EditicsServerEventParsecAssignWorkspacePersist(
            persistTime=session.last_now,
            lastChangeTime=session.last_change_or_truncate_timestamp,
            reason="participantRequest",
        )
        assign_1 = cast(EditicsServerEventParsecAssignWorkspacePersist, assign_1)

        # The assignee cannot run the persist right now (e.g. its document is
        # still loading): the round is retried on another editor.
        rep = await alice_editics.send(
            _workspace_persist_outcome_event(persist_time=assign_1.persistTime, outcome="notReady")
        )
        assert rep is None
        # The voided assignment left the unpersisted-changes tracking
        # untouched: the re-election below still sees the session as needing
        # a persist, and the auto-save hard limit keeps counting from the
        # same change.
        assert session.first_change_or_truncate_since_persist_timestamp is not None
        assert (
            session.first_change_or_truncate_since_persist_timestamp
            == session.last_change_or_truncate_timestamp
        )

        # The re-election (during the next monitor cycle) keeps the manual
        # request pending (i.e. the round keeps its `participantRequest`
        # reason) and prefers Bob (Alice's affinity dropped with the
        # `notReady`). Bob's stream first gets the broadcast of Alice's
        # change, then the re-elected assignment.
        await persist_clock.run_monitor_cycle()
        assert isinstance(await bob_editics.recv(), EditicsServerEventSaveChanges)
        assign_2 = await bob_editics.recv()
        assert assign_2 == EditicsServerEventParsecAssignWorkspacePersist(
            persistTime=session.last_now,
            lastChangeTime=session.last_change_or_truncate_timestamp,
            reason="participantRequest",
        )
        assign_2 = cast(EditicsServerEventParsecAssignWorkspacePersist, assign_2)
        assert assign_2.persistTime > assign_1.persistTime

        # A late success outcome from Alice for her voided assignment is
        # ignored (the assignment she reports on is long gone).
        rep = await alice_editics.send(
            _workspace_persist_outcome_event(persist_time=assign_1.persistTime, outcome="success")
        )
        assert rep is None
        assert session.pending_persist is not None
        assert session.pending_persist.persist_time == assign_2.persistTime

        # Bob completes the round: the completion broadcast reaches everyone.
        rep = await bob_editics.send(
            _workspace_persist_outcome_event(persist_time=assign_2.persistTime, outcome="success")
        )
        assert rep is None
        assert await bob_editics.recv() == EditicsServerEventParsecWorkspacePersisted(
            persistTime=assign_2.persistTime, author=(coolorg.bob.device_id, 2)
        )
        assert await alice_editics.recv() == EditicsServerEventParsecWorkspacePersisted(
            persistTime=assign_2.persistTime, author=(coolorg.bob.device_id, 2)
        )
        # The round covered the whole session state: the workspace file is up
        # to date
        assert session.first_change_or_truncate_since_persist_timestamp is None


@patch_backend_config_for_editics_persist(attempt_timeout_ms=100)
async def test_persist_timeout_reelection(
    persist_clock: PersistClock,
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
) -> None:
    await wksp1_alice_gives_role(
        coolorg, backend, coolorg.bob.user_id, new_role=RealmRole.CONTRIBUTOR, wait_events=True
    )

    async with alice_editics.listen(), bob_editics.listen():
        await _establish_co_editing(alice_editics, bob_editics)
        session = _get_document_session(backend, coolorg, alice_editics.document_id)

        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change>")]))
        assert rep == EditicsServerEventUnSaveLock(
            index=0, time=session.last_change_or_truncate_timestamp, syncChangesIndex=1
        )
        rep = await alice_editics.send(EditicsClientEventParsecRequestWorkspacePersist())
        assert rep is None
        await persist_clock.run_monitor_cycle()
        assign_1 = await alice_editics.recv()
        assert assign_1 == EditicsServerEventParsecAssignWorkspacePersist(
            persistTime=session.last_now,
            lastChangeTime=session.last_change_or_truncate_timestamp,
            reason="participantRequest",
        )
        assign_1 = cast(EditicsServerEventParsecAssignWorkspacePersist, assign_1)

        # The assignee never answers: once the clock has moved past the
        # attempt timeout, the assignment is voided, the assignee's affinity
        # drops to `LatestFailure`, and the still-pending request is
        # re-assigned to another editor. Bob's stream first gets the
        # broadcast of Alice's change, then the re-elected assignment.
        await persist_clock.run_monitor_cycle(advance_ms=1_000)
        # The voided assignment left the unpersisted-changes tracking
        # untouched: the re-election below still sees the session as needing
        # a persist, and the auto-save hard limit keeps counting from the
        # same change.
        assert session.first_change_or_truncate_since_persist_timestamp is not None
        assert (
            session.first_change_or_truncate_since_persist_timestamp
            == session.last_change_or_truncate_timestamp
        )
        assert isinstance(await bob_editics.recv(), EditicsServerEventSaveChanges)
        assign_2 = await bob_editics.recv()
        assert assign_2 == EditicsServerEventParsecAssignWorkspacePersist(
            persistTime=session.last_now,
            lastChangeTime=session.last_change_or_truncate_timestamp,
            reason="participantRequest",
        )
        assign_2 = cast(EditicsServerEventParsecAssignWorkspacePersist, assign_2)
        assert assign_2.persistTime > assign_1.persistTime
        assert (
            session.participants[alice_editics.participant_session_id].persist_affinity
            == PersistAffinity.LatestFailure
        )

        # Ditto when Bob doesn't answer: Bob takes the `LatestFailure`, and
        # Alice is demoted from `LatestFailure` to `PreviousFailure` (which
        # still beats Bob's).
        await persist_clock.run_monitor_cycle(advance_ms=1_000)
        assign_3 = await alice_editics.recv()
        assert assign_3 == EditicsServerEventParsecAssignWorkspacePersist(
            persistTime=session.last_now,
            lastChangeTime=session.last_change_or_truncate_timestamp,
            reason="participantRequest",
        )
        assign_3 = cast(EditicsServerEventParsecAssignWorkspacePersist, assign_3)
        assert assign_3.persistTime > assign_2.persistTime
        assert (
            session.participants[bob_editics.participant_session_id].persist_affinity
            == PersistAffinity.LatestFailure
        )
        assert (
            session.participants[alice_editics.participant_session_id].persist_affinity
            == PersistAffinity.PreviousFailure
        )

        # Alice finally answers: the round completes.
        rep = await alice_editics.send(
            _workspace_persist_outcome_event(persist_time=assign_3.persistTime, outcome="success")
        )
        assert rep is None
        assert await alice_editics.recv() == EditicsServerEventParsecWorkspacePersisted(
            persistTime=assign_3.persistTime, author=(coolorg.alice.device_id, 1)
        )
        assert await bob_editics.recv() == EditicsServerEventParsecWorkspacePersisted(
            persistTime=assign_3.persistTime, author=(coolorg.alice.device_id, 1)
        )
        # The round covered the whole session state: the workspace file is up
        # to date
        assert session.first_change_or_truncate_since_persist_timestamp is None


@pytest.mark.parametrize("kind", ("close", "sse_drop"))
@patch_backend_config_for_editics_persist()
async def test_persist_assignee_departure_reelects(
    persist_clock: PersistClock,
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
    kind: str,
) -> None:
    await wksp1_alice_gives_role(
        coolorg, backend, coolorg.bob.user_id, new_role=RealmRole.CONTRIBUTOR, wait_events=True
    )

    # Alice uploads the initial content before anyone connects: the
    # participant indexes are assigned on first registration (here: the
    # upload), so she becomes the session's oldest participant and hence wins
    # the affinity tie-breaks against Bob (the first round must target her,
    # since she is the assignee whose departure this test is about).
    await alice_editics.upload_initial_content(key_index=1, parts=[b"<bin>"])

    async with bob_editics.listen():
        async with alice_editics.listen():
            await _establish_co_editing(alice_editics, bob_editics, upload_initial_content=False)
            session = _get_document_session(backend, coolorg, alice_editics.document_id)

            rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change>")]))
            assert rep == EditicsServerEventUnSaveLock(
                index=0, time=session.last_change_or_truncate_timestamp, syncChangesIndex=1
            )
            rep = await alice_editics.send(EditicsClientEventParsecRequestWorkspacePersist())
            assert rep is None
            await persist_clock.run_monitor_cycle()
            assign_1 = await alice_editics.recv()
            assert assign_1 == EditicsServerEventParsecAssignWorkspacePersist(
                persistTime=session.last_now,
                lastChangeTime=session.last_change_or_truncate_timestamp,
                reason="participantRequest",
            )
            assign_1 = cast(EditicsServerEventParsecAssignWorkspacePersist, assign_1)

            if kind == "close":
                # Alice (the assignee) leaves the session orderly
                rep = await alice_editics.send(EditicsClientEventClose())
                assert rep is None

        # Exiting `alice_editics.listen()` is a no-op for `close` (the
        # participant already left), and *is* the departure for `sse_drop`
        # (e.g. Alice crashed): in both cases the pending assignment is voided
        # (any late outcome Alice may still send would be mismatched through
        # `persistTime`) and the still-pending request is re-assigned to Bob.
        #
        # Bob's stream: the changes broadcast, then the departure broadcast,
        # then the re-elected assignment.
        #
        # The voided assignment left the unpersisted-changes tracking
        # untouched: the re-election below still sees the session as needing
        # a persist.
        assert session.first_change_or_truncate_since_persist_timestamp is not None
        assert isinstance(await bob_editics.recv(), EditicsServerEventSaveChanges)
        assert isinstance(await bob_editics.recv(), EditicsServerEventConnectState)
        await persist_clock.run_monitor_cycle()
        assign_2 = await bob_editics.recv()
        assert assign_2 == EditicsServerEventParsecAssignWorkspacePersist(
            persistTime=session.last_now,
            lastChangeTime=session.last_change_or_truncate_timestamp,
            reason="participantRequest",
        )
        assign_2 = cast(EditicsServerEventParsecAssignWorkspacePersist, assign_2)
        assert assign_2.persistTime > assign_1.persistTime

        # Bob completes the round.
        rep = await bob_editics.send(
            _workspace_persist_outcome_event(persist_time=assign_2.persistTime, outcome="success")
        )
        assert rep is None
        assert await bob_editics.recv() == EditicsServerEventParsecWorkspacePersisted(
            persistTime=assign_2.persistTime, author=(coolorg.bob.device_id, 2)
        )
        # The round covered the whole session state: the workspace file is up
        # to date
        assert session.first_change_or_truncate_since_persist_timestamp is None


@patch_backend_config_for_editics_persist(min_wait_ms=50)
async def test_persist_no_editor_then_join(
    persist_clock: PersistClock,
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
) -> None:
    await wksp1_alice_gives_role(
        coolorg, backend, coolorg.bob.user_id, new_role=RealmRole.CONTRIBUTOR, wait_events=True
    )

    async with alice_editics.listen():
        await _auth_as_editor(alice_editics)
        session = _get_document_session(backend, coolorg, alice_editics.document_id)
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change>")]))
        assert rep == EditicsServerEventUnSaveLock(
            index=0, time=session.last_change_or_truncate_timestamp, syncChangesIndex=1
        )

    # Alice's connection drops while the session has unpersisted changes, but
    # with no other editor the round cannot be re-assigned: the session stays
    # marked as needing a persist (and survives, so Alice's participant session
    # could still be restored).
    assert session.pending_persist is None
    assert session.first_change_or_truncate_since_persist_timestamp is not None

    # An editor joining later is the only chance to persist the changes left
    # behind (e.g. the previous editor crashed before persisting): the round
    # is auto-assigned to him right away.
    async with bob_editics.listen():
        rep = await bob_editics.send(_auth_event(mode="edit"))
        assert rep is None
        assert isinstance(await bob_editics.recv(), EditicsServerEventAuthChanges)
        assert isinstance(await bob_editics.recv(), EditicsServerEventAuth)

        await persist_clock.run_monitor_cycle(advance_ms=1_000)
        assign = await bob_editics.recv()
        assert assign == EditicsServerEventParsecAssignWorkspacePersist(
            persistTime=session.last_now,
            lastChangeTime=session.last_change_or_truncate_timestamp,
            reason="autoSave",
        )
        assign = cast(EditicsServerEventParsecAssignWorkspacePersist, assign)

        rep = await bob_editics.send(
            _workspace_persist_outcome_event(persist_time=assign.persistTime, outcome="success")
        )
        assert rep is None
        assert await bob_editics.recv() == EditicsServerEventParsecWorkspacePersisted(
            persistTime=assign.persistTime, author=(coolorg.bob.device_id, 2)
        )
        # The round covered the whole session state: the workspace file is up
        # to date
        assert session.first_change_or_truncate_since_persist_timestamp is None


@patch_backend_config_for_editics_persist(min_wait_ms=500)
async def test_persist_autosave_min_wait(
    persist_clock: PersistClock,
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
) -> None:
    # The auto-save lets the changes settle for `min_wait` before starting a
    # round (so the changes arriving in a typing burst are persisted as a
    # single round).
    async with alice_editics.listen():
        await _auth_as_editor(alice_editics)
        session = _get_document_session(backend, coolorg, alice_editics.document_id)

        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change>")]))
        assert rep == EditicsServerEventUnSaveLock(
            index=0, time=session.last_change_or_truncate_timestamp, syncChangesIndex=1
        )

        # No round is started before the min wait has elapsed: the monitor
        # cycle below runs with the clock still short of it (probing the SSE
        # stream for the absence of an assignment would break the connection).
        await persist_clock.run_monitor_cycle(advance_ms=250)
        assert session.pending_persist is None

        await persist_clock.run_monitor_cycle(advance_ms=1_000)
        assign = await alice_editics.recv()
        assert assign == EditicsServerEventParsecAssignWorkspacePersist(
            persistTime=session.last_now,
            lastChangeTime=session.last_change_or_truncate_timestamp,
            reason="autoSave",
        )


@patch_backend_config_for_editics_persist(max_wait_ms=500)
async def test_persist_autosave_max_wait(
    persist_clock: PersistClock,
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
) -> None:
    # `min_wait` is never reached here (a session whose changes keep coming
    # would never be auto-saved), but the `max_wait` hard limit forces the
    # round. The limit is counted from the oldest change not yet persisted
    # (and not from the last persist): a modification arriving long after the
    # last persist must still get the chance to batch the subsequent changes.
    async with alice_editics.listen():
        await _auth_as_editor(alice_editics)
        session = _get_document_session(backend, coolorg, alice_editics.document_id)

        # The session has been open (way) longer than the limit when its first
        # modification lands
        persist_clock.advance(ms=10_000)

        # No round is started right away: the modification has just landed, so
        # the settling window is not over yet (counting the limit from the
        # last persist would instead fire a round on the very first
        # modification of this never-persisted session).
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change 1>")]))
        assert rep == EditicsServerEventUnSaveLock(
            index=0, time=session.last_change_or_truncate_timestamp, syncChangesIndex=1
        )
        assert session.first_change_or_truncate_since_persist_timestamp is not None
        await persist_clock.run_monitor_cycle(advance_ms=250)
        assert session.pending_persist is None

        # ...but the hard limit eventually forces the round.
        await persist_clock.run_monitor_cycle(advance_ms=1_000)
        assign_1 = await alice_editics.recv()
        assert assign_1 == EditicsServerEventParsecAssignWorkspacePersist(
            persistTime=session.last_now,
            lastChangeTime=session.last_change_or_truncate_timestamp,
            reason="autoSave",
        )
        assign_1 = cast(EditicsServerEventParsecAssignWorkspacePersist, assign_1)

        rep = await alice_editics.send(
            _workspace_persist_outcome_event(persist_time=assign_1.persistTime, outcome="success")
        )
        assert rep is None
        assert await alice_editics.recv() == EditicsServerEventParsecWorkspacePersisted(
            persistTime=assign_1.persistTime, author=(coolorg.alice.device_id, 1)
        )
        # The round covered the whole session state: the workspace file is up
        # to date
        assert session.first_change_or_truncate_since_persist_timestamp is None

        # Ditto on an already-persisted session: a modification arriving long
        # after the last persist still gets the settling window (the clock is
        # way past the limit here, but the limit counts from the modification).
        persist_clock.advance(ms=10_000)
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change 2>")]))
        assert rep == EditicsServerEventUnSaveLock(
            index=1, time=session.last_change_or_truncate_timestamp, syncChangesIndex=2
        )
        await persist_clock.run_monitor_cycle(advance_ms=250)
        assert session.pending_persist is None

        await persist_clock.run_monitor_cycle(advance_ms=1_000)
        assign_2 = await alice_editics.recv()
        assert assign_2 == EditicsServerEventParsecAssignWorkspacePersist(
            persistTime=session.last_now,
            lastChangeTime=session.last_change_or_truncate_timestamp,
            reason="autoSave",
        )
        assign_2 = cast(EditicsServerEventParsecAssignWorkspacePersist, assign_2)
        assert assign_2.persistTime > assign_1.persistTime
