# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from typing import Literal

import anyio
import pytest

from parsec._parsec import RealmRole
from parsec.asgi.editics import EditicsHttpStatus
from parsec.editics_protocol import (
    EditicsClientEventAuth,
    EditicsClientEventAuthReconnect,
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
    EditicsTimestampMs,
)
from tests.common import (
    Backend,
    CoolorgRpcClients,
    EditicsSessionClient,
    RpcTransportError,
    patch_backend_config_for_editics,
    wksp1_alice_gives_role,
)

# Time we give the SSE stream to prove it has nothing more to deliver (i.e.
# asserting the absence of an unexpected event).
NOTHING_MORE_TIMEOUT = 0.3

type WorkspacePersistOutcome = Literal[
    "success",
    "desynchronized",
    "notReady",
    "notAllowed",
    "syncFailed",
    "confined",
    "internalError",
]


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
    *,
    persist_time: EditicsTimestampMs,
    outcome: WorkspacePersistOutcome,
    covered_changes_index: int | None = None,
) -> EditicsClientEventParsecWorkspacePersistOutcome:
    return EditicsClientEventParsecWorkspacePersistOutcome(
        persistTime=persist_time,
        outcome=outcome,
        coveredChangesIndex=covered_changes_index,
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
    alice_editics: EditicsSessionClient, bob_editics: EditicsSessionClient
) -> None:
    """
    Setup Alice and Bob as co-editors: Alice takes the auth lock as the first
    editor, Bob gets parked behind it, then Alice releases the lock.
    """
    # The initial content must be uploaded before any editor modification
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


def _get_document_session(backend: Backend, coolorg: CoolorgRpcClients, document_id):
    return backend.editics._document_sessions[
        (coolorg.alice.organization_id, coolorg.wksp1_id, document_id)
    ]


async def _assert_no_more_events(editics: EditicsSessionClient) -> None:
    with pytest.raises(TimeoutError):
        with anyio.fail_after(NOTHING_MORE_TIMEOUT):
            await editics.recv()


@patch_backend_config_for_editics()
async def test_workspace_persist_user_request(
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
) -> None:
    async with alice_editics.listen():
        await _auth_as_editor(alice_editics)
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change 1>")]))
        assert isinstance(rep, EditicsServerEventUnSaveLock)
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change 2>")]))
        assert isinstance(rep, EditicsServerEventUnSaveLock)

        # The end-user asks for a save: the requester is the assignee (fast path),
        # and the HTTP reply is 204 no content (the completion is learned through
        # the `parsecWorkspacePersisted` broadcast).
        rep = await alice_editics.send(EditicsClientEventParsecRequestWorkspacePersist())
        assert rep is None
        assign_1 = await alice_editics.recv()
        assert isinstance(assign_1, EditicsServerEventParsecAssignWorkspacePersist)
        assert assign_1.reason == "userRequest"
        assert assign_1.changesIndex == 2

        # Report a success with an out-of-bounds covered change index: the server
        # clamps it (the outcome is untrusted reporting).
        rep = await alice_editics.send(
            _workspace_persist_outcome_event(
                persist_time=assign_1.persistTime, outcome="success", covered_changes_index=1000
            )
        )
        assert rep is None
        persisted_1 = await alice_editics.recv()
        assert isinstance(persisted_1, EditicsServerEventParsecWorkspacePersisted)
        assert persisted_1.persistTime == assign_1.persistTime
        assert persisted_1.coveredChangesIndex == 2
        assert persisted_1.author[1] == 1

        session = _get_document_session(backend, coolorg, alice_editics.document_id)
        assert session.persisted_changes_index == 2
        assert session.history_truncated_since_persist is False
        assert session.pending_workspace_persist is None

        # The session is clean, but a user request always goes through: the
        # requester's save indicator resolves on the completion broadcast (and
        # the export is idempotent).
        rep = await alice_editics.send(EditicsClientEventParsecRequestWorkspacePersist())
        assert rep is None
        assign_2 = await alice_editics.recv()
        assert isinstance(assign_2, EditicsServerEventParsecAssignWorkspacePersist)
        assert assign_2.reason == "userRequest"
        # The assignment timestamps are strictly monotonic
        assert assign_2.persistTime > assign_1.persistTime


