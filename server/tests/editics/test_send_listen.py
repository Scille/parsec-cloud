# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, AsyncExitStack
from typing import Any, Literal
from uuid import uuid4

import httpx_sse
import pytest

from parsec._parsec import OrganizationID, RealmRole, VlobID
from parsec.asgi.editics import EditicsHttpStatus
from parsec.components.editics import (
    EditicsDocumentSession,
    ParticipantSession,
    ParticipantSessionAuthed,
    _participant_entries,
)
from parsec.editics_protocol import (
    EditicsClientEventAuth,
    EditicsClientEventAuthReconnect,
    EditicsClientEventClose,
    EditicsClientEventGetLock,
    EditicsClientEventIsSaveLock,
    EditicsClientEventParsecRequestWorkspacePersist,
    EditicsClientEventParsecWorkspacePersistOutcome,
    EditicsClientEventSaveChanges,
    EditicsClientEventUnLockDocument,
    EditicsClientEventUnSaveLock,
    EditicsParticipantSessionID,
    EditicsServerEvent,
    EditicsServerEventAdapter,
    EditicsServerEventAuth,
    EditicsServerEventAuthChanges,
    EditicsServerEventConnectState,
    EditicsServerEventDisconnectReason,
    EditicsServerEventError,
    EditicsServerEventGetLock,
    EditicsServerEventSaveChanges,
    EditicsServerEventSaveLock,
    EditicsServerEventSavePartChanges,
    EditicsServerEventUnSaveLock,
    EditicsServerEventWaitAuth,
    EditicsServerEventWarning,
    EditicsTimestampMs,
)
from parsec.events import (
    EventOrganizationExpired,
    EventRealmCertificate,
    EventUserRevokedOrFrozen,
)
from tests.common import (
    AuthenticatedRpcClient,
    Backend,
    CoolorgRpcClients,
    EditicsSessionClient,
    RpcTransportError,
    patch_backend_config_for_editics,
    wksp1_alice_gives_role,
)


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
    start_save_changes: bool = True,
    end_save_changes: bool = True,
) -> EditicsClientEventSaveChanges:
    return EditicsClientEventSaveChanges(
        encryptedChanges=[] if changes is None else changes,
        deleteIndex=delete_index,
        startSaveChanges=start_save_changes,
        endSaveChanges=end_save_changes,
        excelAdditionalInfoIndexCols=None,
        excelAdditionalInfoIndexRows=None,
        encryptedCursorAdditionalInfo=None,
        releaseLocks=False,
    )


@pytest.mark.parametrize(
    "raw_event",
    (
        b'{"type":"auth","reconnect":null,"mode":"edit","unexpected":true}',
        (
            b'{"type":"getLock","block":[{"guid":"lock","sheetId":"sheet",'
            b'"type":1,"subType":null,"rangeOrObjectId":{"c1":0,"r1":0,'
            b'"c2":0,"r2":0,"unexpected":true}}]}'
        ),
    ),
)
@patch_backend_config_for_editics()
async def test_unknown_event_fields_are_rejected(
    alice_editics: EditicsSessionClient, raw_event: bytes
) -> None:
    rep = await alice_editics.raw_client.post(
        f"{alice_editics.base_url}/send",
        params=alice_editics.base_params,
        headers={**alice_editics.base_headers, "Content-Type": "application/json"},
        content=raw_event,
    )

    assert rep.status_code == EditicsHttpStatus.BadContentTypeOrInvalidBody.value
    assert rep.json()["detail"] == {"detail": "Bad content type or invalid body"}


@patch_backend_config_for_editics()
async def test_deco_reco(alice_editics: EditicsSessionClient) -> None:
    participant_session_id_1 = "e562e5fd21794d2b8e485d527d28b900"
    participant_session_id_2 = "b146ee2c144c485e924f6082c4ee66bf"

    alice_editics.base_params["psid"] = participant_session_id_1

    # Good initial auth

    async with alice_editics.listen():
        # The send route still authenticates through the `Authorization` header
        rep = await alice_editics.send(_auth_event(mode="edit"))
        assert rep is None
        rep = await alice_editics.recv()
        assert isinstance(rep, EditicsServerEventAuth)
        assert rep.participantIndexUser == 1

    # Connection is lost...

    # ...reconnect with the same participant ID (so server should return the same `indexUser`)
    async with alice_editics.listen():
        rep = await alice_editics.send(
            _auth_event(mode="edit", reconnect=(participant_session_id_1, None))
        )
        assert rep is None
        # A restored non-viewer first gets the current lock table
        rep = await alice_editics.recv()
        assert isinstance(rep, EditicsServerEventGetLock)
        rep = await alice_editics.recv()
        assert isinstance(rep, EditicsServerEventAuth)
        assert rep.participantIndexUser == 1

    # Connection is lost again...

    # ...connect with a different participant ID (i.e. not a reconnection)

    alice_editics.base_params["psid"] = participant_session_id_2

    async with alice_editics.listen():
        rep = await alice_editics.send(_auth_event(mode="edit"))
        assert rep is None
        rep = await alice_editics.recv()
        assert isinstance(rep, EditicsServerEventAuth)
        assert rep.participantIndexUser == 2

    # ...do a reconnection for an unknown participant ID

    alice_editics.base_params["psid"] = participant_session_id_2

    async with alice_editics.listen():
        rep = await alice_editics.send(_auth_event(mode="edit"))
        assert rep is None
        rep = await alice_editics.recv()
        assert isinstance(rep, EditicsServerEventAuth)
        assert rep.participantIndexUser == 2


@patch_backend_config_for_editics()
async def test_join_broadcasts_never_reach_unauthed_participants(
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
) -> None:
    await wksp1_alice_gives_role(coolorg, backend, coolorg.bob.user_id, RealmRole.CONTRIBUTOR)

    # Only `auth` event is allowed before initial content upload, but we also need
    # to send an `unLockDocument` to complete the second auth.
    await alice_editics.upload_initial_content(key_index=1, parts=[b"<Alice's initial content>"])

    # Simulate concurrent startup of editors:
    # 1. Alice do the `auth` first, Bob shouldn't receive a `connectState` event
    #    about that since he isn't authed yet.
    # 2. Bob do his `auth`, the first event he receive is hence a `waitAuth` (and
    #    no the `connectState` from step 1!)
    async with alice_editics.listen(), bob_editics.listen():
        # Alice auth
        rep = await alice_editics.send(_auth_event(mode="edit"))
        assert rep is None
        rep = await alice_editics.recv()
        assert isinstance(rep, EditicsServerEventAuth)
        assert rep.participantIndexUser == 1

        # Bob auth (park behind Alice's auth lock)
        rep = await bob_editics.send(_auth_event(mode="edit"))
        assert isinstance(rep, EditicsServerEventWaitAuth)
        rep = await alice_editics.send(
            EditicsClientEventUnLockDocument(
                isSave=False, unlock=True, deleteIndex=None, releaseLocks=False
            )
        )
        assert rep is None

        # Finally assert how each editor gets the final participant list
        rep = await bob_editics.recv()
        assert isinstance(rep, EditicsServerEventAuth)
        assert [entry.indexUser for entry in rep.participants] == [1, 2]
        rep = await alice_editics.recv()
        assert isinstance(rep, EditicsServerEventConnectState)
        assert [entry.indexUser for entry in rep.participants] == [1, 2]


