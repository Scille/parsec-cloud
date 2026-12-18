# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager

import anyio
from anyio.streams.memory import MemoryObjectSendStream

from parsec._parsec import (
    DeviceID,
    OrganizationID,
    UserID,
    VlobID,
    editics_compute_sharding_index,
)
from parsec.components.auth import EditicsAuthInfo
from parsec.components.events import EventBus
from parsec.config import BackendConfig
from parsec.editics_protocol import (
    EditicsClientEvent,
    EditicsClientEventAuth,
    EditicsClientEventAuthChangesAck,
    EditicsClientEventClose,
    EditicsClientEventCursor,
    EditicsClientEventGetLock,
    EditicsClientEventGetMessages,
    EditicsClientEventIsSaveLock,
    EditicsClientEventMessage,
    EditicsClientEventParsecPersistOutcome,
    EditicsClientEventParsecRequestPersist,
    EditicsClientEventSaveChanges,
    EditicsClientEventUnLockDocument,
    EditicsClientEventUnSaveLock,
    EditicsParticipantSessionID,
    EditicsServerEvent,
    EditicsServerEventParsecInitialContentUploaded,
)
from parsec.events import (
    Event,
    EventOrganizationExpired,
    EventRealmCertificate,
    EventUserRevokedOrFrozen,
)

from . import document_session as document_session_module
from .auth import handle_auth
from .changes import (
    handle_is_save_lock,
    handle_save_changes,
    handle_un_save_lock,
    handle_unlock_document,
)
from .document_session import EditicsDocumentSession
from .document_session_helpers import handle_participant_departure
from .durable import BaseEditicsStorage
from .durable_purge_monitor import durable_purge_monitor
from .locks import handle_get_lock
from .messages import handle_cursor, handle_get_messages, handle_message
from .participant_session import ParticipantSession
from .persist import handle_persist_outcome, handle_request_persist
from .persist_monitor import DocumentSessions, persist_monitor
from .types import (
    EditicsDocumentSessionKey,
    EditicsFetchInitialContentBadOutcome,
    EditicsParticipantListenBadOutcome,
    EditicsParticipantSendBadOutcome,
    EditicsParticipantSendResult,
    EditicsParticipantSessionEventStream,
    EditicsUploadInitialContentBadOutcome,
    PersistAffinity,
)

PER_PARTICIPANT_MAX_BUFFER_EVENTS = 100


