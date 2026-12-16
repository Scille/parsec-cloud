// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

// Support for collaborative edition mode.
//
// This mode works similarly than the offline one (load the document into the
// OnlyOffice editor with x2t, handle saves/images with the parent window), except
// the OnlyOffice editor's "server" is not a local mock but the actual Parsec
// editics server:
//
// - Editor events (OnlyOffice protocol) are translated into the editics
//   protocol by `EditicsTranslator` (see `collaborative_protocol.js`) and sent
//   with a HTTP POST.
// - Server events received on a SSE stream are translated back and pushed to
//   the editor.
//
// The routes and the event schemas are the ones implemented by the server
// (see `server/parsec/asgi/editics.py` & `server/parsec/editics_protocol.py`):
//
//     GET  {serverUrl}/authenticated/{organizationId}/editics/{realmId}/{documentId}/listen?psid={participantSessionId}
//     POST {serverUrl}/authenticated/{organizationId}/editics/{realmId}/{documentId}/send?psid={participantSessionId}
//
//     GET  {serverUrl}/authenticated/{organizationId}/editics/{realmId}/{documentId}/initial_content?psid={participantSessionId}
//     POST {serverUrl}/authenticated/{organizationId}/editics/{realmId}/{documentId}/initial_content?psid={participantSessionId}

// cspell: words docscoapi

import { DeviceID } from '@/plugins/libparsec';
import type OO from 'onlyoffice-editor';
import type {
  EditicsClientEvent,
  EditicsServerEvent,
  EditicsServerEventAuth,
  EditicsServerEventParsecAssignPersist,
  EditicsServerEventParsecPersisted,
  EditicsTimestampMs,
} from './collaborative_protocol';
import { EDITICS_API_VERSION, EditicsTranslator } from './collaborative_protocol';
import type { EditicsModeController } from './common';
import {
  convertFromNativeFormat,
  getApi,
  getCollectedMediaFiles,
  isDocumentModified,
  loadDocument,
  postToParent,
  prepareDocumentContent,
  requestParentDocumentContent,
  rpcToParent,
  serializeDocument,
} from './common';
import {
  setEditorSaveButtonEnabled,
  startEditorSaveButtonSync,
  stopEditorSaveButtonSync,
  syncEditorSaveButton,
} from './editor_save_button';
import type {
  EditicsCollaborativeOptions,
  EditicsErrorKind,
  EditicsOpenOptions,
  EditicsRpcDecryptBatchReply,
  EditicsRpcEncryptBatchReply,
  EditicsRpcParticipantNameReply,
  EditicsRpcPersistReply,
  EditicsRpcSaveReply,
  EditicsRpcTokenReply,
} from './parent_host_api';

// Time we give the parent to answer a device name resolution request before
// giving up (the participant display names are not critical, so the document
// opening is not blocked for long: the translator falls back on a placeholder).
const RESOLVE_NAME_TIMEOUT_MS = 3000;

// Time we give the SSE stream to be open before starting the editor anyway
// (the editor takes several seconds to load, so the stream is expected to be
// long ready by the time the editor sends its `auth` event; this is just a
// safety net so the two don't race). The stream must be open by then: the
// server completes the `auth` handshake by pushing the reply on it.
const SSE_OPEN_TIMEOUT_MS = 2000;

// The SSE stream is re-opened with this delay when it drops (see `sseLoop`):
// the server keeps the participant slot and its state on a transport
// disconnection, so the stream can be restored transparently.
const SSE_RECONNECT_DELAY_MS = 2000;

// Delay between the retries of the session requests the server answered with
// a 503, i.e. temporarily unavailable (see `TRANSIENT_HTTP_STATUS` and
// `editicsFetchRetryingTransient`).
const TRANSIENT_RETRY_DELAY_MS = 2000;

// Time we give the parent to answer an original-content crypto request
// (encrypt/decrypt) before giving up: sealing a big converted document with
// the workspace key can take a while, but the document opening should not be
// blocked forever either.
const CONTENT_CRYPTO_TIMEOUT_MS = 30000;

// Time we give the parent to answer a session-payload crypto request
// (encrypt/decrypt of a change fragment, cursor or message). The crypto is
// purely local so this is only a safety net against a stuck parent.
const CHANGE_CRYPTO_TIMEOUT_MS = 10000;

// Time we give the parent to complete a persist round-trip: it serializes... well,
// the host serializes and converts, the parent persists the document into the
// workspace and synchronizes it with the server (a big document over a slow
// connection can take a while).
const PERSIST_TIMEOUT_MS = 60000;

// Time we give the OnlyOffice editor to flush its local changes into the
// session (see `requestPersist`): the flushes are usually a matter of
// milliseconds, but the editor keeps retrying while its changes cannot be
// sent (e.g. the co-authoring transport is down), hence the safety net (the
// request is then sent anyway, the server ignores it until the changes reach
// the session, and its auto-save takes over from there).
const FLUSH_WAIT_POLL_INTERVAL_MS = 200;
const FLUSH_WAIT_TIMEOUT_MS = 5000;

// The authentication token for the editics server routes has a limited
// validity: the server rejects it once its timestamp is out of the ballpark
// (~5 minutes, see `BALLPARK_CLIENT_LATE_OFFSET` in `server/parsec/ballpark.py`).
// The token is generated by the parent on demand (see `oo-rpc-generate-auth-token`) and
// cached until it is not fresh enough anymore, leaving a margin for the
// requests already in flight (e.g. the initial content upload of a big
// document) before refreshing it proactively.
const TOKEN_MAX_AGE_MS = 240_000;

// Time we give the parent to answer an `oo-rpc-generate-auth-token` request before giving
// up: the token generation is purely local (a signature with the device's
// signing key), so this is only a safety net against a stuck parent.
const TOKEN_REQUEST_TIMEOUT_MS = 10000;

// The initial content is exchanged as a "bundle" (see
// `server/parsec/asgi/editics.py`):
//
//     bundle = <key_index as u32 big endian> + <part 0> + <part 1> + ...
//     part = <part size as u32 big endian> + <part ciphertext>
//
// The parts are opaque to the server: our libparsec encrypt/decrypt pair (see
// `encryptOriginalContent`/`decryptOriginalContent` below) batches them with
// the session payloads.
const INITIAL_CONTENT_MEDIA_TYPE = 'application/vnd.parsec.bundled-initial-content';

// The session payloads are freshly allocated buffers (from `TextEncoder.encode`
// or `Uint8Array.fromBase64`), so they can be transferred to the parent
// instead of being copied by the structured clone. The ownership check keeps
// us safe should a future caller pass a view on a shared buffer (transferring
// it would detach the other views' data); empty buffers are left to the
// structured clone, which copies nothing for them.
function transferBuffer(data: Uint8Array): Transferable[] {
  return data.byteOffset === 0 && data.byteLength > 0 && data.byteLength === data.buffer.byteLength && data.buffer instanceof ArrayBuffer
    ? [data.buffer]
    : [];
}

// The batch crypto requests carry their payloads as a single flat buffer (the
// i-th payload is `flat[offsets[i]..offsets[i+1]]`), so the whole batch crosses
// the iframe boundary as one buffer instead of one per payload.
function flattenBuffers(payloads: Uint8Array[]): { flat: Uint8Array; offsets: number[] } {
  const offsets = [0];
  for (const payload of payloads) {
    offsets.push(offsets[offsets.length - 1] + payload.byteLength);
  }
  const flat = new Uint8Array(offsets[offsets.length - 1]);
  let pos = 0;
  for (const payload of payloads) {
    flat.set(payload, pos);
    pos += payload.byteLength;
  }
  return { flat, offsets };
}

// The counterpart of `flattenBuffers`: the views over the flat buffer.
function unflattenBuffers(flat: Uint8Array, offsets: number[]): Uint8Array[] {
  const payloads: Uint8Array[] = [];
  for (let i = 0; i < offsets.length - 1; i++) {
    payloads.push(flat.subarray(offsets[i], offsets[i + 1]));
  }
  return payloads;
}

// --- original content media part (de)framing ------------------------------
//
// The original content (the OnlyOffice `.bin` of the document's x2t
// conversion, plus the media files it references) is exchanged with the
// editics session as one encrypted part per file (see the bundle wire format
// in `server/parsec/asgi/editics.py`): part 0 is the `.bin` (encrypted
// as-is), the following parts are the media files, each framed with its name
// before encryption so the media names don't leak to the server:
//
//   [u32 name byte length][name UTF-8 bytes][content bytes]

function frameMedia(name: string, content: Uint8Array): Uint8Array {
  const nameBytes = new TextEncoder().encode(name);
  const out = new Uint8Array(4 + nameBytes.byteLength + content.byteLength);
  const view = new DataView(out.buffer);
  view.setUint32(0, nameBytes.byteLength);
  out.set(nameBytes, 4);
  out.set(content, 4 + nameBytes.byteLength);
  return out;
}

function unFrameMedia(data: Uint8Array): [string, Uint8Array] {
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  if (data.byteLength < 4) {
    throw new Error('truncated media part');
  }
  const nameLength = view.getUint32(0);
  if (4 + nameLength > data.byteLength) {
    throw new Error('truncated media part');
  }
  const name = new TextDecoder().decode(data.slice(4, 4 + nameLength));
  return [name, data.slice(4 + nameLength)];
}

// The subset of the editor api's co-authoring wrapper needed to signal the
// transport state to the editor (see `notifyEditorOfTransportDrop`): the
// OnlyOffice typings only expose a fraction of the editor api, hence the
// loose shapes.
interface EditorCoAuthoringApi {
  _CoAuthoringApi?: {
    _onServerClose?: (explicit: boolean) => void;
    socketio?: { onopen?: () => void };
    isCloseCoAuthoring?: boolean;
  };
}

// The cached authentication token for the editics server routes, generated
// by the parent on demand (see `oo-rpc-generate-auth-token`): `generatedAtMs` is when the
// parent replied, a good approximation of the token's own timestamp since it
// is generated right before answering.
interface EditicsToken {
  value: string;
  generatedAtMs: number;
}

// The OnlyOffice editor API, extended with the callback registration the
// editor uses internally (`asc_registerCallback`, not part of the typings:
// unlike `attachEvent`, the callbacks registered this way run *after* the
// web-apps' own, which is what our save button re-assertion relies on, see
// `CollaborativeMode.onDocumentReady`).
interface OOApiWithRegisterCallback {
  asc_registerCallback?: (name: string, callback: (...args: unknown[]) => void) => void;
}

// The OnlyOffice editor API, extended with the marker used to install the
// user save hook at most once (see `hookEditorUserSaves`).
type OOApiWithUserSaveHook = OO.OOApi & { __editicsUserSaveHooked?: boolean };