@patch_backend_config_for_editics()
async def test_workspace_persisted_broadcast_reaches_viewers(
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
) -> None:
    async with bob_editics.listen(), alice_editics.listen():
        await _auth_as_viewer(bob_editics)
        await _auth_as_editor(alice_editics)

        # Bob is notified of Alice's join...
        assert isinstance(await bob_editics.recv(), EditicsServerEventConnectState)

        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change 1>")]))
        assert isinstance(rep, EditicsServerEventUnSaveLock)
        # The viewers are notified of the initial content upload...
        assert isinstance(await bob_editics.recv(), EditicsServerEventParsecInitialContentUploaded)
        # ...and also receive the changes broadcasts
        assert isinstance(await bob_editics.recv(), EditicsServerEventSaveChanges)

        rep = await alice_editics.send(EditicsClientEventParsecRequestWorkspacePersist())
        assert rep is None
        assign = await alice_editics.recv()
        assert isinstance(assign, EditicsServerEventParsecAssignWorkspacePersist)

        rep = await alice_editics.send(
            _workspace_persist_outcome_event(
                persist_time=assign.persistTime, outcome="success", covered_changes_index=1
            )
        )
        assert rep is None

        # The assign event only ever reached the assignee (otherwise Bob's next
        # event would be the assign, not the completion broadcast), but the
        # completion broadcast reaches everyone, viewers included (so every
        # client handles the save state through a single code path).
        persisted = await bob_editics.recv()
        assert isinstance(persisted, EditicsServerEventParsecWorkspacePersisted)
        assert persisted.persistTime == assign.persistTime
        assert persisted.coveredChangesIndex == 1
        # Bob (the viewer) joined first, so Alice is participant #2
        assert persisted.author[1] == 2

        # Nothing else is left for Bob (note this is the last use of Bob's SSE
        # connection: the cancellation of the absent-event check below leaves
        # the HTTP connection in a broken state).
        await _assert_no_more_events(bob_editics)


@pytest.mark.parametrize(
    "event_builder",
    (
        lambda: EditicsClientEventParsecRequestWorkspacePersist(),
        lambda: _workspace_persist_outcome_event(
            persist_time=1, outcome="internalError", covered_changes_index=None
        ),
    ),
    ids=("request", "outcome"),
)
@patch_backend_config_for_editics()
async def test_workspace_persist_client_events_from_viewer_are_rejected(
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
    event_builder,
) -> None:
    # The workspace persist client events are editor-only (the viewers' GUI has
    # no save button, so this can only come from a buggy/malicious client).
    async with alice_editics.listen():
        await _auth_as_editor(alice_editics)

    event = event_builder()

    async with bob_editics.listen():
        await _auth_as_viewer(bob_editics)

        rep = await bob_editics.send(event)
        assert isinstance(rep, EditicsServerEventDisconnectReason)
        assert rep.code == 4004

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


@patch_backend_config_for_editics()
async def test_workspace_persist_outcome_must_match_the_assignment(
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
) -> None:
    async with alice_editics.listen():
        await _auth_as_editor(alice_editics)
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change 1>")]))
        assert isinstance(rep, EditicsServerEventUnSaveLock)

        rep = await alice_editics.send(EditicsClientEventParsecRequestWorkspacePersist())
        assert rep is None
        assign = await alice_editics.recv()
        assert isinstance(assign, EditicsServerEventParsecAssignWorkspacePersist)

        # An outcome not echoing the assignment's `persistTime` is ignored (it
        # can only come from a buggy or malicious client, the assignment stands)...
        rep = await alice_editics.send(
            _workspace_persist_outcome_event(
                persist_time=assign.persistTime - 1, outcome="success", covered_changes_index=1
            )
        )
        assert rep is None

        # ...so the correct outcome still completes the round: it would have
        # been ignored too (mismatched) had the bogus one been accepted.
        rep = await alice_editics.send(
            _workspace_persist_outcome_event(
                persist_time=assign.persistTime, outcome="success", covered_changes_index=1
            )
        )
        assert rep is None
        assert isinstance(await alice_editics.recv(), EditicsServerEventParsecWorkspacePersisted)

        # A late outcome for an already completed round is ignored (the
        # bookkeeping is left untouched).
        session = _get_document_session(backend, coolorg, alice_editics.document_id)
        assert session.pending_workspace_persist is None
        assert session.persisted_changes_index == 1
        rep = await alice_editics.send(
            _workspace_persist_outcome_event(
                persist_time=assign.persistTime, outcome="success", covered_changes_index=1
            )
        )
        assert rep is None
        assert session.pending_workspace_persist is None
        assert session.persisted_changes_index == 1
        await _assert_no_more_events(alice_editics)


