// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

import { DeviceID, VlobID } from '@/plugins/libparsec';

// Types of the postMessage protocol between the editics host page
// (`editics/index.html`, loaded in an iframe) and its parent window
// (`src/services/editics.ts`).
//
// Two kinds of messages travel between the host and the parent:
//
// - `oo-event-*`: fire-and-forget notifications, no reply is expected.
//
// - `oo-rpc-*`: a request which is answered through the MessagePort
//   transferred along with the message.
//   Each request below has a matching `EditicsRpc*Reply` interface describing
//   that payload, with its fields set on success and `error` otherwise.

export type EditicsDocumentTypes = 'word' | 'cell' | 'slide';
export type EditicsOpenModes = 'view' | 'edit';

export interface EditicsCollaborativeOptions {
  // Base URL of the Parsec server hosting the session (e.g. https://editics.app.parsec.cloud/).
  // As provided by the server configuration (through `ParsecAddr::to_http_url`),
  // the URL may carry a trailing `/`.
  serverUrl: string;
  organizationId: string;
  realmId: string;
  // Document ID is basically the vlob ID (it is named differently since the
  // server doesn't enforce the ID to be an actual vlob, which is useful to
  // start an editics session on a document before its initial outbound sync).
  documentId: VlobID;
}

export interface EditicsOpenOptions {
  documentName: string;
  // File extension of the document as stored in Parsec. The host converts
  // non-native formats to OnlyOffice's native format with x2t.
  // The content itself is fetched from the parent on demand (see
  // `oo-rpc-get-document-content`).
  documentExtension: string;
  documentType: EditicsDocumentTypes;
  authorLabel: string;
  authorId: DeviceID;
  mode: EditicsOpenModes;
  locale: string;
  theme: 'light' | 'dark';
  collaborative?: EditicsCollaborativeOptions;
  // Origin used by the parent to load the editics host page in its IFrame:
  // - `parsec-editics://-` on Electron (i.e. the app itself hosts the page)
  // - on web, the origin serving the editics pages: e.g.
  //   `https://editics.localhost:8080/` in dev mode (i.e. the Vite dev server),
  //   or `https://editics.parsec.cloud/` in release mode (i.e. the editics server
  //   hosting the document's collaborative session).
  editicsIframeOrigin: string;
}

// Replied to `oo-rpc-save` by the parent, and to `oo-rpc-request-save` by the
// host (the two save RPCs are distinct: the former actually persists a
// document in the workspace, the latter asks the host to run a full save).
export interface EditicsRpcSaveReply {
  success: boolean;
  error?: string;
}

// Replied to `oo-rpc-persist` by the parent, after the document has been persisted into the
// workspace file (and synchronized with the server).
// On failure:
// - `notReady` is set when the parent cannot run the persist right now but the session is
//   otherwise fine (e.g. the local overwrite of the workspace file timed out, see the
//   `EntryIsBusy` error of `workspaceEditicsPersistDocument`): the host reports a `notReady`
//   outcome to the editics server, which re-assigns the persist round (possibly to another
//   participant) on its next monitor cycle.
// - `handled` is set when the parent takes over: the workspace file has been
//   deleted or has become confined, so it asks the user what to do and orders
//   the session closed through `oo-rpc-close-session` once done.
// - Otherwise the persist failed for an unexpected reason (offline, internal
//   error...): the host reports the error to the parent and closes the session
//   itself.
// No `parsecPersistOutcome` editics client event is sent in any case: the editics server only
// expects `success`/`notReady` outcomes, any other failure means the assignee leaves the document
// session (see the editics protocol).
export interface EditicsRpcPersistReply {
  success: boolean;
  notReady?: boolean;
  handled?: boolean;
  details?: string;
}

export interface EditicsRpcImageReply {
  fileName?: string;
  data?: Uint8Array;
  error?: string;
}

export interface EditicsRpcDocumentContentReply {
  data?: Uint8Array;
  error?: string;
}

export interface EditicsRpcConvertToPdfReply {
  data?: Uint8Array;
  error?: string;
}

// Replied to `oo-rpc-export-document` by the host, with the document's
// current state converted back to the file's original office format.
export interface EditicsRpcExportDocumentReply {
  data?: Uint8Array;
  error?: string;
}

// Replied to `oo-rpc-close-session` by the host, once the editics server has
// been notified of the leave (`close` client event, collaborative mode only):
// the parent tears the host page down right after.
export interface EditicsRpcCloseSessionReply {
  closed: boolean;
}

export interface EditicsRpcParticipantNameReply {
  participantName?: string;
}

export interface EditicsRpcEncryptBatchReply {
  keyIndex?: number;
  flatCiphertexts?: Uint8Array;
  offsets?: number[];
  error?: string;
}

export interface EditicsRpcDecryptBatchReply {
  flatCleartexts?: Uint8Array;
  offsets?: number[];
  error?: string;
}