// Hooks the editor api's `asc_Save`: the user-initiated saves that do not go
// through the save buttons (the Ctrl+S and Ctrl+Shift+S shortcuts, the
// File > Save menu item) all end up calling it, and like the button clicks
// (see `startEditorSaveButtonSync`) they must ask the editics server for a
// persist round instead of only flushing the local changes into the session
// (the editor's own behavior, which leaves the workspace file unsaved).
// The engine-internal saves are told apart by their `isAutoSave` argument
// (the collaborative autosave loop and the collaborative undo recovery call
// `asc_Save(true)`), and the host-initiated flushes (see
// `CollaborativeEditicsServer.flushEditorChanges`) by `isHostFlush`: neither
// triggers a persist request. The save buttons' own clicks are not told apart
// (they call `asc_Save` through `tryToSave` in the web-apps): their persist
// request then races the one of their click hook, which is harmless (the
// editics server coalesces concurrent `parsecRequestPersist` into a single
// round, see the `EditicsClientEventParsecRequestPersist` handling).
function hookEditorUserSaves(isHostFlush: () => boolean, onUserSave: () => void): void {
  const api = getApi() as OOApiWithUserSaveHook | null;
  if (api === null || typeof api.asc_Save !== 'function' || api.__editicsUserSaveHooked === true) {
    return;
  }
  api.__editicsUserSaveHooked = true;
  const originalAscSave = api.asc_Save.bind(api);
  // eslint-disable-next-line camelcase -- the OnlyOffice api's own naming
  api.asc_Save = (...args: unknown[]): boolean => {
    // The engine-internal saves pass `isAutoSave` as their first argument
    // (see `asc_Save(isAutoSave, isIdle)`), the user-initiated ones either
    // don't pass it at all or pass `false`.
    if (args[0] !== true && !isHostFlush()) {
      onUserSave();
    }
    return originalAscSave(...args);
  };
}

// The session is over and the editor cannot work anymore: the error is
// reported to the parent (as an `oo-event-error`, surfacing to the user) and the
// session torn down when it is raised (see `fatalSessionError`).
export class EditicsSessionFatalError extends Error {
  constructor(details: string) {
    super(details);
  }
}

// The editics protocol statuses whose response is not a plain success or
// failure, but is interpreted by the caller where they occur (see
// `EditicsHttpStatus` in `server/parsec/asgi/editics.py`): the initial content
// routes' `485 InitialContentMissing` and `486 InitialContentAlreadyUploaded`
// (see `uploadSessionContent`/`fetchSessionContent`).
const CALLER_INTERPRETED_HTTP_STATUSES = new Set<number>([485, 486]);

// The server is temporarily unable to serve the session, e.g. it is
// overloaded or restarting (note a reverse proxy in front of it produces
// the status as well). Unlike the statuses `editicsFetch` treats as fatal,
// the session is expected to recover: it is kept up and the connection
// attempts keep being made from time to time (see `sseLoop` and
// `editicsFetchRetryingTransient`), with the OnlyOffice editor idling in its
// reconnecting state in the meantime.
const TRANSIENT_HTTP_STATUS = 503; // ServiceUnavailable

// The editics protocol version spoken by this client (see
// `EDITICS_API_VERSION`) is not supported by the server, i.e. a major
// version bump: the two can never communicate, no retry can fix it (see
// `UnsupportedApiVersion` in `server/parsec/asgi/editics.py`).
const UNSUPPORTED_API_VERSION_HTTP_STATUS = 422;

function logError(message: string, error?: unknown): void {
  console.error(`[editics-collaborative] ${message}`, error ?? '');
}

function logWarn(message: string, error?: unknown): void {
  console.warn(`[editics-collaborative] ${message}`, error ?? '');
}

// The SSE stream lifecycle is logged at the info level (i.e. visible by
// default, but not as an error): a transient stream loss is an expected
// condition that the loop recovers from (see `sseLoop`), but it leaves the
// other participants' editors in single-user bookkeeping for a while (see
// the transport drop/reopen notes in `notifyEditorOfTransportDrop`), so
// having a trace of every open/close/reconnect is precious forensics when
// investigating a desynchronization report.
function logInfo(message: string, ...details: unknown[]): void {
  console.info(`[editics-collaborative] ${message}`, ...details);
}

// The OnlyOffice "server" of the collaborative mode: implements the
// `MockServer` interface (i.e. answers the editor's co-authoring protocol)
// by forwarding the translated events to/from the editics server.
export class CollaborativeEditicsServer implements OO.MockServer {
  private editor: OO.DocEditor;
  private options: EditicsOpenOptions;
  private collaborativeOptions: EditicsCollaborativeOptions;
  // Arbitrary UUID chosen client-side: identifies this edition session
  // participation towards the server (it survives SSE reconnections, see
  // `server/parsec/components/editics.py`).
  private participantId: string = crypto.randomUUID().replace(/-/g, '');
  private translator: EditicsTranslator;
  // The SSE stream is implemented with `fetch` (the `EventSource` API cannot
  // set the `Authorization`/`Api-Version` headers the server expects): the
  // controller aborts the in-flight request, and the loop flag stops the
  // reconnection attempts.
  private sseAbort: AbortController | undefined = undefined;
  private closed = false;
  // Whether the SSE stream is currently established, and the pending
  // requests waiting for it to be (re)established (see `waitForSseStream`).
  private sseStreamEstablished = false;
  private sseStreamWaiters: Array<() => void> = [];

  // Where the document currently loaded (or being loaded) into the editor
  // comes from: `null` until a document is on its way, 'local' for our own x2t
  // conversion (a viewer before the first editor's upload), 'server' for the
  // session's initial content. A viewer holding a local
  // conversion must reload the host page when the content gets uploaded
  // (`parsecInitialContentUploaded`), and so does anyone whose auth says the
  // content is uploaded while holding a local conversion (the restore case).
  private documentSource: 'local' | 'server' | null = null;
  // The initial-content flow runs at most once per host page (the document
  // is loaded exactly once): a parked newcomer completing its handshake
  // receives a second `auth` server event, which must not restart it.
  private contentFlowStarted = false;
  // The local conversion kept around while our upload is in flight: it is
  // loaded into the editor if the upload wins (first-upload-wins), abandoned
  // if the session already has a content.
  private pendingLocalContent: { bin: Uint8Array; medias: Array<[string, Uint8Array]> } | undefined;

  // The pending delivery of the `close` client event, set by `close()` (see
  // `waitForClose`).
  private closeSend: Promise<void> | undefined = undefined;

  // Timestamp as of which the editor is known to reflect every session change and history
  // truncation up to it (advanced in the server events delivery order, see `enqueueDelivery`, so
  // that the persist assignment handling — also in the delivery order, see `enqueueStep` — sees a
  // consistent value). It is used by the persist assignment handling to check it is caught up with
  // the session (the assignment's `lastChangeTime` is a timestamp, see the `parsecAssignPersist`
  // event in the editics protocol).
  // Note the `auth` handshake advances it to the participant's connect time: the fresh-join backlog
  // it completes covers every pre-join mutation (truncations included), but carries only the
  // surviving changes' timestamps (which can be older than the last truncation).
  private caughtUpTime: EditicsTimestampMs = 0;
  // Timestamp of the last actual session change or history truncation applied by the editor, i.e.
  // the same tracking as `caughtUpTime` except the `auth` handshake's connect time is not counted as
  // a change: the connect time is always posterior to the session creation timestamp that
  // initializes `lastPersistedTime` (see the `auth` event in the editics protocol), so counting it
  // would mark a freshly-joined session as unsaved even though its state is fully persisted (e.g.
  // a document just opened, see `hasUnpersistedChanges`).
  private lastChangeTime: EditicsTimestampMs = 0;
  // Timestamp as of which the workspace file is known to cover the session state (see the
  // `lastPersistedTime` field of the `auth` event, where it comes from at join time).
  // Advanced by the `parsecPersisted` broadcasts.
  private lastPersistedTime: EditicsTimestampMs = 0;
  // The persist assignment received while the document was still loading, held until the document
  // is ready (see `handleAssignPersist`/`onDocumentReady`).
  private pendingPersistAssignment: EditicsServerEventParsecAssignPersist | undefined = undefined;
  // Whether a persist round is currently in flight (from our own request or an assignment): the
  // save state shows 'saving' until it settles.
  private persistRoundInFlight = false;

  // See `CollaborativeEditicsServer.onPersistSettled`: set by `CollaborativeMode.requestSave`
  // while a parent-requested save is waiting for the persist round triggered by its
  // `parsecRequestPersist` to complete.
  onPersistSettled: ((success: boolean) => void) | undefined = undefined;

  // Whether the workspace file is missing some of the session's state (the editor's own
  // "modified" state is not a valid indicator, as the changes are flushed to the session
  // continuously).
  // The comparison is made on the server's monotonic timestamps: the change indexes are not
  // monotonic (an undo truncates the history, moving the total change count backwards), so they
  // cannot be used here.
  // The test is conservative: a change that raced the persist assignment (i.e. landed after the
  // round's `persistTime` but before the assignee serialized) is covered by the persisted export,
  // yet still shows up as unpersisted here — the server schedules a corrective round for it anyway
  // (see the `parsecPersisted` event in the editics protocol).
  hasUnpersistedChanges(): boolean {
    return this.lastChangeTime > this.lastPersistedTime;
  }

  // Emits a save state to the parent (see `oo-event-save-state`): nothing is
  // emitted until the document actually needs attention — a freshly opened
  // document with no modification keeps its save indicator hidden (like in
  // the offline mode), notably the editor fires a `modified-changed` event
  // when its loading completes (see `CollaborativeMode.onDocumentReady`).
  private saveStateEmitted = false;

  private postSaveState(state: 'unsaved' | 'saving' | 'saved'): void {
    // A viewer is never involved in the persist rounds (the server forbids it
    // to even request one): it must not report any save state, notably the
    // 'unsaved' coming with the editors' change broadcasts (a read-only
    // viewer has nothing to save, and the indicator would otherwise drive
    // the parent into asking it to save on its way out).
    if (this.options.mode !== 'edit') {
      return;
    }
    this.saveStateEmitted = true;
    postToParent({ command: 'oo-event-save-state', state });
  }
  // Emits the current save state to the parent: the session's persist
  // tracking combined with the editor's own dirty state (the editor's changes
  // not yet flushed to the session are not covered by the persist tracking,
  // see `lastChangeTime`). Viewers emit nothing (see `postSaveState`).
  private emitSaveState(): void {
    if (this.options.mode !== 'edit') {
      return;
    }
    const unsaved = this.hasUnpersistedChanges() || isDocumentModified();
    // The editor's own save button follows the same state (see
    // `setEditorSaveButtonEnabled` in `editor_save_button.ts`): enabled while
    // some of the session's state is not persisted into the workspace file
    // yet, disabled once everything is. Note this is also re-asserted on the
    // editor's own recomputes (see `CollaborativeMode.onDocumentReady`),
    // this is the instant update on the session-driven changes (e.g. a
    // `parsecPersisted` broadcast).
    setEditorSaveButtonEnabled(unsaved);
    if (!this.saveStateEmitted && !unsaved) {
      // Nothing was ever reported and there is nothing to report: the save
      // indicator stays hidden.
      return;
    }
    this.postSaveState(unsaved ? 'unsaved' : 'saved');
  }