@patch_backend_config_for_editics()
async def test_reconnection_before_auth(alice_editics: EditicsSessionClient) -> None:
    # Reconnection is meaningless if the participant hasn't done a `auth` before,
    # so it is just ignored...

    participant_session_id_1 = "e562e5fd21794d2b8e485d527d28b900"
    participant_session_id_2 = "b146ee2c144c485e924f6082c4ee66bf"

    # Case 1: the server doesn't know at all this participant ID

    alice_editics.base_params["psid"] = participant_session_id_1

    async with alice_editics.listen():
        rep = await alice_editics.send(
            _auth_event(mode="view", reconnect=(participant_session_id_1, None))
        )
        assert rep is None
        rep = await alice_editics.recv()
        assert isinstance(rep, EditicsServerEventAuth)
        assert rep.participantIndexUser == 1

    # Case 2: the participant ID exists on the server, but isn't authenticated yet

    alice_editics.base_params["psid"] = participant_session_id_2

    async with alice_editics.listen():
        rep = await alice_editics.send(
            _auth_event(mode="edit", reconnect=(participant_session_id_1, None))
        )
        assert rep is None
        rep = await alice_editics.recv()
        assert isinstance(rep, EditicsServerEventAuth)
        assert rep.participantIndexUser == 2


@patch_backend_config_for_editics()
async def test_reconnection_participant_session_id_mismatch(
    alice_editics: EditicsSessionClient,
) -> None:
    dummy_participant_session_id = "b146ee2c144c485e924f6082c4ee66bf"

    async with alice_editics.listen():
        rep = await alice_editics.send(
            _auth_event(mode="view", reconnect=(dummy_participant_session_id, None))
        )
        assert rep is None
        rep = await alice_editics.recv()
        assert isinstance(rep, EditicsServerEventAuth)
        assert rep.participantIndexUser == 1


@pytest.mark.parametrize(
    "kind", ("view", "edit_last_change_from_self", "edit_last_change_from_others")
)
@patch_backend_config_for_editics()
async def test_reconnection_with_changes(
    backend: Backend,
    coolorg: CoolorgRpcClients,
    bob_editics: EditicsSessionClient,
    alice_editics: EditicsSessionClient,
    kind: str,
) -> None:
    # 1) Alice connects and add some changes

    async with alice_editics.listen():
        rep = await alice_editics.send(_auth_event(mode="edit"))
        assert rep is None
        rep = await alice_editics.recv()
        assert isinstance(rep, EditicsServerEventAuth)

        await alice_editics.upload_initial_content(
            key_index=1, parts=[b"<Alice's initial content>"]
        )
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<Change 1 from Alice>")]))
        assert isinstance(rep, EditicsServerEventUnSaveLock)
        assert rep.time is not None
        change_1_from_alice_timestamp = rep.time
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<Change 2 from Alice>")]))
        assert isinstance(rep, EditicsServerEventUnSaveLock)
        assert rep.time is not None
        change_2_from_alice_timestamp = rep.time

    # 2) Now Bob connect, and will try to reconnect

    await wksp1_alice_gives_role(
        coolorg,
        backend,
        coolorg.bob.user_id,
        new_role=RealmRole.CONTRIBUTOR,
        wait_events=True,
    )
    match kind:
        case "view":
            bob_mode = "view"
            bob_do_change = False
        case "edit_last_change_from_self":
            bob_mode = "edit"
            bob_do_change = True
        case "edit_last_change_from_others":
            bob_mode = "edit"
            bob_do_change = False
        case unknown:
            assert False, unknown

    # Connect...
    async with bob_editics.listen():
        rep = await bob_editics.send(_auth_event(mode=bob_mode))
        # Bob must wait for lock if he connects in `edit` mode (and disconnecting
        # Alice releases the lock)
        if isinstance(rep, EditicsServerEventWaitAuth):
            rep = await alice_editics.send(EditicsClientEventClose())
            assert rep is None
        # The changes backlog is pushed on the SSE connection before the `auth`
        # reply completing the handshake
        rep = await bob_editics.recv()
        assert isinstance(rep, EditicsServerEventAuthChanges)
        rep = await bob_editics.recv()
        assert isinstance(rep, EditicsServerEventAuth)

        # The server consider the client is always aware of its own changes, hence
        # it just skip the check if the last change is its own
        if bob_do_change:
            rep = await bob_editics.send(_save_changes_event(changes=[(1, b"<Change 2 from Bob>")]))
            assert isinstance(rep, EditicsServerEventUnSaveLock)
            assert rep.time is not None

    # ...disconnection...

    # ...and reconnection (with wrong changes info)...

    async def reconnect(lastOtherSaveTime: EditicsTimestampMs | None) -> EditicsServerEvent:
        async with bob_editics.listen():
            rep = await bob_editics.send(
                _auth_event(
                    mode=bob_mode,
                    reconnect=(bob_editics.participant_session_id, lastOtherSaveTime),
                )
            )
            if rep is not None:
                return rep
            rep = await bob_editics.recv()
            # A restored non-viewer first gets the current lock table, just ignore it
            if isinstance(rep, EditicsServerEventGetLock):
                rep = await bob_editics.recv()
            return rep

    rep = await reconnect(None)
    if bob_mode == "view" or bob_do_change:
        assert isinstance(rep, EditicsServerEventAuth)
    else:
        assert rep == EditicsServerEventError(
            code=4010, description="Restore error. Document modified."
        )
    rep = await reconnect(change_1_from_alice_timestamp)
    if bob_mode == "view" or bob_do_change:
        assert isinstance(rep, EditicsServerEventAuth)
    else:
        assert rep == EditicsServerEventError(
            code=4010, description="Restore error. Document modified."
        )

    # ...finally reconnection with up-to-date changes info

    rep = await reconnect(change_2_from_alice_timestamp)
    assert isinstance(rep, EditicsServerEventAuth)


@patch_backend_config_for_editics()
async def test_reconnection_cannot_change_participant_mode(
    alice_editics: EditicsSessionClient,
) -> None:
    # An `auth` client event without `reconnect` param sets the participant mode,
    # a subsequent one with a `reconnect` param is not allowed to change it.

    for start_in_view_mode in (True, False):
        initial_mode, reconnect_mode = ("view", "edit") if start_in_view_mode else ("edit", "view")
        async with alice_editics.listen():
            # Note for the 2nd loop step we change the mode while keeping the same
            # participant ID, which is allowed since this `auth` event has no
            # `reconnect` param (i.e. server fully overwrites the previous participant
            # auth info, including the participant mode).
            rep = await alice_editics.send(_auth_event(mode=initial_mode))
            assert rep is None
            rep = await alice_editics.recv()
            assert isinstance(rep, EditicsServerEventAuth)
            assert rep.participantIndexUser == 1

        # Connection is lost...

        # ...reconnecting while asking to switch to another mode is refused
        async with alice_editics.listen():
            with pytest.raises(RpcTransportError) as exc:
                await alice_editics.send(
                    _auth_event(
                        mode=reconnect_mode, reconnect=(alice_editics.participant_session_id, None)
                    )
                )
            assert exc.value.rep.status_code == EditicsHttpStatus.ParticipantModeMismatch.value

            # The refused reconnection had no effect: Alice can reconnect, provided
            # she asks for her original mode
            rep = await alice_editics.send(
                _auth_event(
                    mode=initial_mode, reconnect=(alice_editics.participant_session_id, None)
                )
            )
            assert rep is None
            if initial_mode == "edit":
                # A restored non-viewer first gets the current lock table
                rep = await alice_editics.recv()
                assert isinstance(rep, EditicsServerEventGetLock)
            rep = await alice_editics.recv()
            assert isinstance(rep, EditicsServerEventAuth)
            assert rep.participantIndexUser == 1