@patch_backend_config_for_editics()
async def test_workspace_persist_failure_reelection_is_bounded(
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

        # Bob is the author of the last change: he is the preferred assignee
        # whenever the election doesn't have a better candidate (i.e. a requester).
        rep = await bob_editics.send(_save_changes_event(changes=[(1, b"<change from Bob>")]))
        assert isinstance(rep, EditicsServerEventUnSaveLock)
        assert isinstance(await alice_editics.recv(), EditicsServerEventSaveChanges)

        # 1) Alice (the requester) is the assignee, but reports a failure another
        #    editor may recover from: the round is retried on another editor.
        rep = await alice_editics.send(EditicsClientEventParsecRequestWorkspacePersist())
        assert rep is None
        assign_1 = await alice_editics.recv()
        assert isinstance(assign_1, EditicsServerEventParsecAssignWorkspacePersist)
        assert assign_1.reason == "userRequest"

        rep = await alice_editics.send(
            _workspace_persist_outcome_event(
                persist_time=assign_1.persistTime, outcome="notAllowed"
            )
        )
        assert rep is None

        # The re-election keeps the original reason, and prefers Bob (the author
        # of the last change).
        assign_2 = await bob_editics.recv()
        assert isinstance(assign_2, EditicsServerEventParsecAssignWorkspacePersist)
        assert assign_2.reason == "userRequest"
        assert assign_2.persistTime > assign_1.persistTime

        # A late success outcome of the re-elected assignee (Alice) is ignored:
        # her assignment was voided by the re-election.
        rep = await alice_editics.send(
            _workspace_persist_outcome_event(
                persist_time=assign_1.persistTime, outcome="success", covered_changes_index=1
            )
        )
        assert rep is None

        # 2) Bob fails too, twice: the round gives up after
        #    `MAX_WORKSPACE_PERSIST_ASSIGNMENT_ATTEMPTS` assignments.
        rep = await bob_editics.send(
            _workspace_persist_outcome_event(persist_time=assign_2.persistTime, outcome="notReady")
        )
        assert rep is None
        assign_3 = await bob_editics.recv()
        assert isinstance(assign_3, EditicsServerEventParsecAssignWorkspacePersist)
        assert assign_3.persistTime > assign_2.persistTime

        rep = await bob_editics.send(
            _workspace_persist_outcome_event(persist_time=assign_3.persistTime, outcome="notReady")
        )
        assert rep is None
        # The round is given up on: no assignment in flight anymore.
        session = _get_document_session(backend, coolorg, alice_editics.document_id)
        assert session.pending_workspace_persist is None

        # 3) A new request starts a fresh round (the attempts counter is reset).
        rep = await alice_editics.send(EditicsClientEventParsecRequestWorkspacePersist())
        assert rep is None
        assign_4 = await alice_editics.recv()
        assert isinstance(assign_4, EditicsServerEventParsecAssignWorkspacePersist)
        assert assign_4.persistTime > assign_3.persistTime

        rep = await alice_editics.send(
            _workspace_persist_outcome_event(
                persist_time=assign_4.persistTime, outcome="success", covered_changes_index=1
            )
        )
        assert rep is None
        assert isinstance(await alice_editics.recv(), EditicsServerEventParsecWorkspacePersisted)
        assert isinstance(await bob_editics.recv(), EditicsServerEventParsecWorkspacePersisted)


@patch_backend_config_for_editics()
async def test_workspace_persist_assignee_departure_reelects(
    coolorg: CoolorgRpcClients,
    backend: Backend,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
) -> None:
    await wksp1_alice_gives_role(
        coolorg, backend, coolorg.bob.user_id, new_role=RealmRole.CONTRIBUTOR, wait_events=True
    )

    async with bob_editics.listen():
        async with alice_editics.listen():
            await _establish_co_editing(alice_editics, bob_editics)

            rep = await alice_editics.send(EditicsClientEventParsecRequestWorkspacePersist())
            assert rep is None
            assign = await alice_editics.recv()
            assert isinstance(assign, EditicsServerEventParsecAssignWorkspacePersist)

        # Alice (the assignee) leaves the session: the assignment is voided (any
        # late outcome she may still send is mismatched through `persistTime`)
        # and handed to another editor.

        # Bob first gets the assignment (the re-election happens before the
        # departure broadcast)...
        reassign = await bob_editics.recv()
        assert isinstance(reassign, EditicsServerEventParsecAssignWorkspacePersist)
        assert reassign.reason == "userRequest"
        assert reassign.persistTime > assign.persistTime

        # ...then the departure broadcast.
        assert isinstance(await bob_editics.recv(), EditicsServerEventConnectState)

        # Bob completes the persist.
        rep = await bob_editics.send(
            _workspace_persist_outcome_event(
                persist_time=reassign.persistTime, outcome="success", covered_changes_index=0
            )
        )
        assert rep is None
        persisted = await bob_editics.recv()
        assert isinstance(persisted, EditicsServerEventParsecWorkspacePersisted)
        assert persisted.persistTime == reassign.persistTime


@patch_backend_config_for_editics()
async def test_workspace_persist_participant_left_trigger(
    coolorg: CoolorgRpcClients,
    backend: Backend,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
) -> None:
    await wksp1_alice_gives_role(
        coolorg, backend, coolorg.bob.user_id, new_role=RealmRole.CONTRIBUTOR, wait_events=True
    )

    async with bob_editics.listen():
        async with alice_editics.listen():
            await _establish_co_editing(alice_editics, bob_editics)

            rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change>")]))
            assert isinstance(rep, EditicsServerEventUnSaveLock)
            # Bob receives the changes broadcast
            assert isinstance(await bob_editics.recv(), EditicsServerEventSaveChanges)

        # Alice's transport connection drops (e.g. she crashed) while the session
        # still has changes not persisted into the workspace file: Bob is assigned
        # the persist so that someone still ensures the file tracks the session.

        # The departure broadcast comes first...
        assert isinstance(await bob_editics.recv(), EditicsServerEventConnectState)

        # ...then the persist assignment.
        assign = await bob_editics.recv()
        assert isinstance(assign, EditicsServerEventParsecAssignWorkspacePersist)
        assert assign.reason == "participantLeft"
        assert assign.changesIndex == 1

        rep = await bob_editics.send(
            _workspace_persist_outcome_event(
                persist_time=assign.persistTime, outcome="success", covered_changes_index=1
            )
        )
        assert rep is None
        assert isinstance(await bob_editics.recv(), EditicsServerEventParsecWorkspacePersisted)


@patch_backend_config_for_editics()
async def test_workspace_persist_catch_up_on_lone_editor_join(
    coolorg: CoolorgRpcClients,
    backend: Backend,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
) -> None:
    await wksp1_alice_gives_role(
        coolorg, backend, coolorg.bob.user_id, new_role=RealmRole.CONTRIBUTOR, wait_events=True
    )

    async with alice_editics.listen():
        await _auth_as_editor(alice_editics)
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change>")]))
        assert isinstance(rep, EditicsServerEventUnSaveLock)

    # Alice's connection drops while the session has unpersisted changes: the
    # departure trigger finds no other editor, so nothing is assigned (and the
    # session survives, so her participant session can be restored).
    session = _get_document_session(backend, coolorg, alice_editics.document_id)
    assert session.pending_workspace_persist is None

    # Bob joins as the only established editor: he is the only chance to
    # persist the changes left behind (e.g. the previous editor crashed before
    # persisting), so he is assigned the persist right away.
    async with bob_editics.listen():
        rep = await bob_editics.send(_auth_event(mode="edit"))
        assert rep is None
        assert isinstance(await bob_editics.recv(), EditicsServerEventAuthChanges)
        assert isinstance(await bob_editics.recv(), EditicsServerEventAuth)

        assign = await bob_editics.recv()
        assert isinstance(assign, EditicsServerEventParsecAssignWorkspacePersist)
        assert assign.reason == "catchUp"
        assert assign.changesIndex == 1

        rep = await bob_editics.send(
            _workspace_persist_outcome_event(
                persist_time=assign.persistTime, outcome="success", covered_changes_index=1
            )
        )
        assert rep is None
        assert isinstance(await bob_editics.recv(), EditicsServerEventParsecWorkspacePersisted)


@patch_backend_config_for_editics()
async def test_workspace_persist_no_catch_up_when_clean(
    coolorg: CoolorgRpcClients,
    backend: Backend,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
) -> None:
    await wksp1_alice_gives_role(
        coolorg, backend, coolorg.bob.user_id, new_role=RealmRole.CONTRIBUTOR, wait_events=True
    )

    async with alice_editics.listen():
        await _auth_as_editor(alice_editics)
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change>")]))
        assert isinstance(rep, EditicsServerEventUnSaveLock)

        # Persist the change, leaving the session clean.
        rep = await alice_editics.send(EditicsClientEventParsecRequestWorkspacePersist())
        assert rep is None
        assign = await alice_editics.recv()
        assert isinstance(assign, EditicsServerEventParsecAssignWorkspacePersist)
        rep = await alice_editics.send(
            _workspace_persist_outcome_event(
                persist_time=assign.persistTime, outcome="success", covered_changes_index=1
            )
        )
        assert rep is None
        assert isinstance(await alice_editics.recv(), EditicsServerEventParsecWorkspacePersisted)

    # Alice's connection drops, but the session is clean this time: nothing to
    # catch up when Bob joins.
    async with bob_editics.listen():
        rep = await bob_editics.send(_auth_event(mode="edit"))
        assert rep is None
        assert isinstance(await bob_editics.recv(), EditicsServerEventAuthChanges)
        assert isinstance(await bob_editics.recv(), EditicsServerEventAuth)

        await _assert_no_more_events(bob_editics)


@patch_backend_config_for_editics()
async def test_workspace_persist_undo_truncation_requires_new_persist(
    coolorg: CoolorgRpcClients,
    backend: Backend,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
) -> None:
    await wksp1_alice_gives_role(
        coolorg, backend, coolorg.bob.user_id, new_role=RealmRole.CONTRIBUTOR, wait_events=True
    )

    async with alice_editics.listen():
        await _auth_as_editor(alice_editics)
        for change in (b"<change 1>", b"<change 2>"):
            rep = await alice_editics.send(_save_changes_event(changes=[(1, change)]))
            assert isinstance(rep, EditicsServerEventUnSaveLock)

        # Persist both changes...
        rep = await alice_editics.send(EditicsClientEventParsecRequestWorkspacePersist())
        assert rep is None
        assign = await alice_editics.recv()
        assert isinstance(assign, EditicsServerEventParsecAssignWorkspacePersist)
        rep = await alice_editics.send(
            _workspace_persist_outcome_event(
                persist_time=assign.persistTime, outcome="success", covered_changes_index=2
            )
        )
        assert rep is None
        assert isinstance(await alice_editics.recv(), EditicsServerEventParsecWorkspacePersisted)

        session = _get_document_session(backend, coolorg, alice_editics.document_id)
        assert session.persisted_changes_index == 2
        assert session.history_truncated_since_persist is False

        # ...then undo one of them: the history is truncated from the persisted
        # baseline, so the session must be persisted again no matter the change
        # counts (which went backward with the truncation).
        rep = await alice_editics.send(_save_changes_event(delete_index=1))
        assert isinstance(rep, EditicsServerEventUnSaveLock)
        assert len(session.changes) == 1
        assert session.history_truncated_since_persist is True

    # Alice's connection drops, Bob joins as the only established editor: the
    # session needs a persist (the truncation flag), so Bob is assigned one.
    async with bob_editics.listen():
        rep = await bob_editics.send(_auth_event(mode="edit"))
        assert rep is None
        assert isinstance(await bob_editics.recv(), EditicsServerEventAuthChanges)
        assert isinstance(await bob_editics.recv(), EditicsServerEventAuth)

        assign = await bob_editics.recv()
        assert isinstance(assign, EditicsServerEventParsecAssignWorkspacePersist)
        assert assign.reason == "catchUp"
        assert assign.changesIndex == 1

        rep = await bob_editics.send(
            _workspace_persist_outcome_event(
                persist_time=assign.persistTime, outcome="success", covered_changes_index=1
            )
        )
        assert rep is None
        assert isinstance(await bob_editics.recv(), EditicsServerEventParsecWorkspacePersisted)


@patch_backend_config_for_editics()
async def test_workspace_persist_sync_failure_does_not_reelect(
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
) -> None:
    # A failure expected to be reproduced by any other editor (the entry is
    # confined, the sync failed...) doesn't re-elect: retrying right away would
    # just hot-loop through the editors, the next trigger restarts a round.
    async with alice_editics.listen():
        await _auth_as_editor(alice_editics)
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change>")]))
        assert isinstance(rep, EditicsServerEventUnSaveLock)

        rep = await alice_editics.send(EditicsClientEventParsecRequestWorkspacePersist())
        assert rep is None
        assign = await alice_editics.recv()
        assert isinstance(assign, EditicsServerEventParsecAssignWorkspacePersist)

        rep = await alice_editics.send(
            _workspace_persist_outcome_event(persist_time=assign.persistTime, outcome="syncFailed")
        )
        assert rep is None

        # The round is over (no assignment in flight), the session stays marked
        # as needing a persist.
        session = _get_document_session(backend, coolorg, alice_editics.document_id)
        assert session.pending_workspace_persist is None
        assert session.persisted_changes_index == 0

        # A new user request restarts a round.
        rep = await alice_editics.send(EditicsClientEventParsecRequestWorkspacePersist())
        assert rep is None
        assign_2 = await alice_editics.recv()
        assert isinstance(assign_2, EditicsServerEventParsecAssignWorkspacePersist)
        assert assign_2.persistTime > assign.persistTime