  // Sends a `parsecRequestPersist` client event: the editics server then
  // orchestrates the persist round (it may assign it to another participant),
  // which completes through the `parsecPersisted` broadcast.
  //
  // The editor may still hold local changes not flushed to the session yet:
  // the server ignores a persist request while the session has nothing
  // unpersisted (the request would be silently dropped, leaving the manual
  // save waiting for a broadcast that would never come), so the request is
  // only sent once the editor is done flushing. `flushEditor` triggers the
  // flush itself (e.g. the parent-requested save); the editor's own save
  // button click already flushes on its own (see `tryToSave` in the web-apps
  // Toolbar controller), and only waits for it to complete.
  requestPersist(options: { flushEditor: boolean }): void {
    if (this.closed) {
      // The session is over: the pending manual save (if any) must not be
      // left hanging on a round that will never complete.
      this.notifyPersistSettled(false);
      return;
    }
    if (this.options.mode !== 'edit') {
      // Defense in depth: the server forbids a viewer from requesting a
      // persist (and the save flows never ask it to, see
      // `CollaborativeMode.requestSave`).
      this.notifyPersistSettled(true);
      return;
    }
    this.persistRoundInFlight = true;
    this.postSaveState('saving');
    void this.waitForEditorFlush(options.flushEditor).then((): void => {
      if (this.closed) {
        this.notifyPersistSettled(false);
        return;
      }
      if (!this.hasUnpersistedChanges() && !isDocumentModified()) {
        // Nothing to persist anymore (e.g. the changes were covered by a
        // persist round while we waited for the flush): sending the request
        // would be silently ignored by the server (nothing new since the
        // last persist), leaving the manual save hanging.
        this.persistRoundInFlight = false;
        this.emitSaveState();
        this.notifyPersistSettled(true);
        return;
      }
      this.sends = this.sends
        .then(async () => {
          await this.postClientEvent({ type: 'parsecRequestPersist' });
        })
        .catch((e: unknown) => {
          logError('Failed to request the persist', e);
          this.persistRoundInFlight = false;
          this.emitSaveState();
          this.notifyPersistSettled(false);
        });
    });
  }

  // Whether `flushEditorChanges` is currently running: the user save hook
  // (see `hookEditorUserSaves`) must not react to the `asc_Save` call it
  // makes (the flush is already part of a save/persist flow).
  private flushingEditorChanges = false;