@patch_backend_config_for_editics()
async def test_participant_session_id_of_another_device_is_refused(
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
) -> None:
    bob_editics.base_params["psid"] = alice_editics.participant_session_id

    auth_event = _auth_event(mode="view")

    # Bob's client, trying to use Alice's participant ID

    async def assert_bob_refused():
        # Send

        rep = await bob_editics.raw_client.post(
            f"{bob_editics.base_url}/send",
            params=bob_editics.base_params,
            headers={**bob_editics.base_headers, "Content-Type": "application/json"},
            content=auth_event.model_dump_json(),
        )
        assert rep.status_code == EditicsHttpStatus.ParticipantDeviceMismatch.value

        # Listen

        rep = await bob_editics.raw_client.get(
            f"{bob_editics.base_url}/listen",
            params=bob_editics.base_params,
            headers={**bob_editics.base_headers, "Accept": "text/event-stream"},
        )
        assert rep.status_code == EditicsHttpStatus.ParticipantDeviceMismatch.value

    async with alice_editics.listen():
        # ParticipantSession created on the server but not `auth` yet

        await assert_bob_refused()

        rep = await alice_editics.send(auth_event)
        assert rep is None
        rep = await alice_editics.recv()
        assert isinstance(rep, EditicsServerEventAuth)

        # `auth` done

        await assert_bob_refused()

    # SSE connection is down

    await assert_bob_refused()

    # Alice's session is left unaffected by Bob's attempt
    rep = await alice_editics.send(EditicsClientEventClose())
    assert rep is None

    # Note that after this `close` event, the server has forgotten the participant ID
    # and hence Bob could re-use it (since it is no longer linked to Alice in any way).


@patch_backend_config_for_editics()
async def test_read_only_realm_role_must_join_in_view_mode(
    bob_editics: EditicsSessionClient,
) -> None:
    async with bob_editics.listen():
        rep = await bob_editics.send(_auth_event(mode="view"))
        assert rep is None
        rep = await bob_editics.recv()
        assert isinstance(rep, EditicsServerEventAuth)
        assert rep.participantIndexUser == 1
        assert [p.view for p in rep.participants] == [True]

        with pytest.raises(RpcTransportError) as exc:
            await bob_editics.send(_auth_event(mode="edit"))
        assert exc.value.rep.status_code == EditicsHttpStatus.ReaderMustBeViewer.value


@patch_backend_config_for_editics()
async def test_write_realm_role_can_join_in_view_mode(
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
) -> None:
    async with alice_editics.listen():
        rep = await alice_editics.send(_auth_event(mode="view"))
        assert rep is None
        rep = await alice_editics.recv()
        assert isinstance(rep, EditicsServerEventAuth)
        assert [p.view for p in rep.participants] == [True]

        # Bob joins as a write-capable editor
        await wksp1_alice_gives_role(
            coolorg, backend, coolorg.bob.user_id, RealmRole.CONTRIBUTOR, wait_events=True
        )
        async with bob_editics.listen():
            # Alice the viewer holds no auth lock: Bob joins without waiting
            rep = await bob_editics.send(_auth_event(mode="edit"))
            assert rep is None
            rep = await bob_editics.recv()
            assert isinstance(rep, EditicsServerEventAuth)
            assert [p.view for p in rep.participants] == [True, False]