class BaseEditicsComponent(BaseEditicsStorage):
    def __init__(
        self,
        config: BackendConfig,
        event_bus: EventBus,
        background_task_group: anyio.abc.TaskGroup,
    ) -> None:
        self._config = config
        self._event_bus = event_bus
        # Task group used to run the persist and durable purge monitors in the background
        self._background_task_group = background_task_group
        # Sessions key is (organization ID, realm ID, document ID)
        self._document_sessions: DocumentSessions = {}
        # Per-session lock with waiter refcount so entries are cleaned up when idle
        self._session_locks: dict[EditicsDocumentSessionKey, tuple[anyio.Lock, int]] = {}
        # Editics document sessions are dispatched across the editics server
        # instances using a sharding algorithm:
        # - Each editics server instance must have the same configuration (so all
        #   servers must be updated&restarted whenever the configuration changes).
        # - Servers are ordered in a list, then we run:
        #
        #         server_index = hash(orgID + realmID + docID) % len(servers)
        #
        # Note the URL list must be sorted the same way as the one provided to
        # the clients in `events_listen`'s `OrganizationConfig` event, since both
        # the client and the server run the sharding algorithm on it.
        self._server_sharding_netlocs = tuple(
            netloc.lower()  # Netloc is case-insensitive
            for (_, netloc) in sorted(
                (addr.to_http_url(), addr.netloc) for addr in config.editics_server_addrs
            )
        )
        self._event_bus.connect(self._on_event)
        # Note we don't have a `__del__` to disconnect from the event bus: the lifetime
        # of this component is basically equivalent of the one of the event bus anyway

        self._background_task_group.start_soon(
            persist_monitor,
            config,
            lambda: self._document_sessions,
        )
        self._background_task_group.start_soon(durable_purge_monitor, self)

    @asynccontextmanager
    async def _lock_session_key(self, key: EditicsDocumentSessionKey) -> AsyncGenerator[None]:
        lock, waiters = self._session_locks.get(key, (None, 0))
        if lock is None:
            lock = anyio.Lock()
        self._session_locks[key] = (lock, waiters + 1)
        try:
            async with lock:
                yield
        finally:
            lock, waiters = self._session_locks[key]
            if waiters == 1:
                del self._session_locks[key]
            else:
                self._session_locks[key] = (lock, waiters - 1)

    def _on_event(self, event: Event) -> None:
        match event:
            case EventOrganizationExpired():
                for (organization_id, _, _), session in self._document_sessions.items():
                    if organization_id != event.organization_id:
                        continue
                    for participant in session.participants.values():
                        participant.access_denied_close_sse()

            case EventUserRevokedOrFrozen():
                for (organization_id, _, _), session in self._document_sessions.items():
                    if organization_id != event.organization_id:
                        continue
                    for participant in session.participants.values():
                        if participant.user_id != event.user_id:
                            continue
                        participant.access_denied_close_sse()

            case EventRealmCertificate():
                for (organization_id, realm_id, _), session in self._document_sessions.items():
                    if organization_id != event.organization_id or realm_id != event.realm_id:
                        continue

                    # Special case for archived event since it impacts everyone
                    # in the realm
                    if event.kind == "ARCHIVED":
                        for participant in session.participants.values():
                            participant.access_denied_close_sse()
                        continue

                    for participant in session.participants.values():
                        if participant.user_id != event.user_id:
                            continue
                        # Since the participant realm role is originally checked
                        # during `auth`, we have two possibility here:
                        # - The auth already occurred: we have to check that the new
                        #   realm role is compatible with the view/edit mode being used.
                        # - The auth hasn't occurred yet: this is an unlikely corner case
                        #   since auth is supposed to occur right after SSE is established.
                        #   So we just close the connection as it is the simplest way
                        #   to avoid weird concurrent bug due to a auth coroutine probably
                        #   racing with us right now.
                        if participant.authed is not None:
                            match event.kind:
                                case "UNSHARE":
                                    pass
                                case ("SHARE", new_realm_role):
                                    if participant.authed.view:
                                        if new_realm_role.can_read:
                                            continue
                                    else:  # Editor mode
                                        if new_realm_role.can_read and new_realm_role.can_write:
                                            continue
                                case "OTHER":
                                    continue
                        # ParticipantSession's new role is not longer enough
                        participant.access_denied_close_sse()

            case _:
                pass

    def get_sharding_netloc_for_document(
        self, organization_id: OrganizationID, realm_id: VlobID, document_id: VlobID
    ) -> str | None:
        """
        Return the netloc (e.g. `editics0.parsec.cloud`) of the editics server
        instance hosting this document session.
        `None` if editics is disabled (and hence no server instance hosts it).
        """
        match len(self._server_sharding_netlocs):
            case 0:  # Editics disabled
                return None
            case 1:  # Single editics server: no sharding
                return self._server_sharding_netlocs[0]
            case server_urls_count:  # Multiple editics servers: run the sharding algorithm
                return self._server_sharding_netlocs[
                    editics_compute_sharding_index(
                        server_urls_count, organization_id, realm_id, document_id
                    )
                ]

    async def _get_or_create_session_locked(
        self,
        key: EditicsDocumentSessionKey,
    ) -> EditicsDocumentSession:
        try:
            return self._document_sessions[key]
        except KeyError:
            durable_document_session = await self._storage_load_session(
                key, now_ms=document_session_module._editics_now()
            )
            if durable_document_session is not None:
                session = EditicsDocumentSession.from_durable(durable_document_session)
            else:
                session = EditicsDocumentSession()
            self._document_sessions[key] = session
            return session

    def _get_or_insert_participant(
        self,
        user_id: UserID,
        device_id: DeviceID,
        participant_session_id: EditicsParticipantSessionID,
        session: EditicsDocumentSession,
    ) -> ParticipantSession | None:
        """
        Return `None` if the participant exists but is related to another device
        (i.e. impersonation attempt ?)
        """
        participant = session.participants.get(participant_session_id)
        if participant is not None:
            if participant.device_id == device_id:
                return participant
            else:
                return None

        participant_index = session.next_participant_index
        session.next_participant_index += 1
        participant = session.participants[participant_session_id] = ParticipantSession(
            user_id=user_id,
            device_id=device_id,
            index=participant_index,
            participant_session_id=participant_session_id,
            created_at=session.monotonic_now(),
        )

        return participant

    async def upload_initial_content(
        self,
        auth_info: EditicsAuthInfo,
        document_id: VlobID,
        participant_session_id: EditicsParticipantSessionID,
        key_index: int,
        parts: AsyncIterator[bytes | memoryview[int]],
    ) -> EditicsUploadInitialContentBadOutcome | None:
        if not auth_info.realm_role.can_write:
            return EditicsUploadInitialContentBadOutcome.NOT_ALLOWED

        session_key = (auth_info.organization_id, auth_info.realm_id, document_id)
        async with self._lock_session_key(session_key):
            session = await self._get_or_create_session_locked(session_key)
            if session.initial_content_uploaded:
                return EditicsUploadInitialContentBadOutcome.ALREADY_UPLOADED

            participant = self._get_or_insert_participant(
                auth_info.user_id,
                auth_info.device_id,
                participant_session_id,
                session,
            )
            if participant is None:
                return EditicsUploadInitialContentBadOutcome.PARTICIPANT_DEVICE_MISMATCH
            session.last_connected_at = document_session_module._editics_now()

        async with session._initial_content_upload_lock:
            if session.initial_content_uploaded:
                return EditicsUploadInitialContentBadOutcome.ALREADY_UPLOADED

            outcome = await self._storage_upload_initial_content(
                key=session_key,
                created_at=session.created_at,
                last_persisted_timestamp=session.last_persisted_timestamp,
                now_ms=document_session_module._editics_now(),
                key_index=key_index,
                parts=parts,
            )
            if outcome is not None:
                return outcome

            async with self._lock_session_key(session_key):
                session.initial_content_uploaded = True
                session.last_connected_at = document_session_module._editics_now()
                # Notify only the viewers since the connected editors are either the
                # one that have done the upload, or ones that are trying to do a
                # concurrent upload (and will get the info from `alreadyUploaded: true`
                # in the server response).
                broadcasted_event = EditicsServerEventParsecInitialContentUploaded()
                for other in session.participants.values():
                    if (
                        other.participant_session_id == participant_session_id
                        or other.authed is None
                        or not other.authed.view
                        or not other.connected
                    ):
                        continue
                    other.send_event(broadcasted_event)

    async def fetch_initial_content(
        self,
        auth_info: EditicsAuthInfo,
        document_id: VlobID,
    ) -> tuple[int, AsyncIterator[bytes]] | EditicsFetchInitialContentBadOutcome:
        session_key = (auth_info.organization_id, auth_info.realm_id, document_id)
        return await self._storage_fetch_initial_content(session_key)

    @asynccontextmanager
    async def participant_listen(
        self,
        auth_info: EditicsAuthInfo,
        document_id: VlobID,
        participant_session_id: EditicsParticipantSessionID,
    ) -> AsyncGenerator[EditicsParticipantSessionEventStream | EditicsParticipantListenBadOutcome]:
        session_key = (auth_info.organization_id, auth_info.realm_id, document_id)
        sse_channel_sender: MemoryObjectSendStream[EditicsServerEvent] | None = None
        channel_receiver: EditicsParticipantSessionEventStream | None = None
        async with self._lock_session_key(session_key):
            session = await self._get_or_create_session_locked(session_key)
            participant = self._get_or_insert_participant(
                auth_info.user_id,
                auth_info.device_id,
                participant_session_id,
                session,
            )
            if participant is not None:
                # A participant can only have a single SSE connection, we consider any
                # previous one to be a zombie that we can close.
                if participant.sse_channel_sender is not None:
                    participant.sse_channel_sender.close()

                sse_channel_sender, channel_receiver = anyio.create_memory_object_stream[
                    EditicsServerEvent
                ](max_buffer_size=PER_PARTICIPANT_MAX_BUFFER_EVENTS)
                participant.sse_channel_sender = sse_channel_sender
                session.last_connected_at = document_session_module._editics_now()

        if participant is None:
            yield EditicsParticipantListenBadOutcome.PARTICIPANT_DEVICE_MISMATCH
            return
        assert sse_channel_sender is not None and channel_receiver is not None

        try:
            yield channel_receiver
        finally:
            sse_channel_sender.close()
            # New listen request replaces the previous one, so make sure we are
            # not overwriting the channel of a newer listen!
            if participant.sse_channel_sender is sse_channel_sender:
                participant.sse_channel_sender = None
                # The SSE connection dropped (i.e. the transport-level connection
                # was lost): handle the participant's departure.
                self._handle_participant_disconnected(session_key, session, participant)
            # else: this is a zombie connection that has been replaced by a
            # newer listen for the same participant. Its teardown must *not*
            # run the departure handling: the participant is still connected
            # through the newer channel, so releasing its locks and its auth
            # lock here would silently evict a live participant.

    def _handle_participant_disconnected(
        self,
        session_key: EditicsDocumentSessionKey,
        session: EditicsDocumentSession,
        participant: ParticipantSession,
    ) -> None:
        """
        Handle the participant's SSE connection dropping (i.e. the
        transport-level connection was lost, like a websocket dying without a
        close frame).

        An authenticated participant is *not* destroyed immediately: it stays in
        the session (hidden from the participants lists) so the connection can
        be restored with an `auth` client event carrying reconnection info,
        until the durable purge monitor evicts the session after the heartbeat
        timeout.
        """
        # The participant may have already left the session (e.g. it sent a
        # `close` client event before closing its SSE connection).
        if session.participants.get(participant.participant_session_id) is not participant:
            return
        session.last_connected_at = document_session_module._editics_now()
        # The participant hasn't send a `close` client event, this is the not-gracious
        # case so we give the client a less reliable affinity considering its connection
        # is likely unstable.
        participant.persist_affinity = PersistAffinity.PreviousNotReady
        handle_participant_departure(session, participant, notify_lock_release=False)
        # An unauthenticated participant can never be restored on reconnect, so
        # there is no point keeping it around once its SSE connection drops.
        if participant.authed is None:
            del session.participants[participant.participant_session_id]
            if not session.participants and self._document_sessions.get(session_key) is session:
                del self._document_sessions[session_key]

    async def participant_send(
        self,
        auth_info: EditicsAuthInfo,
        document_id: VlobID,
        participant_session_id: EditicsParticipantSessionID,
        event: EditicsClientEvent,
    ) -> EditicsParticipantSendResult:
        session_key = (auth_info.organization_id, auth_info.realm_id, document_id)
        async with self._lock_session_key(session_key):
            return await self._participant_send_locked(
                session_key, auth_info, participant_session_id, event
            )

    async def _participant_send_locked(
        self,
        session_key: EditicsDocumentSessionKey,
        auth_info: EditicsAuthInfo,
        participant_session_id: EditicsParticipantSessionID,
        event: EditicsClientEvent,
    ) -> EditicsParticipantSendResult:
        session = await self._get_or_create_session_locked(session_key)
        participant = self._get_or_insert_participant(
            auth_info.user_id,
            auth_info.device_id,
            participant_session_id,
            session,
        )
        if participant is None:
            # ParticipantSession exists but is related to another device (i.e. impersonation attempt ?)
            return EditicsParticipantSendBadOutcome.PARTICIPANT_DEVICE_MISMATCH

        # Special case for participant creation, achieved by the first `auth`
        if not participant.authed and not isinstance(event, EditicsClientEventAuth):
            return EditicsParticipantSendBadOutcome.PARTICIPANT_NOT_AUTH

        # The first connecting editor must upload the initial content as soon as
        # its `auth` is done.
        if (
            not session.initial_content_uploaded
            and (participant_authed := participant.authed) is not None
            and not participant_authed.view
            # `auth` while participant is already authenticated is for reconnection
            and not isinstance(
                event,
                (
                    EditicsClientEventAuth,
                    EditicsClientEventClose,
                ),
            )
        ):
            return EditicsParticipantSendBadOutcome.INITIAL_CONTENT_MISSING

        # Viewers are not allowed to send editor-only events...
        if (
            (participant_authed := participant.authed) is not None
            and participant_authed.view
            and isinstance(
                event,
                EditicsClientEventGetLock
                | EditicsClientEventSaveChanges
                | EditicsClientEventIsSaveLock
                | EditicsClientEventUnSaveLock
                | EditicsClientEventUnLockDocument
                | EditicsClientEventParsecRequestPersist
                | EditicsClientEventParsecPersistOutcome,
            )
        ):
            # ...and get their SSE connection kicked out for this!
            disconnect_reason_event = participant.access_denied_close_sse(
                send_disconnect_reason_event=False
            )
            return disconnect_reason_event

        match event:
            case EditicsClientEventCursor():
                return handle_cursor(session, participant, event)

            case EditicsClientEventUnLockDocument():
                return await handle_unlock_document(self, session_key, session, participant, event)

            case EditicsClientEventIsSaveLock():
                return handle_is_save_lock(session, participant, event)

            case EditicsClientEventSaveChanges():
                return await handle_save_changes(self, session_key, session, participant, event)

            case EditicsClientEventAuth():
                return handle_auth(auth_info, session, participant, participant_session_id, event)

            case EditicsClientEventGetMessages():
                return handle_get_messages(session)

            case EditicsClientEventGetLock():
                return handle_get_lock(session, participant, event)

            case EditicsClientEventMessage():
                return handle_message(session, participant, event)

            case EditicsClientEventAuthChangesAck():
                # The newcomer acknowledges the changes backlog (delivered as a
                # single chunk in step 1, so there is nothing to track here).
                return None

            case EditicsClientEventClose():
                # Voluntary leave (unlike `unLockDocument` which keeps the connection
                # alive): the participant is removed from the session and the locks it
                # holds are released.
                #
                # Note the leaving participant's SSE channel is left as-is: the client
                # closes it right after the `close` (and it could not receive events
                # anymore anyway, given broadcasts only target the participants present
                # in the session).

                del session.participants[participant_session_id]
                # No need to update `participant.persist_affinity` here: the whole
                # `participant` object is going to be destroyed anyway

                # Voluntary leave: the region locks are released *with* a
                # `releaseLock` broadcast to the other participants (unlike a
                # disconnect).
                handle_participant_departure(session, participant, notify_lock_release=True)

                # The in-memory session only lives through its participants: drop it
                # once the last one is gone. Durable storage retains unpersisted
                # changes (and the durable purge monitor will clean up the storage
                # entry once eligible).
                if not session.participants:
                    del self._document_sessions[session_key]
                    if session.initial_content_uploaded:
                        await self._storage_mark_no_participants(session_key)

                # Fire-and-forget: nothing left to reply to the leaving client.
                return None

            case EditicsClientEventUnSaveLock():
                return handle_un_save_lock(session, participant, event)

            case EditicsClientEventParsecRequestPersist():
                return handle_request_persist(session)

            case EditicsClientEventParsecPersistOutcome():
                return await handle_persist_outcome(self, session_key, session, participant, event)