  // Waits until the editor has flushed its local changes into the session,
  // triggering the flush first when asked to (see `requestPersist`). Safety
  // net: the editor keeps retrying its flush while its changes cannot be sent
  // (e.g. the co-authoring transport is down), so the wait gives up after
  // `FLUSH_WAIT_TIMEOUT_MS`.
  private async waitForEditorFlush(flushEditor: boolean): Promise<void> {
    if (!isDocumentModified()) {
      return;
    }
    if (flushEditor) {
      this.flushEditorChanges();
    }
    const deadline = Date.now() + FLUSH_WAIT_TIMEOUT_MS;
    while (isDocumentModified() && Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, FLUSH_WAIT_POLL_INTERVAL_MS));
    }
  }

  // Whether `asc_Save` is currently invoked by our own flush (see
  // `flushEditorChanges`): exposed for the user save hook (see
  // `hookEditorUserSaves`).
  isFlushingEditorChanges(): boolean {
    return this.flushingEditorChanges;
  }

  // Flushes the editor's local changes into the session through the editor's
  // own save flow (`asc_Save` -> `isSaveLock` -> `saveChanges` ->
  // `unSaveLock`): part of a save/persist flow (see `waitForEditorFlush` and
  // `runAssignedPersist`), never a user save.
  private flushEditorChanges(): void {
    this.flushingEditorChanges = true;
    try {
      window.ooDocEditor?.save();
    } finally {
      this.flushingEditorChanges = false;
    }
  }

  // The document finished loading: run the persist assignment held while it was loading, if any.
  onDocumentReady(): void {
    const assignment = this.pendingPersistAssignment;
    this.pendingPersistAssignment = undefined;
    if (assignment !== undefined && !this.closed) {
      // Run the held assignment through the deliveries chain, like a regular assignment (see
      // `handleAssignPersist`): every server event received before must be applied by the editor
      // before the document is exported, and nothing may be applied concurrently (the covered
      // changes count reported by `runAssignedPersist` is a snapshot of the export).
      this.enqueueStep(() => this.runAssignedPersist(assignment));
    }
  }

  // The editor's own dirty state changed (see `CollaborativeMode.onDocumentReady`):
  // recompute the save state, unless a persist round is in flight (it shows 'saving' until it
  // settles).
  onEditorModifiedChanged(): void {
    if (this.closed || this.persistRoundInFlight) {
      return;
    }
    this.emitSaveState();
  }

  // Resolves the ongoing parent-requested save (if any): see
  // `CollaborativeEditicsServer.onPersistSettled` (used by
  // `CollaborativeMode.requestSave`).
  private notifyPersistSettled(success: boolean): void {
    const settled = this.onPersistSettled;
    this.onPersistSettled = undefined;
    settled?.(success);
  }

  // The editor's events are translated (async, the encryption capabilities are
  // async) then POSTed: both steps are serialized on this chain so the events
  // keep their emission order towards the server.
  private sends: Promise<void> = Promise.resolve();

  // Same for the server events: cooked (async, the decryption/name resolution
  // capabilities are async) then pushed to the editor in reception order.
  private deliveries: Promise<void> = Promise.resolve();

  // The current authentication token for the editics server routes, generated
  // by the parent on demand (the only side with access to libparsec, hence
  // the device's signing key): it has a limited validity, so it is cached only
  // while fresh (see `TOKEN_MAX_AGE_MS`) and refreshed on the server's
  // `498 TokenExpired` (see `editicsFetch`).
  private token: EditicsToken | undefined = undefined;
  // Deduplicates the concurrent token fetches towards the parent (e.g. the
  // SSE reconnection racing a send).
  private tokenInFlight: Promise<EditicsToken> | undefined = undefined;
  // Whether the fatal error was already reported to the parent (every
  // subsequent session request fails the same way, see `fatalSessionError`).
  private fatalErrorReported = false;

  constructor(editor: OO.DocEditor, options: EditicsOpenOptions) {
    if (options.collaborative === undefined) {
      // Defense in depth: the parent is expected to serve the offline host
      // page when no collaborative session is provided (see
      // `src/services/editics.ts`).
      throw new Error('Missing collaborative session info');
    }
    this.editor = editor;
    this.options = options;
    this.collaborativeOptions = options.collaborative;

    this.translator = new EditicsTranslator(
      {
        workspaceId: this.collaborativeOptions.realmId,
        vlobId: this.collaborativeOptions.documentId,
        isWordEditor: this.options.documentType === 'word',
      },
      {
        getHumanLabelFromDeviceId: async (deviceId: DeviceID) => {
          const participantName = await this.resolveParticipantName(deviceId);
          return participantName !== undefined
            ? { ok: true, value: participantName }
            : { ok: false, kind: 'libparsec', error: `Cannot resolve the device ID ${deviceId}` };
        },
        // The session payloads (change fragments, cursors, messages) are
        // sealed with the workspace's latest realm key by the parent (the
        // only side with libparsec access): the editics server only ever sees
        // the opaque ciphertext, and the key index travels along the wire so
        // the other participants can resolve the key on their side. The
        // payloads travel as a single flat buffer (see `EditicsLibparsecDeps`
        // in `collaborative_protocol.js`), passed through as-is towards
        // libparsec.
        encryptBatch: async (
          flatCleartexts: Uint8Array,
          offsets: number[],
        ): Promise<{ keyIndex: number; flatCiphertexts: Uint8Array; offsets: number[] }> => {
          return await this.requestParentEncrypt(flatCleartexts, offsets, CHANGE_CRYPTO_TIMEOUT_MS);
        },
        decryptBatch: async (keyIndex: number, flatCiphertexts: Uint8Array, offsets: number[]) => {
          try {
            const cleartexts = await this.requestParentDecrypt(keyIndex, flatCiphertexts, offsets, CHANGE_CRYPTO_TIMEOUT_MS);
            return { ok: true as const, value: cleartexts };
          } catch (e: unknown) {
            return { ok: false as const, kind: 'libparsec' as const, error: String(e) };
          }
        },
      },
    );
  }

  // --- OnlyOffice MockServer API ------------------------------------------

  onMessage(msg: OO.OOClientEvent): void {
    if (this.closed) {
      return;
    }
    this.sends = this.sends
      .then(async () => {
        const result = await this.translator.cookClientEvent(msg);
        if (!result.ok) {
          // An editor event that cannot be translated is silently dropped
          // otherwise: the session state would desynchronize without any
          // trace, so the session cannot go on as-is.
          logError(`Failed to translate the editor '${msg.type}' event`, result.error);
          this.fatalSessionError(`Failed to translate the editor '${msg.type}' event: ${result.error}`);
          return;
        }
        // `null` when the event has no editics counterpart (e.g. `rpc`,
        // `clientLog`) or is not supported yet (e.g. `getLock`, `close`).
        const cooked = result.value;
        if (cooked === null || cooked === undefined) {
          return;
        }
        await this.postClientEvent(cooked);
      })
      .catch((e: unknown) => logError(`Failed to handle the editor '${msg.type}' event`, e));
  }

  // --- Session lifecycle ---------------------------------------------------

  // Opens the SSE stream and resolves once it is open (or after a timeout, so
  // a server hiccup cannot block the document opening forever).
  async start(): Promise<void> {
    await new Promise<void>((resolve) => {
      let settled = false;
      const done = (): void => {
        if (!settled) {
          settled = true;
          resolve();
        }
      };
      // The stream is (re)opened by the loop below: resolve as soon as the
      // first connection is established, the loop keeps it alive afterwards.
      this.sseAbort = new AbortController();
      this.sseAbort.signal.addEventListener('abort', done, { once: true });
      this.sseLoop(done, this.sseAbort.signal).catch((e: unknown) => logError('SSE loop crashed', e));
      setTimeout(done, SSE_OPEN_TIMEOUT_MS);
    });
  }

  // Keeps the SSE stream alive: the transport-level connection is restored
  // transparently when it drops (the server keeps the participant slot and
  // its state, see `participant_listen` in `server/parsec/components/editics.py`).
  // Note the events broadcast while disconnected are lost: the editics
  // protocol relies on OnlyOffice's own resynchronization logic.
  //
  // A transport reconnection alone does not re-auth the participant: the
  // server only restores it when the editor re-sends its `auth` event with
  // reconnection info (the `participantSessionId`/`lastOtherSaveTime` of
  // the first handshake, see the `reconnect` translation in
  // `collaborative_protocol.js`). Hence each transport drop/reopen is
  // signaled to the editor (`notifyEditorOfTransportDrop`/
  // `notifyEditorOfTransportReopen` below), which then replays the very
  // reconnection flow it runs against the real OnlyOffice server: the
  // editor switches to its "reconnect" state (buffering what it was doing,
  // e.g. flagging an interrupted save for a re-send), re-sends `auth`, and
  // resumes once the `auth` reply arrives on the reconnected transport.
  private async sseLoop(onFirstOpen: () => void, signal: AbortSignal): Promise<void> {
    let first = true;
    while (!signal.aborted && !this.closed) {
      const controller = new AbortController();
      const onAbort = (): void => controller.abort();
      signal.addEventListener('abort', onAbort, { once: true });
      let streamEstablished = false;
      try {
        const rep = await this.editicsFetch(this.listenUrl, {
          headers: { Accept: 'text/event-stream' },
          signal: controller.signal,
        });
        if (!rep.ok) {
          if (rep.status === TRANSIENT_HTTP_STATUS) {
            // The server is temporarily unavailable: an expected condition
            // the loop recovers from once it is back, hence the info level.
            logInfo('The editics server is temporarily unavailable, retrying the SSE connection');
          } else {
            // Cannot happen: `editicsFetch` already turned every other non-ok
            // status into a fatal error (except the caller-interpreted ones,
            // which the listen route never answers). Kept for forensics.
            logError(`The editics server refused the SSE connection: HTTP ${rep.status}`);
          }
        } else {
          this.setSseStreamEstablished(true);
          if (first) {
            first = false;
            logInfo('SSE stream opened');
            onFirstOpen();
          } else {
            logInfo('SSE stream re-opened after a drop');
            this.notifyEditorOfTransportReopen();
          }
          streamEstablished = true;
          await this.consumeSseStream(rep, controller.signal);
        }
      } catch (e: unknown) {
        if (!controller.signal.aborted) {
          logError('SSE stream error', e);
        }
      } finally {
        signal.removeEventListener('abort', onAbort);
        if (streamEstablished) {
          this.setSseStreamEstablished(false);
        }
        if (streamEstablished && !signal.aborted && !this.closed) {
          this.notifyEditorOfTransportDrop();
        }
      }
      if (signal.aborted || this.closed) {
        return;
      }
      await new Promise((resolve) => setTimeout(resolve, SSE_RECONNECT_DELAY_MS));
    }
  }

  // Resolves once the SSE stream is established, or right away when it
  // already is. Also resolves when the stream drops or the session closes:
  // the callers re-check the session state then (they only use it to pace
  // their retries, see `editicsFetchRetryingTransient`).
  private async waitForSseStream(): Promise<void> {
    if (this.sseStreamEstablished) {
      return;
    }
    await new Promise<void>((resolve) => {
      this.sseStreamWaiters.push(resolve);
    });
  }

  // Signals a SSE stream state change to the requests waiting on it.
  private setSseStreamEstablished(established: boolean): void {
    this.sseStreamEstablished = established;
    const waiters = this.sseStreamWaiters;
    this.sseStreamWaiters = [];
    for (const waiter of waiters) {
      waiter();
    }
  }

  // --- Transport drop/reopen signaling towards the editor -----------------
  //
  // The fork's editor expects its "socketio" transport to drive its
  // reconnection flow (see `_initSocksJs`/`_onServerOpen`/`_onServerClose` in
  // `sdkjs/common/docscoapi.js`): the transport calls `socketio.onopen` when
  // the connection is (re)established and `_onServerClose(false)` when it
  // dies without a close frame. Our SSE loop *is* the transport, so it does
  // the driving here, reaching the editor's co-authoring protocol handler
  // through its api (`api.CoAuthoringApi._CoAuthoringApi`, the
  // `CDocsCoApi`/`DocsCoApi` pair).

  // Returns the editor's co-authoring protocol handler, or undefined when the
  // transport state must not be signaled to it: either the editor hasn't
  // booted far enough to expose it (the signaling is best-effort, the
  // reconnection then just doesn't happen and the user retries), or it has
  // deliberately closed the co-authoring session (e.g. after a `drop`/`error`
  // event, like the "document modified" restore refusal) — reconnecting the
  // transport must not resurrect it.
  private editorDocsCoApi(): EditorCoAuthoringApi['_CoAuthoringApi'] | undefined {
    const api = this.editor.getApi() as (OO.OOApi & { CoAuthoringApi?: EditorCoAuthoringApi }) | null;
    const docsCoApi = api?.CoAuthoringApi?._CoAuthoringApi;
    if (docsCoApi === undefined || typeof docsCoApi._onServerClose !== 'function' || typeof docsCoApi.socketio?.onopen !== 'function') {
      logError('Cannot reach the editor co-authoring handler to signal the transport state');
      return undefined;
    }
    if (docsCoApi.isCloseCoAuthoring === true) {
      return undefined;
    }
    return docsCoApi;
  }

  // The transport died without a close frame: the editor switches to its
  // "reconnect" state, notably buffering the events it emits from now on
  // (nothing is sent into the void) and flagging an interrupted save for a
  // re-send after the re-auth.
  private notifyEditorOfTransportDrop(): void {
    logInfo('Editor notified of the editics transport drop');
    this.editorDocsCoApi()?._onServerClose?.(false);
  }

  // The transport is back: the editor re-runs its "first connect" flow,
  // which re-sends the `auth` event (carrying reconnection info once the
  // first handshake completed) and resumes (flushing what it buffered while
  // disconnected) when the `auth` reply arrives.
  private notifyEditorOfTransportReopen(): void {
    logInfo('Editor notified of the editics transport reopen');
    this.editorDocsCoApi()?.socketio?.onopen?.();
  }

  // Parses the SSE wire format (`data: <payload>\n\n`, see the SSE spec):
  // only the `data` fields are used here, the (keepalive) comments and the
  // other fields are ignored.
  private async consumeSseStream(rep: Response, signal: AbortSignal): Promise<void> {
    if (rep.body === null) {
      return;
    }
    const reader = rep.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    const handleEvent = (data: string): void => {
      if (data.length === 0) {
        return;
      }
      let event: EditicsServerEvent | undefined;
      try {
        // Trust the server instead of doing a full type parsing here: the
        // translator itself rejects the unknown types and malformed payloads.
        event = JSON.parse(data) as EditicsServerEvent;
      } catch (e) {
        logError('Received a non-JSON server event', e);
        return;
      }
      this.onServerEvent(event);
    };
    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done) {
          break;
        }
        buffer += decoder.decode(value, { stream: true });
        for (;;) {
          const separator = buffer.indexOf('\n\n');
          if (separator === -1) {
            break;
          }
          const rawEvent = buffer.slice(0, separator);
          buffer = buffer.slice(separator + 2);
          const data = rawEvent
            .split('\n')
            .filter((line) => line.startsWith('data:'))
            .map((line) => line.slice(5).trimStart())
            .join('\n');
          handleEvent(data);
        }
      }
    } finally {
      reader.releaseLock();
      if (!signal.aborted) {
        // The stream ended on its own (e.g. the server dropped the
        // connection): the loop will reopen it. This is an expected
        // condition (recovered from in a couple of seconds), so it is logged
        // at the info level: the loop is about to reconnect.
        logInfo('SSE stream ended, reconnecting');
      }
    }
  }

  // Notify the server we are leaving the session (best-effort: the page is
  // going away, so the request may not complete) and close the SSE stream.
  close(): void {
    if (this.closed) {
      return;
    }
    this.closed = true;
    // Don't wait for the pending sends: `close` must not be held back by them
    // (the editor may still flush its `saveChanges` while we leave).
    // The delivery is tracked so the orderly close (see `waitForClose`) can
    // wait for the leave to be actually sent before the host page goes away.
    this.closeSend = this.postClientEvent({ type: 'close' }, { keepalive: true }).catch((e: unknown) => {
      // Best-effort: the server also cleans up when it notices the SSE
      // stream disconnection.
      console.log(`[editics-collaborative] Failed to notify the server of the leave: ${String(e)}`);
    });
    this.sseAbort?.abort();
    this.sseAbort = undefined;
    // Release the requests waiting for the SSE stream to be (re)established
    // (see `editicsFetchRetryingTransient`): it will never be established
    // again, they abandon their request when they notice the closed session.
    this.setSseStreamEstablished(false);
  }

  // Resolves once the `close` client event has been sent to the editics server
  // (i.e. its request has been initiated, `keepalive` then carries it through
  // the host page teardown): used by the orderly session close (see the
  // `oo-rpc-close-session` message), so the parent tears the host page down
  // only after the leave has been notified.
  async waitForClose(): Promise<void> {
    await this.closeSend;
  }

  // --- Parent requests ---------------------------------------------

  // Ask the parent to resolve a participant's device ID into a display name
  // (the parent is the only side with access to libparsec): resolves
  // `undefined` when the parent doesn't know (or fail to answer in time),
  // making the translator fall back on a placeholder name.
  private async resolveParticipantName(deviceId: DeviceID): Promise<string | undefined> {
    const reply = await rpcToParent<EditicsRpcParticipantNameReply>(
      { command: 'oo-rpc-get-participant-name', deviceId: deviceId },
      {
        timeoutMs: RESOLVE_NAME_TIMEOUT_MS,
        timeoutMessage: 'The parent did not answer the participant name request in time',
      },
    ).catch(() => undefined);
    return reply?.participantName;
  }

  // --- Authentication token ---------------------------------------------

  // Returns the authentication token for the editics server routes,
  // refreshing it first when the cached one is missing or not fresh enough
  // (see `TOKEN_MAX_AGE_MS`). `force` refreshes the token no matter what
  // (used on the server's `498 TokenExpired`, see `editicsFetch`).
  private async getAuthToken(force = false): Promise<EditicsToken> {
    const cached = this.token;
    if (!force && cached !== undefined && Date.now() - cached.generatedAtMs < TOKEN_MAX_AGE_MS) {
      return cached;
    }
    // Reuse the request in flight if any (e.g. the freshness refresh of a
    // send racing the SSE reconnection's own refresh).
    if (this.tokenInFlight === undefined) {
      this.tokenInFlight = this.fetchTokenFromParent().finally(() => {
        this.tokenInFlight = undefined;
      });
    }
    return await this.tokenInFlight;
  }

  // Asks the parent to generate a fresh authentication token (see
  // `oo-rpc-generate-auth-token`): only it has access to libparsec, hence the device's
  // signing key. The received token is checked against the session routes it
  // is about to authenticate (the scope is part of the token, see
  // `AuthenticatedToken` in `server/parsec/components/auth.py`): the server
  // answers `401 MissingAuthenticationInfo` to a token not scoped to its
  // realm/document, which would otherwise loop below (the SSE reconnect)
  // without any explanation.
  private async fetchTokenFromParent(): Promise<EditicsToken> {
    const reply = await rpcToParent<EditicsRpcTokenReply>(
      { command: 'oo-rpc-generate-auth-token' },
      {
        timeoutMs: TOKEN_REQUEST_TIMEOUT_MS,
        timeoutMessage: 'The parent did not answer the token request in time',
      },
    );
    const token = reply.token;
    if (token === undefined) {
      throw new Error(`The parent failed to generate the editics token${reply.error ? `: ${reply.error}` : ''}`);
    }
    // Token format (see `editics_generate_auth_token` in libparsec):
    // `PARSEC-SIGN-ED25519.<device_id_hex>.<timestamp>.editics/
    // <realm_id_hex>.<document_id_hex>.<signature>`
    const scope = token.split('.')[3] ?? '';
    const expectedScope = `editics/${this.collaborativeOptions.realmId}/${this.collaborativeOptions.documentId}`;
    if (scope !== expectedScope) {
      throw new Error(`The editics token is not scoped to this document (expected '${expectedScope}', got '${scope}')`);
    }
    const fresh: EditicsToken = { value: token, generatedAtMs: Date.now() };
    this.token = fresh;
    return fresh;
  }

  // Performs an HTTP request to the editics server, authenticated with the
  // token from the parent. The failures that cannot recover are reported and
  // the session torn down (see `fatalSessionError`):
  // - a token that cannot be obtained (the parent is stuck or the generation
  //   failed: no request can ever be sent);
  // - a `498 TokenExpired` on top of a token that was already refreshed
  //   because of a `498`: the client and server clocks are drifted apart more
  //   than the ballpark tolerates, so no token will ever be accepted;
  // - any other non-ok status, whether it is a documented refusal that will
  //   never recover no matter how much we retry (401/403: the token is
  //   missing/malformed/not scoped to this session; 422: the editics protocol
  //   spoken by this client is not supported by the server; 460-465: the
  //   organization/user/realm state forbids us; 480-484: a protocol
  //   violation from a buggy client) or an unexpected status the editics
  //   protocol does not define at all (see `EditicsHttpStatus` in
  //   `server/parsec/asgi/editics.py`), e.g. a 500 from a request crashing
  //   the server (say, it is out of memory) or a 404 from a misconfigured
  //   reverse proxy: retrying the same request would just fail the same way,
  //   and the user would be left with an editor stuck on a loading screen
  //   forever, so the error is surfaced instead.
  // A single `498 TokenExpired` is not fatal though: the (aged) token is
  // refreshed once and the request retried (see `getAuthToken`).
  // A `503 ServiceUnavailable` is not fatal either (see
  //   `TRANSIENT_HTTP_STATUS`): the session stays up and the request is
  //   retried from time to time (see `editicsFetchRetryingTransient`). The
  //   only non-ok statuses returned to the caller are that one and the ones
  //   the callers interpret themselves (see `CALLER_INTERPRETED_HTTP_STATUSES`).
  private async editicsFetch(url: string, init: RequestInit = {}): Promise<Response> {
    const doFetch = async (token: EditicsToken): Promise<Response> => {
      return await fetch(url, {
        ...init,
        headers: {
          ...init.headers,
          Authorization: `Bearer ${token.value}`,
          'Api-Version': EDITICS_API_VERSION,
        },
      });
    };
    const fail = (details: string, kind: EditicsErrorKind = 'generic'): EditicsSessionFatalError => this.fatalSessionError(details, kind);

    const token = await this.getAuthToken().catch((e: unknown) => {
      throw fail(`Cannot obtain the authentication token for the editics session: ${String(e)}`);
    });
    let rep = await doFetch(token);
    if (rep.status === 498) {
      logError('The editics server rejected the authentication token as expired, refreshing it and retrying');
      const freshToken = await this.getAuthToken(true).catch((e: unknown) => {
        throw fail(`Cannot refresh the authentication token for the editics session: ${String(e)}`);
      });
      rep = await doFetch(freshToken);
    }
    if (rep.status === 498) {
      throw fail('The editics server rejected the authentication token and its fresh replacement as expired');
    }
    if (rep.status === UNSUPPORTED_API_VERSION_HTTP_STATUS) {
      // Carry along the versions the server does support (the
      // `Supported-Api-Versions` response header, see `_editics_auth_or_abort`
      // in `server/parsec/asgi/editics.py`) so the exact cause is not lost.
      const supported = rep.headers.get('Supported-Api-Versions') ?? 'unknown';
      throw fail(
        `The editics server refused the session: HTTP 422, the editics API version of this client (${EDITICS_API_VERSION})` +
          ` is not supported by the server, it supports: ${supported}`,
        'incompatible-server-version',
      );
    }
    if (!rep.ok && rep.status !== TRANSIENT_HTTP_STATUS && !CALLER_INTERPRETED_HTTP_STATUSES.has(rep.status)) {
      // Carry along the server's own description of the refusal (e.g. `Missing
      // authentication info`, see `EDITICS_HTTP_STATUS_DETAILS` in
      // `server/parsec/asgi/editics.py`) so the exact cause is not lost.
      const detail = await rep.text().catch(() => '');
      throw fail(`The editics server refused the session: HTTP ${rep.status} ${detail}`.trimEnd());
    }
    return rep;
  }

  // Performs a session request, retrying it from time to time while the
  // server answers 503, i.e. temporarily unavailable (see
  // `TRANSIENT_HTTP_STATUS`): the session is expected to recover, so the
  // failure is not surfaced to the user, the request simply goes through
  // once the server is back. The retry waits for the SSE stream to be
  // established (or for the retry delay to elapse when it already is): the
  // server pushes some replies on it (e.g. the `auth` handshake), so
  // retrying while it is down would have them lost even though the request
  // itself eventually succeeds (note a 503 is a definitive refusal: the
  // server did not process the request, so the retry cannot double-deliver
  // it, unlike a retry on a network error).
  // Resolves `undefined` when the session was closed while waiting: the
  // caller must then abandon the flow instead of interpreting anything.
  private async editicsFetchRetryingTransient(url: string, init: RequestInit = {}, retryOnTransient = true): Promise<Response | undefined> {
    for (;;) {
      const rep = await this.editicsFetch(url, init);
      if (!retryOnTransient || rep.status !== TRANSIENT_HTTP_STATUS) {
        return rep;
      }
      logInfo('The editics server is temporarily unavailable, will retry the session request');
      await Promise.all([this.waitForSseStream(), new Promise((resolve) => setTimeout(resolve, TRANSIENT_RETRY_DELAY_MS))]);
      if (this.closed) {
        return undefined;
      }
    }
  }

  // The session cannot work and will never work again: the error is surfaced
  // to the user through the parent (only once: every subsequent session
  // request fails the same way) and the session torn down so nothing loops
  // retrying (e.g. the SSE reconnection on a refused authentication).
  private fatalSessionError(details: string, kind: EditicsErrorKind = 'generic'): EditicsSessionFatalError {
    if (!this.fatalErrorReported && !this.closed) {
      this.fatalErrorReported = true;
      postToParent({ command: 'oo-event-error', details, kind });
    }
    this.close();
    return new EditicsSessionFatalError(details);
  }

  // --- Crypto requests towards the parent ---------------------------------

  // Ask the parent to seal the payloads of a batch with the workspace's
  // latest realm key (the parent is the only side with libparsec access):
  // the payloads travel as a single flat buffer (see `flattenBuffers`),
  // which is passed through as-is towards libparsec, and the ciphertexts
  // come back the same way, all sealed with a single key index (the session
  // participants need it to resolve the key on their side).
  private async requestParentEncrypt(
    flatCleartexts: Uint8Array,
    offsets: number[],
    timeoutMs: number,
  ): Promise<{ keyIndex: number; flatCiphertexts: Uint8Array; offsets: number[] }> {
    const reply = await rpcToParent<EditicsRpcEncryptBatchReply>(
      { command: 'oo-rpc-encrypt-batch', flatCleartexts, offsets },
      {
        transfer: transferBuffer(flatCleartexts),
        timeoutMs,
        timeoutMessage: 'The parent did not answer the encryption request in time',
      },
    );
    const keyIndex = reply.keyIndex;
    const flatCiphertexts = reply.flatCiphertexts;
    const ciphertextOffsets = reply.offsets;
    if (reply.error !== undefined || keyIndex === undefined || flatCiphertexts === undefined || ciphertextOffsets === undefined) {
      throw new Error(reply.error ?? 'The parent failed to encrypt the payloads');
    }
    return { keyIndex, flatCiphertexts, offsets: ciphertextOffsets };
  }

  // Ditto to open the payloads received from the session: they are all sealed
  // with the key at `keyIndex` (the batches are split by the caller when the
  // key index changes).
  private async requestParentDecrypt(
    keyIndex: number,
    flatCiphertexts: Uint8Array,
    offsets: number[],
    timeoutMs: number,
  ): Promise<{ flatCleartexts: Uint8Array; offsets: number[] }> {
    const reply = await rpcToParent<EditicsRpcDecryptBatchReply>(
      { command: 'oo-rpc-decrypt-batch', keyIndex, flatCiphertexts, offsets },
      {
        transfer: transferBuffer(flatCiphertexts),
        timeoutMs,
        timeoutMessage: 'The parent did not answer the decryption request in time',
      },
    );
    const flatCleartexts = reply.flatCleartexts;
    const cleartextOffsets = reply.offsets;
    if (reply.error !== undefined || flatCleartexts === undefined || cleartextOffsets === undefined) {
      throw new Error(reply.error ?? 'The parent failed to decrypt the payloads');
    }
    return { flatCleartexts, offsets: cleartextOffsets };
  }

  // Drive the document load once the `auth` handshake completes (chained
  // from the `auth` handling in `onServerEvent`):
  // - the session already has a content → fetch it and load it (no x2t
  //   conversion at all);
  // - no content yet → run the local conversion; an editor then uploads its
  //   result (so the session always edits against a single canonical base)
  //   and loads it if the upload wins, while a viewer loads it and waits for
  //   the `parsecInitialContentUploaded` broadcast.
  private handleAuthReply(event: EditicsServerEventAuth): void {
    if (this.closed) {
      return;
    }
    if (event.initialContentUploaded === true && this.documentSource === 'local') {
      // The restore case: we display our own local conversion
      // but the session now has a content — we were disconnected when the
      // upload happened and missed the `parsecInitialContentUploaded`
      // broadcast. The whole host page reboots: fresh participant, fresh
      // auth → fetch → load.
      window.location.reload();
      return;
    }
    if (this.contentFlowStarted) {
      // The flow runs at most once per host page: a parked newcomer completing
      // its handshake receives a second `auth` server event, and a restored
      // connection re-replies too: the document is already on its way.
      return;
    }
    this.contentFlowStarted = true;
    void this.runContentFlow(event).catch((e: unknown) => {
      logError('Failed to load the session document', e);
      if (e instanceof EditicsSessionFatalError) {
        // Already reported by `fatalSessionError` (which also tore the session
        // down).
        return;
      }
      postToParent({ command: 'oo-event-error', details: String(e), kind: 'generic' });
    });
  }

  // Fetches the document's content from the parent (the only side with
  // workspace access) and runs its local x2t conversion (populating the media
  // maps/FS), returning the .bin + the extracted media files (the content flow
  // runs at most once, see `contentFlowStarted`).
  private async convertDocumentLocally(): Promise<{ bin: Uint8Array; medias: Array<[string, Uint8Array]> }> {
    const documentContent = await requestParentDocumentContent();
    const bin = await prepareDocumentContent(this.options, documentContent);
    return { bin, medias: getCollectedMediaFiles() };
  }

  private async runContentFlow(authEvent: EditicsServerEventAuth): Promise<void> {
    if (authEvent.initialContentUploaded === true) {
      await this.fetchSessionContent();
      return;
    }

    // The session has no content yet: run our own x2t conversion.
    const { bin, medias } = await this.convertDocumentLocally();
    if (this.options.mode === 'edit') {
      // Upload the conversion *before* loading it into the editor: the server
      // refuses document modifications while the session has no initial
      // content, and the editor cannot produce changes before
      // `loadBinary` anyway.
      this.pendingLocalContent = { bin, medias };
      const { keyIndex, parts } = await this.encryptOriginalContent(bin, medias);
      await this.uploadSessionContent(keyIndex, parts);
    } else {
      // Viewer: load our conversion and wait for the
      // `parsecInitialContentUploaded` broadcast (the whole host page
      // reloads when it arrives).
      this.documentSource = 'local';
      await loadDocument(this.editor, bin, medias);
    }
  }

  // Uploads our local conversion as the session's initial content (see the
  // bundle wire format in `server/parsec/asgi/editics.py`): one part per
  // encrypted file — part 0 the document `.bin`, then the media files — so
  // a fetcher can start loading the document before its media parts arrive.
  // The first upload wins, a concurrent one is rejected with `486
  // InitialContentAlreadyUploaded` in which case the winner's content is
  // fetched instead.
  private async uploadSessionContent(keyIndex: number, parts: Uint8Array[]): Promise<void> {
    let total = 4;
    for (const part of parts) {
      total += 4 + part.byteLength;
    }
    const body = new Uint8Array(total);
    const view = new DataView(body.buffer);
    let offset = 0;
    view.setUint32(offset, keyIndex);
    offset += 4;
    for (const part of parts) {
      view.setUint32(offset, part.byteLength);
      offset += 4;
      body.set(part, offset);
      offset += part.byteLength;
    }

    let rep: Response | undefined;
    try {
      rep = await this.editicsFetchRetryingTransient(this.initialContentUrl, {
        method: 'POST',
        headers: {
          'Content-Type': INITIAL_CONTENT_MEDIA_TYPE,
        },
        body,
      });
    } catch (e) {
      // The session-fatal errors are already reported (see
      // `fatalSessionError`), don't swallow them into a generic one.
      if (e instanceof EditicsSessionFatalError) {
        throw e;
      }
      throw new Error(`Failed to upload the initial content: ${String(e)}`);
    }
    if (rep === undefined || this.closed) {
      // The session was closed while waiting for the server to be available
      // again (e.g. the user gave up on the loading): the flow is abandoned,
      // the page is going away.
      return;
    }
    if (rep.status === 204) {
      // We won the first-upload-wins race: our local conversion *is* the
      // session's content.
      const local = this.pendingLocalContent;
      this.pendingLocalContent = undefined;
      if (local !== undefined) {
        this.documentSource = 'server';
        // Our own conversion just populated the x2t virtual filesystem and
        // the media maps (see `convertToNativeFormat`): no media to re-inject
        // (and no x2t module to load), the .bin can be handed to the editor
        // as-is.
        this.editor.loadBinary(local.bin);
      }
      return;
    }
    // A concurrent upload won (486): abandon ours and fetch the winner's.
    this.pendingLocalContent = undefined;
    if (rep.status !== 486) {
      throw new Error(`The editics server rejected the initial content upload: HTTP ${rep.status}`);
    }
    await this.fetchSessionContent();
  }

  // Fetches the session's initial content: the bundle is unwrapped, the
  // parts are decrypted by the parent (the only side with libparsec access)
  // and loaded into the editor.
  private async fetchSessionContent(): Promise<void> {
    let rep: Response | undefined;
    try {
      rep = await this.editicsFetchRetryingTransient(this.initialContentUrl);
    } catch (e) {
      // The session-fatal errors are already reported (see
      // `fatalSessionError`), don't swallow them into a generic one.
      if (e instanceof EditicsSessionFatalError) {
        throw e;
      }
      throw new Error(`Failed to fetch the initial content: ${String(e)}`);
    }
    if (rep === undefined || this.closed) {
      // The session was closed while waiting for the server to be available
      // again (e.g. the user gave up on the loading): the flow is abandoned,
      // the page is going away.
      return;
    }
    if (rep.status === 485) {
      // `InitialContentMissing`: unexpected (we only fetch after an auth
      // saying the content is uploaded), but the session may have been
      // restarted server-side: the user retries with a fresh page.
      throw new Error('The session has no initial content yet');
    }
    if (!rep.ok) {
      throw new Error(`The editics server rejected the initial content fetch: HTTP ${rep.status}`);
    }
    const bundle = new Uint8Array(await rep.arrayBuffer());
    if (bundle.byteLength < 8) {
      throw new Error('Truncated initial content bundle');
    }
    const view = new DataView(bundle.buffer, bundle.byteOffset, bundle.byteLength);
    const keyIndex = view.getUint32(0);
    // One part per encrypted file (see `uploadSessionContent`): part 0 is
    // the document `.bin`, the following ones the media files.
    const parts: Uint8Array[] = [];
    let offset = 4;
    while (offset < bundle.byteLength) {
      if (offset + 4 > bundle.byteLength) {
        throw new Error('Truncated initial content bundle part header');
      }
      const partSize = view.getUint32(offset);
      offset += 4;
      if (offset + partSize > bundle.byteLength) {
        throw new Error('Truncated initial content bundle part');
      }
      // A view over the bundle is enough: `decryptOriginalContent` flattens
      // the parts (i.e. copies them) right away, so the views don't outlive
      // the bundle.
      parts.push(bundle.subarray(offset, offset + partSize));
      offset += partSize;
    }
    if (parts.length === 0) {
      throw new Error('The initial content bundle has no part');
    }
    const { bin, medias } = await this.decryptOriginalContent(keyIndex, parts);
    this.documentSource = 'server';
    await loadDocument(this.editor, bin, medias);
  }

  // Seals the initial content files with the workspace key (the parent is
  // the only side with libparsec access): one encrypted part per file, part 0
  // being the document `.bin` (see the bundle wire format in
  // `server/parsec/asgi/editics.py`). Like the session payloads, the parts
  // travel as a single flat buffer and are sealed as a single batch.
  private async encryptOriginalContent(
    bin: Uint8Array,
    medias: Array<[string, Uint8Array]>,
  ): Promise<{ keyIndex: number; parts: Uint8Array[] }> {
    const cleartexts = [bin, ...medias.map(([name, content]) => frameMedia(name, content))];
    const { flat, offsets } = flattenBuffers(cleartexts);
    const encrypted = await this.requestParentEncrypt(flat, offsets, CONTENT_CRYPTO_TIMEOUT_MS);
    return { keyIndex: encrypted.keyIndex, parts: unflattenBuffers(encrypted.flatCiphertexts, encrypted.offsets) };
  }

  // Ditto to open the content parts fetched from the session: part 0 is the
  // decrypted `.bin`, the following parts the framed media files.
  private async decryptOriginalContent(
    keyIndex: number,
    parts: Uint8Array[],
  ): Promise<{ bin: Uint8Array; medias: Array<[string, Uint8Array]> }> {
    const { flat, offsets } = flattenBuffers(parts);
    const decrypted = await this.requestParentDecrypt(keyIndex, flat, offsets, CONTENT_CRYPTO_TIMEOUT_MS);
    const cleartexts = unflattenBuffers(decrypted.flatCleartexts, decrypted.offsets);
    const medias: Array<[string, Uint8Array]> = [];
    for (const cleartext of cleartexts.slice(1)) {
      medias.push(unFrameMedia(cleartext));
    }
    return { bin: cleartexts[0], medias };
  }

  // --- Editics session HTTP requests ----------------------------------------

  private get sessionBasePath(): string {
    const { serverUrl, organizationId, realmId: workspaceId, documentId: vlobId } = this.collaborativeOptions;
    // Safe check: the server URL comes from the server configuration (as an
    // http URL, see `ParsecAddr::to_http_url`), and hence may carry a trailing `/`
    // (e.g. `https://editics.app.parsec.cloud/`).
    const bareServerUrl = serverUrl.replace(/\/+$/, '');
    return `${bareServerUrl}/authenticated/${encodeURIComponent(organizationId)}/editics/${workspaceId}/${vlobId}`;
  }

  private get listenUrl(): string {
    return `${this.sessionBasePath}/listen?psid=${this.participantId}`;
  }

  private get sendUrl(): string {
    return `${this.sessionBasePath}/send?psid=${this.participantId}`;
  }

  private get initialContentUrl(): string {
    return `${this.sessionBasePath}/initial_content?psid=${this.participantId}`;
  }

  // Sends an editics client event to the server. The reply (a single server
  // event addressed to us, or 204 no content) is processed like an SSE event.
  // Exception: the `auth` handshake is never completed by an HTTP reply, the
  // server pushes the `auth` event on the SSE stream instead (see
  // `onServerEvent`).
  private async postClientEvent(event: EditicsClientEvent, opts: { keepalive?: boolean } = {}): Promise<void> {
    let rep: Response | undefined;
    try {
      rep = await this.editicsFetchRetryingTransient(
        this.sendUrl,
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
          },
          body: JSON.stringify(event),
          keepalive: opts.keepalive === true,
        },
        // The keepalive request (the leave notification when the page goes
        // away) cannot retry: the page will not be there to send it.
        opts.keepalive !== true,
      );
    } catch (e) {
      logError(`Failed to send the '${event.type}' event to the editics server`, e);
      throw e;
    }
    if (rep === undefined) {
      // The session was closed while waiting for the server to be available
      // again (e.g. the page is being torn down): the event is abandoned.
      return;
    }
    if (!rep.ok) {
      logError(`The editics server rejected the '${event.type}' event: HTTP ${rep.status}`);
      return;
    }
    if (rep.status === 204) {
      return;
    }
    // Trust the server instead of doing a full type parsing here: the
    // translator itself rejects the unknown types and malformed payloads.
    this.onServerEvent((await rep.json()) as EditicsServerEvent);
  }

  // --- Server events handling ----------------------------------------------

  private onServerEvent(event: EditicsServerEvent): void {
    if (this.closed) {
      return;
    }
    switch (event.type) {
      case 'parsecInitialContentUploaded': {
        // The session's initial content just became available: only a viewer
        // should get this event (an editor must ensure the initial content has
        // been uploaded right after sending its `auth` client event).
        // The reload reboots the whole host page: fresh participant, fresh auth,
        // fetch and load the newly uploaded initial content.
        if (this.documentSource === 'local') {
          window.location.reload();
        }
        return;
      }
      case 'parsecAssignPersist': {
        // The server assigned us a persist. Handled in the deliveries chain (like the deliveries
        // below): the SSE stream is FIFO, so by the time this runs, the editor has applied every
        // event broadcast before the assignment, and our export covers at least the changes
        // [1..changesIndex] of the assignment.
        this.enqueueStep(() => this.handleAssignPersist(event));
        return;
      }
      case 'parsecPersisted': {
        // The completion broadcast of a persist: update the persisted bookkeeping in the delivery
        // order, so the comparison against the applied changes index is consistent.
        this.enqueueStep(() => this.handlePersisted(event));
        return;
      }
    }
    if (event.type === 'auth') {
      // See the NOTE above `sends` on the pre-handshake events: they are delivered to the editor as
      // soon as they arrive (it buffers and deduplicates them itself), so there is nothing to
      // hold/release here.
      //
      // The handshake carrying the session's initial-content state drives the
      // document load (fetch-or-convert-and-upload). The editor's `auth`
      // handshake timing is unchanged: the editor sends its `auth` during its
      // boot (before `loadBinary` is ever called), which is what makes the
      // upload-before-load invariant hold.
      // The server always pushes the `auth` reply (and the changes backlog
      // right before it) on the SSE stream: the events are received in order,
      // and the deliveries are chained (see `enqueueDelivery`), so the
      // backlog reaches the editor first (it buffers it and only applies it
      // when the `auth` completes its handshake). The handshake's own
      // bookkeeping (`lastPersistedTime`/`caughtUpTime`) is applied by the
      // delivery itself, in the same FIFO order.
      this.handleAuthReply(event);
      this.enqueueDelivery(event, appliedChangeTimeFromServerEvent(event));
      return;
    }
    this.enqueueDelivery(event, appliedChangeTimeFromServerEvent(event));
  }

  // The server events must be pushed to the editor in reception order, but
  // their translation is asynchronous (the decryption/name resolution
  // capabilities are async): the deliveries are chained so they cannot
  // overtake each other.
  // The catch-up and change bookkeeping (see `caughtUpTime`/`lastChangeTime`)
  // is advanced at the end of the step — once the editor has actually
  // applied the event, so a failed translation never advances it — in the
  // same order: the persist handling (see `handleAssignPersist`, chained
  // through `enqueueStep`) relies on this ordering.
  private enqueueDelivery(event: EditicsServerEvent, lastChangeTime?: EditicsTimestampMs): void {
    this.deliveries = this.deliveries
      .then(async () => {
        const result = await this.translator.cookServerEvent(event);
        if (!result.ok) {
          if (result.kind === 'unknown-event') {
            // Forward compatibility: the server may know events this client
            // does not (e.g. it runs a more recent version).
            logWarn(`Ignoring the unknown '${event.type}' server event`, result.error);
            return;
          }
          // A server event that cannot be translated cannot be applied: the
          // editor would silently miss session state (e.g. another
          // participant's change), so the session cannot go on as-is.
          logError(`Failed to translate the '${event.type}' server event`, result.error);
          this.fatalSessionError(`Failed to translate the '${event.type}' server event: ${result.error}`);
          return;
        }
        const oo = result.value;
        if (oo.type === 'auth' && oo.settings?.reconnection !== undefined) {
          // Adaptation for the CryptPad fork's editor: it expects engine.io/
          // socket.io and crashes on the reconnection settings when running
          // against a mock server (no socket.io object is ever created, see
          // the auth handler in `sdkjs/common/docscoapi.js`). The SSE transport
          // reconnection is handled by `sseLoop` itself anyway.
          // Note the editics protocol itself keeps the field (the real
          // OnlyOffice server sends it, see the record tests).
          delete oo.settings.reconnection;
        }
        this.editor.sendMessageToOO(oo);
        // The bookkeeping is advanced only now that the editor has actually
        // applied the event.
        if (event.type === 'auth') {
          // Learn how much of the session state the workspace file is known to cover (see the
          // `lastPersistedTime` field of the `auth` event in the editics protocol): the server's
          // values are monotonic across rounds, so `Math.max` only guards against a broadcast
          // racing this delivery.
          // The fresh-join backlog completed by this handshake covers every pre-join mutation
          // (truncations included), so our state reflects the session up to our connect time:
          // advance the catch-up tracking used by the persist assignment handling (see
          // `handleAssignPersist`). Note this is *not* a change: the connect time must not be
          // counted by the save state tracking (see `lastChangeTime`), as it is always posterior
          // to the session creation timestamp that initializes `lastPersistedTime`.
          this.lastPersistedTime = Math.max(this.lastPersistedTime, event.lastPersistedTime);
          this.caughtUpTime = Math.max(this.caughtUpTime, event.participantSessionTimeConnect);
        }
        if (lastChangeTime !== undefined) {
          this.caughtUpTime = Math.max(this.caughtUpTime, lastChangeTime);
          this.lastChangeTime = Math.max(this.lastChangeTime, lastChangeTime);
          if (!this.persistRoundInFlight) {
            // The session has changes not persisted in the workspace file yet
            // (typically another participant's changes, or our own once
            // flushed to the session): update the save state right away,
            // notably the editor's own save button (which would otherwise
            // only refresh on the next periodic sync).
            this.emitSaveState();
          }
        }
      })
      .catch((e: unknown) => logError('Failed to apply a server event', e));
  }

  // Chains a custom step in the deliveries order (see `enqueueDelivery`):
  // used by the persist handling, which must run after every event
  // broadcast before it has been applied by the editor.
  private enqueueStep(step: () => Promise<void>): void {
    this.deliveries = this.deliveries.then(step).catch((e: unknown) => logError('Failed to apply a server event', e));
  }

  // The server assigned us the responsibility of persisting the document into the workspace file
  // (see the `parsec*Persist*` events).
  private async handleAssignPersist(assignment: EditicsServerEventParsecAssignPersist): Promise<void> {
    if (this.closed) {
      return;
    }
    // The FIFO delivery order should guarantee we are caught up: check the assignment's
    // `lastChangeTime` against the timestamp of the last change we applied, instead of
    // persisting a stale document (a stale export would poison the workspace file, given
    // the Editics-originated manifests always win the merge by timestamp).
    if (this.caughtUpTime < assignment.lastChangeTime) {
      // Desynchronization with the editics session is not supposed to happen (the SSE stream is
      // FIFO): the session is in an unexpected state, so it is closed without reporting any outcome
      // to the server (it re-elects another editor when noticing the departure, see the editics
      // protocol).
      this.fatalSessionError(
        'Desynchronized with the editics session: the persist assignment covers the changes up to ' +
          `${assignment.lastChangeTime}, but the latest applied change is from ${this.caughtUpTime}`,
      );
      return;
    }
    if (!window.ooDocumentReady) {
      // The document is still loading (e.g. the `catchUp` persist assigned right after our `auth`,
      // before the content flow completed): hold the assignment and run it once ready, rather than
      // reporting `notReady` right away (the server would just re-elect on its next monitor cycle,
      // quite possibly picking us again while we are still not ready).
      logInfo('Holding the persist assignment until the document is ready');
      this.pendingPersistAssignment = assignment;
      return;
    }
    await this.runAssignedPersist(assignment);
  }

  // Runs an assigned persist: serialize the document, convert it back to the workspace file's
  // format, then ask the parent to persist it (the only side with libparsec access) and report the
  // outcome to the server. Only `success` and `notReady` outcomes are ever reported: `notReady`
  // means the parent cannot run the persist right now but the session is otherwise fine (e.g. the
  // local overwrite of the workspace file timed out), the server then re-assigns the round (see
  // the editics protocol). Any other failure means the session cannot go on as-is from this
  // participant — either the parent takes over (the workspace file has been deleted or has become
  // confined: it asks the user what to do and orders the session closed through
  // `oo-rpc-close-session` once done), or the session is in an unexpected state and is closed right
  // away. In both cases the server re-elects another editor when noticing the departure.
  private async runAssignedPersist(assignment: EditicsServerEventParsecAssignPersist): Promise<void> {
    if (this.closed) {
      return;
    }
    this.persistRoundInFlight = true;
    this.postSaveState('saving');
    try {
      const wire = serializeDocument();
      if (wire === undefined) {
        throw new Error('could not serialize the document');
      }
      const documentContent = await convertFromNativeFormat(wire, this.options.documentName, this.options.documentExtension);
      const reply = await rpcToParent<EditicsRpcPersistReply>(
        {
          command: 'oo-rpc-persist',
          persistTime: assignment.persistTime,
          data: documentContent,
        },
        {
          timeoutMs: PERSIST_TIMEOUT_MS,
          timeoutMessage: 'The parent did not answer the persist request in time',
        },
      );
      if (reply === undefined || reply.success !== true) {
        if (reply?.notReady === true) {
          // The parent cannot run the persist right now but the session is otherwise fine (e.g.
          // the local overwrite of the workspace file timed out, see the `EntryIsBusy`
          // error of `workspaceEditicsPersistDocument`): report a `notReady` outcome so the
          // server re-assigns the round (possibly to another participant) on its next monitor
          // cycle, and carry on. The manual save waiting on this round (if any) keeps waiting:
          // it is resolved by the `parsecPersisted` broadcast of the eventual round (or times out
          // on its own side if no round ever completes).
          const details = reply.details ?? 'not ready';
          logInfo(`The persist was reported not ready: ${details}`);
          this.persistRoundInFlight = false;
          this.emitSaveState();
          await this.postClientEvent({
            type: 'parsecPersistOutcome',
            persistTime: assignment.persistTime,
            outcome: 'notReady',
            details,
          });
          return;
        }
        const details = reply?.details ?? 'unknown error';
        logError(`The persist failed: ${details}`);
        this.persistRoundInFlight = false;
        this.emitSaveState();
        this.notifyPersistSettled(false);
        if (reply?.handled !== true) {
          // Unexpected failure (offline, internal error...): report the error to the parent and
          // close the session, the server re-elects another editor when noticing the departure.
          this.fatalSessionError(`The persist failed: ${details}`);
        }
        // Otherwise the parent is handling the failure (the workspace file has been deleted or has
        // become confined): it orders the session closed through `oo-rpc-close-session` once the
        // user has been asked what to do, the session stays up until then (the document may have to
        // be exported for a last save).
        return;
      }
      // Note the assignment's `persistTime` (echoed here and in the `parsecPersisted`
      // broadcast, see `handlePersisted`) is what tells the participants how much of the
      // session state the persisted document covers: the workspace file contains at least
      // every change and history truncation with a timestamp smaller than it (see the
      // `parsecAssignPersist` event in the editics protocol).
      await this.postClientEvent({
        type: 'parsecPersistOutcome',
        persistTime: assignment.persistTime,
        outcome: 'success',
      });
      // Flush our own editor changes that have not been flushed into the session
      // yet (the export above already covers them): the save handshake `asc_Save`
      // -> `isSaveLock` -> `saveChanges` -> `unSaveLock`.
      this.flushEditorChanges();
      // Note the `parsecPersisted` broadcast (also delivered to us,
      // see `handlePersisted`) updates the persisted bookkeeping and
      // the save state.
    } catch (e: unknown) {
      logError('Failed to run the assigned persist', e);
      this.persistRoundInFlight = false;
      this.emitSaveState();
      this.notifyPersistSettled(false);
      // Unexpected failure: report the error to the parent and close the
      // session, the server re-elects another editor when noticing the
      // departure.
      this.fatalSessionError(`Failed to run the assigned persist: ${String(e)}`);
    }
  }

  // A persist completed: the broadcast identifies the completed round through its `persistTime`,
  // i.e. how much of the session state the workspace file is known to cover (the round's
  // assignment guaranteed the assignee was caught up and the SSE stream is FIFO, so the
  // export covers at least every change and history truncation with a smaller timestamp).
  private async handlePersisted(event: EditicsServerEventParsecPersisted): Promise<void> {
    if (this.closed) {
      return;
    }
    this.persistRoundInFlight = false;
    this.lastPersistedTime = Math.max(this.lastPersistedTime, event.persistTime);
    this.emitSaveState();
    // Resolve the parent-requested save waiting on this round (any broadcast resolves it: the
    // requested round has completed, and the save state above tells whether the workspace file is
    // still missing some of the session's changes).
    this.notifyPersistSettled(true);
  }
}