export interface EditicsRpcTokenReply {
  token?: string;
  error?: string;
}

// The kind of an error reported by the editics host frame through
// `oo-event-error`: `incompatible-server-version` when the editics server
// speaks a version of the editics protocol this client cannot communicate
// with (a major version bump, only a client/server update can fix it,
// see `EDITICS_API_VERSION`), `generic` for anything else.
export type EditicsErrorKind = 'generic' | 'incompatible-server-version';

export type EditicsHostToParentMessage =
  // The host IFrame is ready to receive messages from the parent
  | { command: 'oo-event-host-ready' }
  // The OnlyOffice editor is initialized and ready to load the document
  | { command: 'oo-event-app-ready' }
  // The OnlyOffice editor has finished to load the document
  | { command: 'oo-event-document-ready' }
  | { command: 'oo-event-error'; details: string; kind: EditicsErrorKind }
  // The editor's save state changed, so the parent can keep its save
  // indicator up to date. Both modes report the same lifecycle: 'unsaved'
  // when the document has changes that are not saved yet, 'saving' while a
  // save is in flight, 'saved' once everything is saved, 'error' when the
  // last save failed (the next change reports 'unsaved' again).
  // - Offline mode: the states come from the editor's own dirty state and
  //   its manual saves.
  // - Collaborative mode: the states are driven by the persist rounds
  //   instead (the editor's own dirty state is not a valid indicator there,
  //   as its changes are flushed to the session continuously).
  | { command: 'oo-event-save-state'; state: 'unsaved' | 'saving' | 'saved' | 'error' }
  // The user clicked on a "From URL" import button of the editor: this is not
  // supported, the parent should inform the user.
  | { command: 'oo-event-import-from-url-unavailable' }
  // The host serialized the document to OnlyOffice's native format and asks
  // the parent (the only side with libparsec access) to persist it in the
  // workspace.
  // Replied with `EditicsRpcSaveReply`.
  | { command: 'oo-rpc-save'; data: Uint8Array }
  // Collaborative mode only: the editics server assigned us a workspace persist
  // (`parsecAssignPersist` server event), the host converted the document back to its original
  // office format and asks the parent to persist it in the workspace (through the dedicated
  // libparsec method, marking the manifest with the `FileContentOrigin::Editics` origin). Replied
  // with `EditicsRpcPersistReply`.
  | { command: 'oo-rpc-persist'; persistTime: number; data: Uint8Array }
  // The user wants to insert an image into the document: the parent should display a file picker,
  // load the selected file and return its content. Replied with `EditicsRpcImageReply`.
  | { command: 'oo-rpc-insert-image' }
  // Replied with `EditicsRpcParticipantNameReply`.
  | { command: 'oo-rpc-get-participant-name'; deviceId: DeviceID }
  // Replied with `EditicsRpcEncryptBatchReply`.
  | { command: 'oo-rpc-encrypt-batch'; flatCleartexts: Uint8Array; offsets: number[] }
  // Replied with `EditicsRpcDecryptBatchReply`.
  | { command: 'oo-rpc-decrypt-batch'; keyIndex: number; flatCiphertexts: Uint8Array; offsets: number[] }
  // Replied with `EditicsRpcTokenReply`.
  | { command: 'oo-rpc-generate-auth-token' }
  // Replied with `EditicsRpcDocumentContentReply`.
  | { command: 'oo-rpc-get-document-content' };

export type EditicsParentToHostMessage =
  // The host page asked for its document (see `oo-event-host-ready`), the
  // parent opens it.
  | { command: 'oo-event-open'; options: EditicsOpenOptions }
  // The app theme changed while the editor is open.
  | { command: 'oo-event-set-theme'; theme: EditicsOpenOptions['theme'] }
  // The parent asks the host to run a full save of the document (serialize
  // it, persist it through `oo-rpc-save`, then run the editor's save
  // handshake): this is what the parent's save button does.
  // Replied with `EditicsRpcSaveReply`.
  | { command: 'oo-rpc-request-save' }
  // The parent asks the host to export the document's current state (saved
  // or not) to PDF.
  // Replied with `EditicsRpcConvertToPdfReply`.
  | { command: 'oo-rpc-convert-to-pdf' }
  // The parent asks for the document's current state, converted back to the
  // file's original office format (e.g. to save it to a new workspace location
  // after the original file has been deleted).
  // Replied with `EditicsRpcExportDocumentReply`.
  | { command: 'oo-rpc-export-document' }
  // The parent decided the session must end (e.g. the workspace file has
  // been deleted or has become confined): the host notifies the editics server
  // of the leave (collaborative mode only) and replies, after what the parent
  // navigates away and tears the host page down.
  // Replied with `EditicsRpcCloseSessionReply`.
  | { command: 'oo-rpc-close-session' };