@patch_backend_config_for_editics()
async def test_viewer_cannot_send_editor_only_events(
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
) -> None:
    async with alice_editics.listen():
        rep = await alice_editics.send(_auth_event(mode="edit"))
        assert rep is None
        assert isinstance(await alice_editics.recv(), EditicsServerEventAuth)
        await alice_editics.upload_initial_content(key_index=1, parts=[b"<bin>"])

    for event in (
        EditicsClientEventGetLock(block=["blockA"]),
        EditicsClientEventIsSaveLock(syncChangesIndex=0),
        EditicsClientEventUnSaveLock(),
        _save_changes_event(changes=[(1, b"<viewer change>")]),
        EditicsClientEventUnLockDocument(
            isSave=False, unlock=False, deleteIndex=None, releaseLocks=False
        ),
        EditicsClientEventParsecRequestWorkspacePersist(),
        EditicsClientEventParsecWorkspacePersistOutcome(
            persistTime=0,
            outcome="notReady",
            details=None,
        ),
    ):
        async with bob_editics.listen():
            rep = await bob_editics.send(_auth_event(mode="view"))
            assert rep is None
            assert isinstance(await bob_editics.recv(), EditicsServerEventAuth)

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
async def test_full_event_channel_closes_the_sse_connection(
    coolorg: CoolorgRpcClients,
    backend: Backend,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("parsec.components.editics.PER_PARTICIPANT_MAX_BUFFER_EVENTS", 0)

    await wksp1_alice_gives_role(coolorg, backend, coolorg.bob.user_id, RealmRole.CONTRIBUTOR)

    # Alice joins first, and hence becomes the single editor holding the auth lock
    async with alice_editics.listen():
        rep = await alice_editics.send(_auth_event(mode="edit"))
        assert rep is None
        assert isinstance(await alice_editics.recv(), EditicsServerEventAuth)

        async with bob_editics.listen():
            # Bob joins while the auth lock is held: he is parked, i.e. his
            # handshake will complete when the lock will be released
            rep = await bob_editics.send(_auth_event(mode="edit"))
            assert isinstance(rep, EditicsServerEventWaitAuth)

            # Alice's leave releases the auth lock, completing Bob's handshake:
            # his `auth` reply is pushed on his SSE channel, then the new
            # participants list is broadcasted (`connectState`). Those two
            # events are pushed while handling Alice's request, without any
            # suspension point in between for Bob's SSE connection to consume
            # the first one, so the second push overflows the channel: the SSE
            # connection is then closed.
            rep = await alice_editics.send(EditicsClientEventClose())
            assert rep is None

            # Bob first receives the events already delivered to his channel
            # (only his `auth` reply: the `connectState` broadcast is the event
            # that overflowed the channel), then the SSE connection is closed.
            rep = await bob_editics.recv()
            assert isinstance(rep, EditicsServerEventAuth)
            with pytest.raises(StopAsyncIteration):
                await bob_editics.recv_raw()

    # The SSE connection teardown handled Bob as disconnected: he stays in the
    # session (hidden from the participants lists) so he can restore it
    (session,) = backend.editics._document_sessions.values()
    bob_participant = session.participants[bob_editics.participant_session_id]
    assert not bob_participant.connected


@patch_backend_config_for_editics()
async def test_close_by_last_participant_destroys_session(
    alice_editics: EditicsSessionClient,
    backend: Backend,
) -> None:
    assert backend.editics._document_sessions == {}
    async with alice_editics.listen():
        rep = await alice_editics.send(_auth_event(mode="edit"))
        assert rep is None
        assert isinstance(await alice_editics.recv(), EditicsServerEventAuth)
        assert len(backend.editics._document_sessions) == 1

        # `close` is a voluntary leave: nothing is expected in reply
        rep = await alice_editics.send(EditicsClientEventClose())
        assert rep is None

        # The session only lives through its participants
        assert backend.editics._document_sessions == {}


@patch_backend_config_for_editics()
async def test_sse_deco_on_role_change(
    backend: Backend,
    coolorg: CoolorgRpcClients,
    bob_editics: EditicsSessionClient,
) -> None:

    def send_event_warning(participant_session_id: str, message: str) -> EditicsServerEventWarning:
        assert len(backend.editics._document_sessions) == 1
        participant = next(iter(backend.editics._document_sessions.values())).participants[
            participant_session_id
        ]
        assert participant.sse_channel_sender is not None
        event = EditicsServerEventWarning(code=0, message=message)
        participant.sse_channel_sender.send_nowait(event)
        return event

    async def assert_deco_on_role_change(
        who: AuthenticatedRpcClient,
        new_role: RealmRole | None,
        auth: Literal["view", "edit"] | None = None,
        expected: Literal["deco", "no_deco"] = "deco",
    ):
        participant_session_id = uuid4().hex
        bob_editics.base_params["psid"] = participant_session_id
        async with bob_editics.listen():
            if auth:
                rep = await bob_editics.send(EditicsClientEventAuth(reconnect=None, mode=auth))
                assert rep is None
                assert isinstance(await bob_editics.recv(), EditicsServerEventAuth)

            expected_before_event = send_event_warning(participant_session_id, "before")
            with backend.event_bus.spy() as spy:
                await wksp1_alice_gives_role(coolorg, backend, who.user_id, new_role)
                # Wait for the event that told the editics system about the revocation
                await spy.wait(EventRealmCertificate)

            # Bob still receive the events sent before the revocation...
            event = await bob_editics.recv()
            assert event == expected_before_event

            if expected == "deco":
                # ...then a notification that he was kicked out...
                if auth is not None:  # No even are sent by the server before client `auth`
                    event = await bob_editics.recv()
                    assert event == EditicsServerEventDisconnectReason(
                        code=4004, description="access deny"
                    )

                # ...and then the connection is closed
                with pytest.raises(StopAsyncIteration):
                    event = await bob_editics.recv()

                # Also cannot send request with this participant: the role change
                # either removed Bob's realm access outright (the request's
                # authentication is then refused) or kicked him out (which reset
                # his participant's authentication, so any event but `auth` is
                # refused)
                with pytest.raises(RpcTransportError) as exc:
                    await bob_editics.send(EditicsClientEventClose())
                expected_status = (
                    EditicsHttpStatus.UserNoRealmRole
                    if new_role is None
                    else EditicsHttpStatus.ParticipantNotAuth
                )
                assert exc.value.rep.status_code == expected_status.value

            else:
                # Bob is not kicked out: the connection stays functional
                expected_after_event = send_event_warning(participant_session_id, "after")
                event = await bob_editics.recv()
                assert event == expected_after_event

    async def give_role(new_role: RealmRole | None) -> None:
        # Wait for server events to settle:: the event bus dispatches asynchronously,
        # and a certificate landing while a participant has opened its SSE connection
        # but not yet sent its `auth` event kicks it.
        await wksp1_alice_gives_role(
            coolorg, backend, coolorg.bob.user_id, new_role, wait_events=True
        )

    # Any role change triggers the deco if the participant hasn't send the `auth`  event yet
    await assert_deco_on_role_change(coolorg.bob, new_role=None)
    await give_role(RealmRole.CONTRIBUTOR)
    await assert_deco_on_role_change(coolorg.bob, new_role=RealmRole.OWNER)

    # Deco viewer losing read access
    await assert_deco_on_role_change(coolorg.bob, new_role=None, auth="view")
    await give_role(RealmRole.CONTRIBUTOR)

    # Deco editor losing write access
    await assert_deco_on_role_change(coolorg.bob, new_role=RealmRole.READER, auth="edit")
    await give_role(RealmRole.OWNER)
    await assert_deco_on_role_change(coolorg.bob, new_role=None, auth="edit")

    # No deco for viewer losing write access
    await give_role(RealmRole.CONTRIBUTOR)
    await assert_deco_on_role_change(
        coolorg.bob, new_role=RealmRole.READER, auth="view", expected="no_deco"
    )

    # No deco for editor changing role but keeping write access
    await give_role(RealmRole.MANAGER)
    await assert_deco_on_role_change(
        coolorg.bob, new_role=RealmRole.CONTRIBUTOR, auth="edit", expected="no_deco"
    )


@patch_backend_config_for_editics()
async def test_delete_index_defensive_handling(
    coolorg: CoolorgRpcClients,
    backend: Backend,
    alice_editics: EditicsSessionClient,
) -> None:
    async with alice_editics.listen():
        session = backend.editics._document_sessions[
            (coolorg.alice.organization_id, coolorg.wksp1_id, alice_editics.document_id)
        ]

        rep = await alice_editics.send(_auth_event(mode="edit"))
        assert rep is None
        assert isinstance(await alice_editics.recv(), EditicsServerEventAuth)

        await alice_editics.upload_initial_content(
            key_index=1, parts=[b"<Alice's initial content>"]
        )
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change1>")]))
        assert rep == EditicsServerEventUnSaveLock(
            index=0, time=session.last_change_or_truncate_timestamp, syncChangesIndex=1
        )
        rep = await alice_editics.send(
            _save_changes_event(changes=[(1, b"<change2>"), (1, b"<change3>")])
        )
        assert rep == EditicsServerEventUnSaveLock(
            index=1, time=session.last_change_or_truncate_timestamp, syncChangesIndex=3
        )
        assert len(session.changes) == 3

        # `deleteIndex` can be passed either in `saveChanges` or `unLockDocument`,
        # we test both here

        # An out-of-range `deleteIndex` is accepted but is a noop

        rep = await alice_editics.send(_save_changes_event(delete_index=42))
        assert rep == EditicsServerEventUnSaveLock(
            index=None, time=session.last_change_or_truncate_timestamp, syncChangesIndex=3
        )
        assert len(session.changes) == 3

        rep = await alice_editics.send(
            EditicsClientEventUnLockDocument(
                isSave=False, unlock=True, deleteIndex=42, releaseLocks=False
            )
        )
        assert rep == EditicsServerEventUnSaveLock(
            index=None, time=session.last_change_or_truncate_timestamp, syncChangesIndex=3
        )
        assert len(session.changes) == 3

        # Negative value causes a validation error

        with pytest.raises(RpcTransportError) as exc:
            await alice_editics.send_event_raw(
                '{"type":"saveChanges",'
                '"encryptedChanges":[],'
                '"startSaveChanges":true,'
                '"endSaveChanges":true,'
                '"deleteIndex":-1,'  # Here!
                '"excelAdditionalInfoIndexCols":null,'
                '"excelAdditionalInfoIndexRows":null,'
                '"encryptedCursorAdditionalInfo":null,'
                '"releaseLocks":false}'
            )
        assert exc.value.rep.status_code == 415
        assert len(session.changes) == 3

        with pytest.raises(RpcTransportError) as exc:
            await alice_editics.send_event_raw(
                '{"type":"unLockDocument",'
                '"isSave":false,'
                '"unlock":true,'
                '"deleteIndex":-1,'  # Here!
                '"releaseLocks":false}'
            )
        assert exc.value.rep.status_code == 415
        assert len(session.changes) == 3


# The save events carry the session's last change-or-truncate timestamp (see the
# `time` fields of `EditicsServerEventUnSaveLock`/
# `EditicsServerEventSavePartChanges`/`EditicsServerEventSaveChanges`): this is
# how a client keeps tracking it, including for its *own* changes and undo
# (which the `saveChanges` broadcast never tells it about, hence the replies
# carrying it).
# The reply shapes must also match the OnlyOffice protocol's:
# - no save point established: `index` is `None`.
# - a canceled save: all the fields are `None`.
@pytest.mark.parametrize(
    "kind",
    (
        "success_with_only_add",
        "undo",
        "success_with_undo_and_add",
        "cancelled",
        "cancelled_with_undo",
        "noop_delete_index",
        "chunked_save",
        # The `saveChanges` broadcast's `time` is only observable by a second
        # participant: Bob joins as a viewer for those kinds (viewers never
        # take part in the save flows, so no auth lock dance is involved).
        "broadcast_time_on_save",
        "broadcast_time_on_truncation_without_fragments",
    ),
)
@patch_backend_config_for_editics()
async def test_save_time_bookkeeping(
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
    kind: str,
) -> None:
    async with alice_editics.listen():
        rep = await alice_editics.send(_auth_event(mode="edit"))
        assert rep is None
        assert isinstance(await alice_editics.recv(), EditicsServerEventAuth)
        await alice_editics.upload_initial_content(key_index=1, parts=[b"<bin>"])

        session = backend.editics._document_sessions[
            (coolorg.alice.organization_id, coolorg.wksp1_id, alice_editics.document_id)
        ]

        # Perform a single-chunk save and check the reply carries the
        # session's current `time`/`syncChangesIndex` (i.e. the tracking
        # invariant).
        async def _save_single_chunk(*, index: int | None, **kwargs: Any) -> EditicsTimestampMs:
            rep = await alice_editics.send(_save_changes_event(**kwargs))
            assert rep == EditicsServerEventUnSaveLock(
                index=index,
                time=session.last_change_or_truncate_timestamp,
                syncChangesIndex=len(session.changes),
            )
            assert isinstance(rep, EditicsServerEventUnSaveLock) and rep.time is not None
            return rep.time

        match kind:
            case "success_with_only_add":
                time_1 = await _save_single_chunk(index=0, changes=[(1, b"<change 1>")])
                time_2 = await _save_single_chunk(
                    index=1, changes=[(1, b"<change 2>"), (1, b"<change 3>")]
                )
                # The timestamps are strictly monotonic, and all the fragments
                # of a single save share the same one
                assert time_2 > time_1
                assert [c.timestamp for c in session.changes] == [time_1, time_2, time_2]

            case "undo":
                time_1 = await _save_single_chunk(
                    index=0, changes=[(1, b"<change 1>"), (1, b"<change 2>")]
                )
                # Undo the last change: the history truncation bumps the
                # timestamp even though no change is added, which is what lets
                # the client track its own undo.
                time_2 = await _save_single_chunk(index=None, delete_index=1)
                assert time_2 > time_1
                assert len(session.changes) == 1
                # The remaining stored change predates the truncation
                assert session.changes[0].timestamp == time_1

            case "success_with_undo_and_add":
                time_1 = await _save_single_chunk(index=0, changes=[(1, b"<change 1>")])
                # Undo everything then retype: no save point is established
                # when the save truncates the history, and the new fragments
                # carry the truncation's timestamp.
                time_2 = await _save_single_chunk(
                    index=None, delete_index=0, changes=[(1, b"<retype>")]
                )
                assert time_2 > time_1
                assert [c.timestamp for c in session.changes] == [time_2]

            case "cancelled":
                time_1 = await _save_single_chunk(index=0, changes=[(1, b"<change 1>")])
                # Canceling an in-progress save mutates nothing: the reply
                # carries the OnlyOffice cancellation shape (i.e. all the
                # fields `None`), be the cancel through the `unSaveLock`
                # client event...
                rep = await alice_editics.send(EditicsClientEventIsSaveLock(syncChangesIndex=1))
                assert rep == EditicsServerEventSaveLock(lockedBySomebodyElse=False)
                rep = await alice_editics.send(EditicsClientEventUnSaveLock())
                assert rep == EditicsServerEventUnSaveLock(
                    index=None, time=None, syncChangesIndex=None
                )
                assert session.last_change_or_truncate_timestamp == time_1
                assert session.save_lock_holder is None
                # ...or through `unLockDocument{isSave:true}`
                rep = await alice_editics.send(EditicsClientEventIsSaveLock(syncChangesIndex=1))
                assert rep == EditicsServerEventSaveLock(lockedBySomebodyElse=False)
                rep = await alice_editics.send(
                    EditicsClientEventUnLockDocument(
                        isSave=True, unlock=False, deleteIndex=None, releaseLocks=False
                    )
                )
                assert rep == EditicsServerEventUnSaveLock(
                    index=None, time=None, syncChangesIndex=None
                )
                assert session.last_change_or_truncate_timestamp == time_1
                assert session.save_lock_holder is None
                assert len(session.changes) == 1

            case "cancelled_with_undo":
                time_1 = await _save_single_chunk(
                    index=0, changes=[(1, b"<change 1>"), (1, b"<change 2>")]
                )
                rep = await alice_editics.send(EditicsClientEventIsSaveLock(syncChangesIndex=2))
                assert rep == EditicsServerEventSaveLock(lockedBySomebodyElse=False)
                # Canceling while truncating: the cancellation sentinels must
                # not shadow the truncation information (the client cannot
                # know where the session history stands by itself).
                rep = await alice_editics.send(
                    EditicsClientEventUnLockDocument(
                        isSave=True, unlock=False, deleteIndex=1, releaseLocks=False
                    )
                )
                assert rep == EditicsServerEventUnSaveLock(
                    index=None,
                    time=session.last_change_or_truncate_timestamp,
                    syncChangesIndex=1,
                )
                assert session.last_change_or_truncate_timestamp > time_1
                assert len(session.changes) == 1
                assert session.save_lock_holder is None

            case "noop_delete_index":
                time_1 = await _save_single_chunk(
                    index=0, changes=[(1, b"<change 1>"), (1, b"<change 2>")]
                )
                # A `deleteIndex` equal to the current change count is a no-op:
                # unlike an actual truncation, the timestamp is *not* bumped.
                time_2 = await _save_single_chunk(index=None, delete_index=2)
                assert time_2 == time_1
                assert len(session.changes) == 2

            case "chunked_save":
                # The intermediate chunks of a save are acknowledged with
                # `savePartChanges`, which carries the time so the saver stays
                # up to date even if the save ends up canceled (see below).
                rep = await alice_editics.send(
                    _save_changes_event(
                        changes=[(1, b"<chunk 1>")],
                        start_save_changes=True,
                        end_save_changes=False,
                    )
                )
                assert rep == EditicsServerEventSavePartChanges(
                    changesIndex=0,
                    syncChangesIndex=1,
                    time=session.last_change_or_truncate_timestamp,
                )
                assert isinstance(rep, EditicsServerEventSavePartChanges) and rep.time is not None
                time_1 = rep.time
                rep = await alice_editics.send(
                    _save_changes_event(
                        changes=[(1, b"<chunk 2>")],
                        start_save_changes=False,
                        end_save_changes=True,
                    )
                )
                # Only the first chunk of a save establishes a save point
                assert rep == EditicsServerEventUnSaveLock(
                    index=None,
                    time=session.last_change_or_truncate_timestamp,
                    syncChangesIndex=2,
                )
                assert isinstance(rep, EditicsServerEventUnSaveLock) and rep.time is not None
                assert rep.time > time_1
                # A canceled multi-chunk save leaves the already-stored chunks
                # in place: their time was already echoed, so the all-`None`
                # cancellation reply doesn't leave the saver's tracking
                # behind.
                rep = await alice_editics.send(
                    _save_changes_event(
                        changes=[(1, b"<chunk 3>")],
                        start_save_changes=True,
                        end_save_changes=False,
                    )
                )
                assert rep == EditicsServerEventSavePartChanges(
                    changesIndex=2,
                    syncChangesIndex=3,
                    time=session.last_change_or_truncate_timestamp,
                )
                assert isinstance(rep, EditicsServerEventSavePartChanges) and rep.time is not None
                time_3 = rep.time
                rep = await alice_editics.send(EditicsClientEventUnSaveLock())
                assert rep == EditicsServerEventUnSaveLock(
                    index=None, time=None, syncChangesIndex=None
                )
                assert len(session.changes) == 3
                assert session.last_change_or_truncate_timestamp == time_3

            case "broadcast_time_on_save":
                async with bob_editics.listen():
                    rep = await bob_editics.send(_auth_event(mode="view"))
                    assert rep is None
                    assert isinstance(await bob_editics.recv(), EditicsServerEventAuth)

                    time_1 = await _save_single_chunk(index=0, changes=[(1, b"<change 1>")])
                    broadcast = await bob_editics.recv()
                    assert isinstance(broadcast, EditicsServerEventSaveChanges)
                    # The broadcast carries the session's last
                    # change-or-truncate timestamp, both top-level and per
                    # change fragment (which all share it).
                    assert broadcast.time == time_1 == session.last_change_or_truncate_timestamp
                    assert [c.time for c in broadcast.changes] == [time_1]
                    assert broadcast.changesIndex == broadcast.syncChangesIndex == 1

            case "broadcast_time_on_truncation_without_fragments":
                async with bob_editics.listen():
                    rep = await bob_editics.send(_auth_event(mode="view"))
                    assert rep is None
                    assert isinstance(await bob_editics.recv(), EditicsServerEventAuth)

                    # First a save so the truncation below has something to
                    # destroy (Bob drains the matching broadcast).
                    await _save_single_chunk(index=0, changes=[(1, b"<change 1>")])
                    assert isinstance(await bob_editics.recv(), EditicsServerEventSaveChanges)
                    # A truncating save with no new fragment bumps the
                    # session's last change-or-truncate timestamp while the
                    # broadcast carries no per-change time: the top-level
                    # `time` is then the only way Bob learns of it.
                    truncation_time = await _save_single_chunk(index=None, delete_index=0)
                    broadcast = await bob_editics.recv()
                    assert isinstance(broadcast, EditicsServerEventSaveChanges)
                    assert broadcast.changes == []
                    assert (
                        broadcast.time
                        == truncation_time
                        == session.last_change_or_truncate_timestamp
                    )
                    assert broadcast.changesIndex == broadcast.syncChangesIndex == 0

            case unknown:
                assert False, unknown


@patch_backend_config_for_editics()
async def test_send_too_large(
    backend: Backend,
    alice_editics: EditicsSessionClient,
) -> None:

    async with alice_editics.listen():
        rep = await alice_editics.send(_auth_event(mode="edit"))
        assert rep is None
        assert isinstance(await alice_editics.recv(), EditicsServerEventAuth)

        event = (
            '{"type":"saveChanges",'
            '"encryptedChanges":[[1,"abcdef=="]],'
            '"startSaveChanges":true,'
            '"endSaveChanges":true,'
            '"deleteIndex":null,'
            '"excelAdditionalInfoIndexCols":null,'
            '"excelAdditionalInfoIndexRows":null,'
            '"encryptedCursorAdditionalInfo":null,'
            '"releaseLocks":false}'
        )
        backend.config.editics_max_part_size = len(event) - 1

        # Regular request with `Content-Length` header
        with pytest.raises(RpcTransportError) as exc:
            await alice_editics.send_event_raw(event)
        assert exc.value.rep.status_code == 413

        # Request without `Content-Length` header
        async def async_iterator():
            yield event[:50].encode()
            yield event[50:].encode()

        with pytest.raises(RpcTransportError) as exc:
            await alice_editics.send_event_raw(async_iterator())
        assert exc.value.rep.status_code == 413


@patch_backend_config_for_editics()
async def test_zombie_sse_teardown_does_not_evict_the_participant(
    coolorg: CoolorgRpcClients,
    backend: Backend,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
) -> None:
    # A participant can only have a single SSE connection: a new `listen` request
    # replaces the previous one, which becomes a zombie. Tearing the zombie down
    # must not run the departure handling: the participant is still connected
    # through the newer channel, so it must stay listed (Bob must still see it),
    # authenticated, and keep its locks.

    def _raw_sse(
        client: EditicsSessionClient,
    ) -> AbstractAsyncContextManager[httpx_sse.EventSource]:
        return httpx_sse.aconnect_sse(
            client.raw_client,
            "GET",
            f"{client.base_url}/listen",
            params=client.base_params,
            headers={**client.base_headers, "Accept": "text/event-stream"},
        )

    async def _recv_raw_sse(
        sse_events: AsyncIterator[httpx_sse.ServerSentEvent],
    ) -> EditicsServerEvent:
        # Receive the next server event from a raw SSE connection (skipping
        # the keepalives), as `EditicsSessionClient.recv` does for its own
        # connection. The connection's event iterator is single-use, hence it
        # is created once per connection and passed along.
        async for sse in sse_events:
            if sse.event == "keepalive" or not sse.data:
                continue
            return EditicsServerEventAdapter.validate_json(sse.data)
        raise AssertionError("The SSE connection was closed before the expected event")

    await wksp1_alice_gives_role(
        coolorg, backend, coolorg.bob.user_id, RealmRole.CONTRIBUTOR, wait_events=True
    )
    session_key = (coolorg.organization_id, coolorg.wksp1_id, alice_editics.document_id)

    async with bob_editics.listen():
        # The live connection is opened inside its own stack so that it outlives the
        # zombie's teardown (nested context managers would unwind in the wrong order).
        async with AsyncExitStack() as live_stack:
            async with AsyncExitStack() as zombie_stack:
                alice_zombie_sse = await zombie_stack.enter_async_context(_raw_sse(alice_editics))
                alice_zombie_sse_events = alice_zombie_sse.aiter_sse()

                rep = await alice_editics.send(_auth_event(mode="edit"))
                assert rep is None
                # The `auth` reply travels on the SSE connection (here: the zombie)
                assert isinstance(
                    await _recv_raw_sse(alice_zombie_sse_events), EditicsServerEventAuth
                )
                session = backend.editics._document_sessions[session_key]
                # Alice is the first editor: she takes the auth lock (single-editor mode)
                assert session.auth_lock_holder == alice_editics.participant_session_id
                await alice_editics.upload_initial_content(key_index=1, parts=[b"<bin>"])

                # Release the auth lock so Bob can join right away
                rep = await alice_editics.send(
                    EditicsClientEventUnLockDocument(
                        isSave=False, unlock=True, deleteIndex=None, releaseLocks=False
                    )
                )
                assert rep is None
                rep = await bob_editics.send(_auth_event(mode="edit"))
                assert rep is None
                assert isinstance(await bob_editics.recv(), EditicsServerEventAuth)
                assert sorted(entry.indexUser for entry in _participant_entries(session)) == [1, 2]

                # Alice holds a region lock
                rep = await alice_editics.send(EditicsClientEventGetLock(block=["blockA"]))
                assert isinstance(rep, EditicsServerEventGetLock)
                assert set(session.region_locks) == {"blockA"}

                # A second SSE connection replaces the first one (the zombie)
                alice_live_sse = await live_stack.enter_async_context(_raw_sse(alice_editics))
                alice_live_sse_events = alice_live_sse.aiter_sse()

                # Restore the very same participant session (a fresh `auth` would be
                # parked behind the auth lock Alice herself holds, since the zombie
                # replacement kept it)
                rep = await alice_editics.send(
                    _auth_event(
                        mode="edit",
                        reconnect=(alice_editics.participant_session_id, None),
                    )
                )
                assert rep is None
                # A restored non-viewer first gets the current lock table, then the
                # `auth` reply completing its handshake (both on the live SSE connection)
                assert isinstance(
                    await _recv_raw_sse(alice_live_sse_events), EditicsServerEventGetLock
                )
                assert isinstance(
                    await _recv_raw_sse(alice_live_sse_events), EditicsServerEventAuth
                )

            # The zombie connection is torn down here, while the live one is open:
            # nothing must have been released.
            participant = session.participants[alice_editics.participant_session_id]
            assert participant.connected
            assert participant.authed is not None
            assert set(session.region_locks) == {"blockA"}
            assert sorted(entry.indexUser for entry in _participant_entries(session)) == [1, 2]

        # Closing Alice's last connection is a real disconnection: everything is released
        assert not participant.connected
        assert session.region_locks == {}


@pytest.mark.parametrize(
    "kind", ("organization_expired", "user_revoked_or_frozen", "realm_unshared", "realm_archived")
)
@patch_backend_config_for_editics()
async def test_kicks_participant_out(
    backend: Backend,
    coolorg: CoolorgRpcClients,
    kind: str,
) -> None:

    def _add_fake_session(
        backend: Backend,
        *,
        organization_id: OrganizationID,
        realm_id: VlobID,
        participants: list[tuple[AuthenticatedRpcClient, Literal["view", "edit"]]],
        document_id: VlobID | None = None,
    ) -> tuple[OrganizationID, VlobID, VlobID]:
        session = EditicsDocumentSession()
        for who, mode in participants:
            participant = ParticipantSession(
                participant_session_id="psid-" + who.device_id.hex,
                index=1,
                user_id=who.user_id,
                device_id=who.device_id,
                created_at=0,
                authed=ParticipantSessionAuthed(view=(mode == "view")),
            )
            session.participants[participant.participant_session_id] = participant
        document_id = document_id or VlobID.new()
        session_id = (organization_id, realm_id, document_id)
        backend.editics._document_sessions[session_id] = session
        return session_id

    s1_id = _add_fake_session(
        backend,
        organization_id=coolorg.organization_id,
        realm_id=coolorg.wksp1_id,
        participants=[(coolorg.bob, "view")],
    )
    s2_id = _add_fake_session(
        backend,
        organization_id=coolorg.organization_id,
        realm_id=coolorg.wksp1_id,
        participants=[(coolorg.bob, "edit")],
    )
    s3_id = _add_fake_session(
        backend,
        organization_id=coolorg.organization_id,
        realm_id=coolorg.wksp1_id,
        participants=[(coolorg.alice, "edit"), (coolorg.bob, "view")],
    )
    s4_id = _add_fake_session(
        backend,
        organization_id=coolorg.organization_id,
        realm_id=coolorg.wksp1_id,
        participants=[(coolorg.alice, "view"), (coolorg.bob, "edit")],
    )
    # Other realm, shouldn't be impacted for `realm_unshared`
    other_realm_s5_id = _add_fake_session(
        backend,
        organization_id=coolorg.organization_id,
        realm_id=VlobID.new(),
        document_id=s1_id[2],  # Same document ID in different realms, unlikely but legal
        participants=[(coolorg.alice, "view"), (coolorg.bob, "edit")],
    )
    # Unrelated organization, shouldn't be impacted no matter what
    other_org_s6_id = _add_fake_session(
        backend,
        organization_id=OrganizationID("other"),
        realm_id=coolorg.wksp1_id,
        document_id=s1_id[2],  # Same document ID in different realms, unlikely but legal
        participants=[(coolorg.alice, "view"), (coolorg.bob, "edit")],
    )

    match kind:
        case "organization_expired":
            backend.editics._on_event(
                EventOrganizationExpired(organization_id=coolorg.organization_id)
            )
            expected_alice_authed = False
            expected_other_realm_alice_authed = False
            expected_other_realm_bob_authed = False
        case "user_revoked_or_frozen":
            backend.editics._on_event(
                EventUserRevokedOrFrozen(
                    organization_id=coolorg.organization_id, user_id=coolorg.bob.user_id
                )
            )
            expected_alice_authed = True
            expected_other_realm_alice_authed = True
            expected_other_realm_bob_authed = False
        case "realm_unshared":
            backend.editics._on_event(
                EventRealmCertificate(
                    organization_id=coolorg.organization_id,
                    timestamp=coolorg.alice.now_factory(),
                    realm_id=coolorg.wksp1_id,
                    user_id=coolorg.bob.user_id,
                    kind="UNSHARE",
                )
            )
            expected_alice_authed = True
            expected_other_realm_alice_authed = True
            expected_other_realm_bob_authed = True
        case "realm_archived":
            backend.editics._on_event(
                EventRealmCertificate(
                    organization_id=coolorg.organization_id,
                    timestamp=coolorg.alice.now_factory(),
                    realm_id=coolorg.wksp1_id,
                    user_id=coolorg.alice.user_id,
                    kind="ARCHIVED",
                )
            )
            expected_alice_authed = False
            expected_other_realm_alice_authed = True
            expected_other_realm_bob_authed = True
        case unknown:
            assert False, unknown

    def _participants_in_session(session_id: tuple[OrganizationID, VlobID, VlobID]):
        return [
            (p.user_id, p.authed is not None)
            for p in backend.editics._document_sessions[session_id].participants.values()
        ]

    assert _participants_in_session(s1_id) == [(coolorg.bob.user_id, False)]
    assert _participants_in_session(s2_id) == [(coolorg.bob.user_id, False)]
    assert _participants_in_session(s3_id) == [
        (coolorg.alice.user_id, expected_alice_authed),
        (coolorg.bob.user_id, False),
    ]
    assert _participants_in_session(s4_id) == [
        (coolorg.alice.user_id, expected_alice_authed),
        (coolorg.bob.user_id, False),
    ]
    assert _participants_in_session(other_realm_s5_id) == [
        (coolorg.alice.user_id, expected_other_realm_alice_authed),
        (coolorg.bob.user_id, expected_other_realm_bob_authed),
    ]
    assert _participants_in_session(other_org_s6_id) == [
        (coolorg.alice.user_id, True),
        (coolorg.bob.user_id, True),
    ]


@patch_backend_config_for_editics()
async def test_save_changes_without_is_save_lock_takes_the_lock(
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
) -> None:
    # The save lock is *taken* when the client sends `saveChanges`
    # (`isSaveLock` is only the probe that carries `syncChangesIndex` for the
    # desync check). So a `saveChanges` without a prior `isSaveLock` is accepted
    # and takes the lock.

    session_key = (coolorg.organization_id, coolorg.wksp1_id, alice_editics.document_id)

    async with alice_editics.listen():
        rep = await alice_editics.send(_auth_event(mode="edit"))
        assert rep is None
        assert isinstance(await alice_editics.recv(), EditicsServerEventAuth)
        await alice_editics.upload_initial_content(key_index=1, parts=[b"<bin>"])

        session = backend.editics._document_sessions[session_key]
        assert session.save_lock_holder is None

        # First save, straight `saveChanges` with no `isSaveLock`
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change 1>")]))
        assert isinstance(rep, EditicsServerEventUnSaveLock)
        assert rep.index == 0
        assert rep.syncChangesIndex == 1
        # The lock was taken by the save and released on completion
        assert session.save_lock_holder is None
        assert [c.encrypted_change for c in session.changes] == [(1, b"<change 1>")]

        # Same for the next save
        rep = await alice_editics.send(_save_changes_event(changes=[(1, b"<change 2>")]))
        assert isinstance(rep, EditicsServerEventUnSaveLock)
        assert rep.index == 1
        assert rep.syncChangesIndex == 2
        assert session.save_lock_holder is None
        assert len(session.changes) == 2


@patch_backend_config_for_editics()
async def test_save_changes_while_save_lock_held_by_another_participant_kicks(
    backend: Backend,
    coolorg: CoolorgRpcClients,
    alice_editics: EditicsSessionClient,
    bob_editics: EditicsSessionClient,
) -> None:
    # A `saveChanges` arriving while another participant holds the save lock is
    # refused.
    # Stricter than the OnlyOffice server (which just discards the event), the
    # editics server kicks the offender out with a `disconnectReason` and closes
    # its SSE connection.

    await wksp1_alice_gives_role(
        coolorg, backend, coolorg.bob.user_id, RealmRole.CONTRIBUTOR, wait_events=True
    )
    session_key = (coolorg.organization_id, coolorg.wksp1_id, alice_editics.document_id)

    async with alice_editics.listen():
        rep = await alice_editics.send(_auth_event(mode="edit"))
        assert rep is None
        assert isinstance(await alice_editics.recv(), EditicsServerEventAuth)
        await alice_editics.upload_initial_content(key_index=1, parts=[b"<bin>"])

        # Release the auth lock so Bob can join as an editor right away
        rep = await alice_editics.send(
            EditicsClientEventUnLockDocument(
                isSave=False, unlock=True, deleteIndex=None, releaseLocks=False
            )
        )
        assert rep is None

        async with bob_editics.listen():
            rep = await bob_editics.send(_auth_event(mode="edit"))
            assert rep is None
            assert isinstance(await bob_editics.recv(), EditicsServerEventAuth)

            # Alice takes the save lock and starts a multi-chunk save: the lock
            # stays held until `endSaveChanges: true`.
            rep = await alice_editics.send(EditicsClientEventIsSaveLock(syncChangesIndex=0))
            assert isinstance(rep, EditicsServerEventSaveLock)
            assert rep.lockedBySomebodyElse is False

            session = backend.editics._document_sessions[session_key]
            assert session.save_lock_holder == alice_editics.participant_session_id

            rep = await alice_editics.send(
                EditicsClientEventSaveChanges(
                    encryptedChanges=[(1, b"<Alice chunk 1>")],
                    startSaveChanges=True,
                    endSaveChanges=False,
                    deleteIndex=None,
                    excelAdditionalInfoIndexCols=None,
                    excelAdditionalInfoIndexRows=None,
                    encryptedCursorAdditionalInfo=None,
                    releaseLocks=False,
                )
            )
            assert isinstance(rep, EditicsServerEventSavePartChanges)
            assert session.save_lock_holder == alice_editics.participant_session_id
            assert len(session.changes) == 1

            # Bob tries to save while Alice holds the lock: kicked out
            rep = await bob_editics.send(_save_changes_event(changes=[(1, b"<Bob change>")]))
            assert isinstance(rep, EditicsServerEventDisconnectReason)
            assert rep.code == 4004
            assert "save lock held by another participant" in rep.description

            # Bob's SSE connection is closed (drain the events already buffered
            # before the close, then the stream ends)
            while True:
                try:
                    await bob_editics.recv_raw()
                except StopAsyncIteration:
                    break

            # Bob's change was not stored, and the lock is still Alice's
            assert session.save_lock_holder == alice_editics.participant_session_id
            assert [c.encrypted_change for c in session.changes] == [(1, b"<Alice chunk 1>")]

            # Bob's participant is de-authenticated: only an `auth` is accepted now
            with pytest.raises(RpcTransportError) as exc:
                await bob_editics.send(_save_changes_event(changes=[(1, b"<Bob again>")]))
            assert exc.value.rep.status_code == EditicsHttpStatus.ParticipantNotAuth.value