// The timestamp of the latest session change or history truncation reflected by a server
// event, in the server events delivery order (`undefined` when the event doesn't say).
// The `auth` handshake also advances the catch-up tracking to the participant's connect
// time (see `CollaborativeEditicsServer.caughtUpTime` for the rationale), although it
// mutates no change.
function appliedChangeTimeFromServerEvent(event: EditicsServerEvent): EditicsTimestampMs | undefined {
  switch (event.type) {
    case 'saveChanges':
      return event.time;
    case 'authChanges': {
      const lastRecord = event.changes.at(-1);
      return lastRecord !== undefined ? lastRecord.time : undefined;
    }
    case 'savePartChanges':
    case 'unSaveLock':
      // `null` on the `unSaveLock` cancellation reply (a cancelled save mutates nothing).
      return event.time ?? undefined;
    case 'auth':
      // Not a change: the connect time is advanced separately by the `auth` delivery (see
      // `enqueueDelivery`) for the persist assignment catch-up check (it covers every pre-join
      // mutation, truncations included), but must not be counted as an actual change by the save
      // state tracking: it is always posterior to the session creation timestamp that initializes
      // `lastPersistedTime`, so a freshly-joined fully-persisted session would otherwise
      // show up as unsaved.
      return undefined;
    default:
      return undefined;
  }
}

// --- CollaborativeMode ------------------------------------------------------

// The collaborative mode controller (see `EditicsModeController`): wraps the
// session (`CollaborativeEditicsServer` above) for the parent-driven save
// requests (the persist round is orchestrated by the editics server), and
// hooks the OnlyOffice editor's own save buttons to those same rounds.
export class CollaborativeMode implements EditicsModeController {
  private options: EditicsOpenOptions;
  private server: CollaborativeEditicsServer | undefined;
  // The manual save in flight (see `requestSave`): concurrent requests share it.
  private pendingSave: Promise<EditicsRpcSaveReply> | undefined;
  // Resolves `pendingSave` once the persist round settles (see
  // `CollaborativeEditicsServer.onPersistSettled`).
  private resolvePendingSave: ((reply: EditicsRpcSaveReply) => void) | undefined;

  constructor(options: EditicsOpenOptions) {
    this.options = options;
  }

  async createMockServer(editor: OO.DocEditor): Promise<OO.MockServer> {
    const server = new CollaborativeEditicsServer(editor, this.options);
    // Start the SSE stream before the editor boots (it takes several seconds
    // to load) so the stream is ready when the editor sends its `auth` event.
    await server.start();
    this.server = server;
    return server;
  }

  onDocumentReady(): void {
    const server = this.server;
    if (server === undefined) {
      return;
    }
    // Run any persist assignment held while the document was loading (see
    // `CollaborativeEditicsServer.handleAssignPersist`).
    server.onDocumentReady();
    if (this.options.mode !== 'edit') {
      // A viewer is never involved in the persist rounds (the server forbids
      // it to even request one): it has no save button and reports no save
      // state (see `CollaborativeEditicsServer.postSaveState`), nothing to
      // wire.
      return;
    }
    // The save state is driven by the persist rounds (see
    // `CollaborativeEditicsServer.emitSaveState`), but the editor's own
    // dirty state is still an input of it (its changes not yet flushed to
    // the session are not covered by the persist tracking): notify the
    // session when it changes.
    const api = getApi();
    if (api !== null && typeof api.attachEvent === 'function') {
      api.attachEvent('asc_onDocumentModifiedChanged', () => server.onEditorModifiedChanged());
    }
    // The editor's own save button recomputes its state on those events (see
    // `disableSaveButton` in the web-apps Main controllers), so re-assert ours
    // right after: the callbacks registered here run after the web-apps'
    // own (registered during the editor boot, well before the document is
    // ready), hence the persist state always wins (see
    // `editor_save_button.ts`).
    const isUnsaved = (): boolean => server.hasUnpersistedChanges() || isDocumentModified();
    const registerCallback = api === null ? undefined : (api as unknown as OOApiWithRegisterCallback).asc_registerCallback;
    if (typeof registerCallback === 'function') {
      registerCallback.call(api, 'asc_onDocumentModifiedChanged', () => syncEditorSaveButton(isUnsaved));
      registerCallback.call(api, 'asc_onDocumentCanSaveChanged', () => syncEditorSaveButton(isUnsaved));
    }
    // Clicking the editor's own save button must not only flush the local
    // changes to the session (the editor's own behavior, see `tryToSave` in
    // the web-apps Toolbar controller): it must also ask the editics server
    // for a persist round, like the parent's own save request does (see
    // `requestSave` below).
    startEditorSaveButtonSync(() => server.requestPersist({ flushEditor: false }), isUnsaved);
    // The user saves that do not go through the buttons (the Ctrl+S
    // shortcut, the File > Save menu item) call the editor api's `asc_Save`
    // directly: hook it so they request a persist round too, like the button
    // clicks above (without the hook the shortcut would only flush the local
    // changes into the session, leaving the workspace file unsaved).
    hookEditorUserSaves(
      (): boolean => server.isFlushingEditorChanges(),
      (): void => server.requestPersist({ flushEditor: false }),
    );
  }

  // Asks the editics server for a persist round: the server decides who
  // persists (so that the participants don't concurrently export redundant,
  // and manifest conflicting, versions of the document), and the round
  // completes through the `parsecPersisted` broadcast, which the session
  // turns into `onPersistSettled` (or the parent's own save request times
  // out on its side, since the server doesn't broadcast failures).
  // Concurrent requests share a single round.
  requestSave(): Promise<EditicsRpcSaveReply> {
    const server = this.server;
    if (this.options.mode !== 'edit' || server === undefined || (!isDocumentModified() && !server.hasUnpersistedChanges())) {
      // Nothing to persist (or a viewer, which must not request a persist:
      // the server forbids it).
      return Promise.resolve({ success: true });
    }
    if (this.pendingSave === undefined) {
      this.pendingSave = new Promise<EditicsRpcSaveReply>((resolve) => {
        this.resolvePendingSave = resolve;
      });
      const pending = this.pendingSave;
      // Clear the in-flight tracking once settled, so a later request starts
      // a new round instead of sharing the completed one.
      pending.finally(() => {
        if (this.pendingSave === pending) {
          this.pendingSave = undefined;
        }
      });
      server.onPersistSettled = (success: boolean): void => {
        server.onPersistSettled = undefined;
        this.settlePendingSave(success ? { success: true } : { success: false, error: 'the persist round failed' });
      };
      // The editor may still hold local changes not flushed to the session
      // yet: ask it to save (i.e. flush) as part of the request, the session
      // holds the request until the flush completes (see
      // `CollaborativeEditicsServer.requestPersist`).
      server.requestPersist({ flushEditor: true });
    }
    return this.pendingSave;
  }

  close(): void {
    // Stop the save button sync before the session goes away.
    stopEditorSaveButtonSync();
    this.server?.close();
  }

  waitForClose(): Promise<void> {
    return this.server !== undefined ? this.server.waitForClose() : Promise.resolve();
  }

  // Settles the ongoing manual save (if any, see `requestSave`).
  private settlePendingSave(reply: EditicsRpcSaveReply): void {
    const resolve = this.resolvePendingSave;
    this.resolvePendingSave = undefined;
    resolve?.(reply);
  }
}
