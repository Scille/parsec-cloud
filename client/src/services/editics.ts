// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

import { FileContentType } from '@/common/fileTypes';
import ImageSelectionModal from '@/components/files/explorer/ImageSelectionModal.vue';
import {
  closeFile,
  DeviceID,
  editicsDecryptBatch,
  editicsEncryptBatch,
  editicsGenerateAuthToken,
  editicsPersistDocument,
  EditicsPersistDocumentOutcome,
  EntryID,
  getUserInfoFromDeviceID,
  isElectron,
  openFileById,
  WorkspaceEditicsPersistDocumentErrorTag,
  WorkspaceHandle,
  writeFile,
} from '@/parsec';
import { Env } from '@/services/environment';
import { SaveState } from '@/views/files/handler/types';
import type {
  EditicsDocumentTypes,
  EditicsErrorKind,
  EditicsHostToParentMessage,
  EditicsOpenOptions,
  EditicsParentToHostMessage,
  EditicsRpcCloseSessionReply,
  EditicsRpcConvertToPdfReply,
  EditicsRpcDecryptBatchReply,
  EditicsRpcDocumentContentReply,
  EditicsRpcEncryptBatchReply,
  EditicsRpcExportDocumentReply,
  EditicsRpcImageReply,
  EditicsRpcParticipantNameReply,
  EditicsRpcPersistReply,
  EditicsRpcSaveReply,
  EditicsRpcTokenReply,
} from '@editics_parent_host_api';
import { modalController } from '@ionic/vue';
import { DateTime } from 'luxon';
import { MsModalResult } from 'megashark-lib';

// Determines the origin from which the editics host page (i.e. the IFrame
// running the editor) must be loaded, given the editics server hosting the
// document's session (as provided by the server configuration through
// `WorkspaceEditicsPreparedDocumentSession.editicsServerUrl`, `null` meaning
// no editics server is available):
// - Electron: the app itself hosts the editics pages, so the editics server is
//   not needed (and in particular the offline mode works out of the box).
// - Web dev mode: the Vite dev server hosts the editics pages (the editics
//   server hosting the collaborative session is not even guaranteed to be
//   serving web pages). This is fine given those pages have no
//   Content-Security-Policy, and the testbed server hosting the collaborative
//   session accepts requests from any origin.
//   The testing mode (e.g. the e2e tests, see `window.isTesting`) is served by
//   the very same Vite dev server, hence it also uses the dev origin: only
//   `window.isDev()` cannot be relied upon there, given it is overwritten by
//   the web native API mock once the page is initialized (see `pageIsInitialized`
//   in `main.ts`).
// - Web release mode: the editics server hosts the editics pages (both in
//   collaborative and offline mode). This is required given those pages are
//   served with a Content-Security-Policy only allowing network access to
//   their own origin, and the server providing them must be the one hosting
//   the collaborative session anyway.
//
// Returns `undefined` when editics cannot be used at all: the editics pages
// cannot be fetched without an editics server in web release mode, not even
// for the offline mode.
export function getEditicsIframeOrigin(editicsServerUrl: string | null): string | undefined {
  // Page is served on a different origin for security reasons.
  // Use this origin to filter the messages we get.
  if (isElectron()) {
    // Using a custom scheme for Electron as it does count as a different origin
    // and provides a good isolation automatically.
    return 'parsec-editics://-';
  } else if (import.meta.env.DEV) {
    // Web dev mode (i.e. app served by the Vite dev server)
    // Note `window.isDev()` is not used here: it is only set when a testbed server
    // is configured, while the Vite dev server serves the editics pages regardless.
    if (window.location.host.startsWith('127.0.0.1')) {
      // `editics.127.0.0.1` is not a valid host, must force the use of localhost instead!
      return `${window.location.protocol}//editics.${window.location.host.replace('127.0.0.1', 'localhost')}`;
    } else {
      return `${window.location.protocol}//editics.${window.location.host}`;
    }
  } else if (editicsServerUrl !== null) {
    // Web release mode: the editics server hosting the document's session also
    // hosts the editics pages.
    return editicsServerUrl;
  } else {
    // Web release mode without any editics server: editics cannot be used at all
    return undefined;
  }
}

// In release builds, `scripts/vite_plugin_editics.ts` emits the host page with
// a content hash for cache busting (e.g. `editics/index-1234abcd.html`), and
// advertises the actual name through a dedicated meta tag injected in the main
// app's `index.html` (i.e. `editics-page`).
//
// In dev mode, the Vite dev server serves the page un-hashed, hence the
// fallback (the meta tag is only injected in release builds).
const EDITICS_HOST_PAGE_META_NAME = 'editics-page';
const EDITICS_DEV_HOST_PAGE = 'editics/index.html';

function getEditicsHostPage(): string {
  const content = document.querySelector<HTMLMetaElement>(`meta[name="${EDITICS_HOST_PAGE_META_NAME}"]`)?.content;
  return !!content ? content : EDITICS_DEV_HOST_PAGE;
}

function getEditicsFrameUrl(editicsOrigin: string): URL {
  const BASE_URL = import.meta.env.BASE_URL.endsWith('/') ? import.meta.env.BASE_URL : `${import.meta.env.BASE_URL}/`;
  const url = new URL(`${BASE_URL}${getEditicsHostPage()}`, editicsOrigin);
  // Passing our origin to the frame, so it knows how to contact us and check for us.
  // In web, this URL will really be used to fetch a page from the server; but
  // those parameters are only used within our client, so pass them after the
  // URL `#` to not send them to the server.
  url.hash = new URLSearchParams({ parentOrigin: window.location.origin }).toString();
  return url;
}

export enum EditicsErrorCodes {
  FrameNotLoaded = 'frame-not-loaded',
  FrameLoadFailed = 'frame-load-failed',
  EventError = 'event-error',
  ConversionFailed = 'conversion-failed',
  ConversionTimeout = 'conversion-timeout',
}

export class EditicsError extends Error {
  public code: EditicsErrorCodes;
  public details?: string;
  public kind: EditicsErrorKind;

  constructor(code: EditicsErrorCodes, details?: string, kind: EditicsErrorKind = 'generic') {
    super(`OnlyOffice error: ${code}`);
    this.code = code;
    this.details = details;
    this.kind = kind;
    Object.setPrototypeOf(this, new.target.prototype);
  }
}

interface EditicsEventHandlers {
  onDocumentReady: () => void;
  onError: (error: any) => void;
  // Optional notification that the editor application finished booting and
  // is about to open the document (i.e. OnlyOffice's own loading UI is
  // displayed from now on): used to hide the app's loading overlay at the
  // right time, without waiting for the document to be fully loaded.
  onAppReady?: () => void;
  // Optional notifications of the editor's save progress (see `SaveState`),
  // for e.g. the topbar save indicator.
  onSaveStateChange?: (state: SaveState) => void;
  // The user tried to import something from a URL in the editor, which is not
  // supported: the user should be informed.
  onImportFromUrlUnavailable?: () => void;
  // Optional notification that the workspace file backing the collaborative
  // session has become invalid — it has been deleted (or is no longer a file),
  // or it has become confined (i.e. excluded from the synchronization): the
  // handler asks the user what to do and orders the session closed through
  // `closeSession` once done.
  onWorkspaceFileInvalid?: (reason: 'deleted' | 'confined') => void;
}

export interface EditicsHostSession {
  controller: AbortController;
  // Asks the editor to save now and resolves once the document has been
  // persisted (or `false` if it could not be).
  save: () => Promise<boolean>;
  // Applies a new theme to the editor while it is open.
  setTheme: (theme: EditicsOpenOptions['theme']) => void;
  // Asks the editor to export the document's current state (saved or not) to
  // PDF and resolves with the PDF file content. Rejects with an `EditicsError`
  // (`ConversionFailed` or `ConversionTimeout`) if it could not be done.
  convertToPdf: () => Promise<Uint8Array>;
  // Asks the editor to export the document's current state (saved or not),
  // converted back to the file's original office format, and resolves with
  // the file content. Rejects with an `EditicsError` (`ConversionFailed` or
  // `ConversionTimeout`) if it could not be done.
  exportDocument: () => Promise<Uint8Array>;
  // Ends the collaborative session (the host notifies the editics server of
  // the leave) and resolves once the host page can be torn down, i.e. the
  // caller is expected to navigate away from the editor right after.
  closeSession: () => Promise<void>;
}

// Time we give the host page to signal it is ready after its iframe is loaded.
// Short in tests to fail fast.
const HOST_READY_TIMEOUT_MS = (window as any).TESTING === true ? 1000 : 5000;

// Time we give the host page to complete a save round-trip: it serializes the
// document, converts it back to its original office format with x2t, and asks
// us to write it to the workspace before running the editor's save handshake.
// In collaborative mode the round is orchestrated by the editics server: it
// assigns the persist to a participant and re-elects another one only after
// its attempt timeout (60s, see `editics_persist_attempt_timeout` in
// `server/parsec/config.py`), so the timeout must leave the assigned round
// time to complete (a big document over a slow connection can take a while,
// and reporting a failure while the round later succeeds would be wrong).
const SAVE_TIMEOUT_MS = 90_000;

// Time we give the host page to export the document to PDF.
const PDF_CONVERSION_TIMEOUT_MS = 20000;

function onlyOfficeLog(level: 'debug' | 'warn' | 'error' | 'info', message: string): void {
  window.nativeAPI.log(level, `[OnlyOffice] ${message}`);
}

// Sends an RPC to the editics host page (see the `oo-rpc-*` messages in
// `client/editics/parent_host_api.ts`) and resolves with the payload it posts
// back on the MessagePort transferred along with the message. The request never
// resolves if the host page cannot answer: `timeoutMs` instead rejects with
// 'timeout' (e.g. when it is reloaded mid-request).
function rpcToHost<T>(host: Window, request: EditicsParentToHostMessage, hostOrigin: string, timeoutMs: number): Promise<T> {
  return new Promise((resolve, reject) => {
    const channel = new MessageChannel();
    const timer = setTimeout((): void => {
      channel.port1.close();
      reject(new Error('the host page did not reply in time'));
    }, timeoutMs);
    channel.port1.onmessage = (event: MessageEvent<T>): void => {
      clearTimeout(timer);
      channel.port1.close();
      resolve(event.data);
    };
    host.postMessage(request, hostOrigin, [channel.port2]);
  });
}

// The reply port of an `oo-rpc-*` message: it is always transferred along with
// the message (see `client/editics/parent_host_api.ts`), a missing one is a bug
// on the sender (the host page) side.
function expectRpcPort(event: MessageEvent<EditicsHostToParentMessage>): MessagePort {
  const port = event.ports[0];
  if (!port) {
    throw new Error(`Bug: the '${String(event.data?.command)}' RPC message arrived without its reply port`);
  }
  return port;
}

export function getEditicsDocumentType(contentType: FileContentType): EditicsDocumentTypes | undefined {
  switch (contentType) {
    case FileContentType.Document:
      return 'word';
    case FileContentType.Spreadsheet:
      return 'cell';
    case FileContentType.Presentation:
      return 'slide';
    default:
      return undefined;
  }
}

export function isEditicsEnabledForDocumentType(contentType: FileContentType): boolean {
  if (!Env.isEditicsEnabled()) {
    return false;
  }
  return getEditicsDocumentType(contentType) !== undefined;
}

// The workspace file backing the document session, as captured when the
// document was opened. The async RPC handlers below must use it instead of
// re-resolving the current workspace from the route (the user may navigate
// to another workspace mid-RPC), and address the file by entry ID (it may
// have been renamed or moved since it was opened).
export interface EditicsWorkspaceFile {
  workspaceHandle: WorkspaceHandle;
  entryId: EntryID;
}

// Overwrites the workspace file identified by its entry ID with `data`. This
// is a plain write, unlike the editics persist (no dedicated origin, no
// synchronization round).
export async function overwriteWorkspaceFileById(workspaceHandle: WorkspaceHandle, entryId: EntryID, data: Uint8Array): Promise<void> {
  const fdResult = await openFileById(workspaceHandle, entryId, { write: true, truncate: true });
  if (!fdResult.ok) {
    throw new Error(`failed to open the file for writing: ${JSON.stringify(fdResult.error)}`);
  }
  try {
    const writeResult = await writeFile(workspaceHandle, fdResult.value, 0, data);
    if (!writeResult.ok) {
      throw new Error(`failed to write the file: ${JSON.stringify(writeResult.error)}`);
    }
  } finally {
    await closeFile(workspaceHandle, fdResult.value);
  }
}

export async function openDocument(
  options: EditicsOpenOptions,
  getDocumentContent: () => Promise<Uint8Array | undefined>,
  handlers: EditicsEventHandlers,
  frame: HTMLIFrameElement,
  workspaceFile: EditicsWorkspaceFile,
): Promise<EditicsHostSession | undefined> {
  const controller = new AbortController();

  // Note: the editics server to use must have been determined beforehand by
  // the caller (see `getEditicsIframeOrigin`), given in web release mode the
  // editics host page is fetched from the editics server hosting the
  // collaborative session.
  let frameUrl: URL;
  try {
    frameUrl = getEditicsFrameUrl(options.editicsIframeOrigin);
  } catch (e: unknown) {
    handlers.onError(new EditicsError(EditicsErrorCodes.FrameLoadFailed, String(e)));
    return undefined;
  }
  const hostOrigin = frameUrl.origin;

  // We have a strict Content-Security-Policy (CSP) for the Editics IFrame (since
  // it has OnlyOffice loading an arbitrary document), and only allow communication
  // with the Editics server.
  // - In web this server is the one that host the Editics page, so it can provide
  //   the CSP itself.
  // - In Electron, the Editics page is served by the main process, so we need
  //   to register the allowed server origin.
  if (options.collaborative !== undefined && isElectron()) {
    // Note: a bare origin is expected here (the CSP does not support a path,
    // and the server URL may carry a trailing `/`).
    await window.nativeAPI.declareEditicsServerOriginForCsp(new URL(options.collaborative.serverUrl).origin);
  }

  try {
    await new Promise<void>((resolve, reject) => {
      const hostReadyTimeoutId = setTimeout(() => {
        reject('timeout');
      }, HOST_READY_TIMEOUT_MS);

      window.addEventListener(
        'message',
        (event: MessageEvent<EditicsHostToParentMessage>): void => {
          // Defense in depth: only accept messages from our host frame, and
          // only from the origin it is expected to be served from.
          if (event.source !== frame.contentWindow || event.origin !== hostOrigin) {
            return;
          }

          switch (event.data?.command) {
            case 'oo-event-host-ready': {
              clearTimeout(hostReadyTimeoutId);
              // The host page signals it is ready to open a document: send
              // `oo-event-open` every time it does (a reloaded host page restarts
              // from scratch and will fetch the document's content again, see
              // `oo-rpc-get-document-content`).
              frame.contentWindow?.postMessage({ command: 'oo-event-open', options } satisfies EditicsParentToHostMessage, hostOrigin);
              resolve();
              break;
            }

            case 'oo-event-app-ready': {
              onlyOfficeLog('debug', 'OnlyOffice app is ready');
              handlers.onAppReady?.();
              break;
            }

            case 'oo-event-document-ready': {
              onlyOfficeLog('debug', 'Document is ready');
              handlers.onDocumentReady();
              break;
            }

            case 'oo-event-error': {
              handlers.onError(new EditicsError(EditicsErrorCodes.EventError, event.data.details, event.data.kind));
              break;
            }

            case 'oo-event-save-state': {
              // The save state changed (see `oo-event-save-state` in the host
              // protocol): both modes report the same lifecycle there, the
              // parent does not need to know which one it is talking to.
              const state =
                event.data.state === 'unsaved'
                  ? SaveState.Unsaved
                  : event.data.state === 'saving'
                    ? SaveState.Saving
                    : event.data.state === 'error'
                      ? SaveState.Error
                      : SaveState.Saved;
              handlers.onSaveStateChange?.(state);
              break;
            }

            case 'oo-event-import-from-url-unavailable': {
              handlers.onImportFromUrlUnavailable?.();
              break;
            }

            case 'oo-rpc-save': {
              // The host converted the editor's native serialization back to the
              // file's original office format and asks us to persist it. We answer
              // on the transferred port once the workspace write completes; only
              // this side has libparsec access. The file is overwritten by entry
              // ID: it may have been renamed or moved since the document was
              // opened. The save indicator is driven by the host's
              // `oo-event-save-state` events instead (it emits 'saving' before
              // asking us, then 'saved'/'error' once we answered).
              const port = expectRpcPort(event);
              overwriteWorkspaceFileById(workspaceFile.workspaceHandle, workspaceFile.entryId, event.data.data)
                .then(() => {
                  port.postMessage({ success: true } satisfies EditicsRpcSaveReply);
                  port.close();
                })
                .catch((e: unknown) => {
                  onlyOfficeLog('error', `Failed to save the document: ${String(e)}`);
                  port.postMessage({ success: false, error: String(e) } satisfies EditicsRpcSaveReply);
                  port.close();
                });
              break;
            }

            case 'oo-rpc-persist': {
              // Collaborative mode: the editics server assigned the host a persist (see the
              // `parsecAssignPersist` server event): persist the document through the dedicated
              // libparsec method, which also synchronizes the change with the server right away.
              const port = expectRpcPort(event);
              handlePersistRequest(port, event.data.persistTime, event.data.data, options, handlers, workspaceFile);
              break;
            }

            case 'oo-rpc-get-document-content': {
              const port = expectRpcPort(event);
              getDocumentContent()
                .then(
                  (documentContent): EditicsRpcDocumentContentReply => ({
                    data: documentContent,
                    error: documentContent === undefined ? 'failed to read the workspace file' : undefined,
                  }),
                  (err: unknown): EditicsRpcDocumentContentReply => ({ error: String(err) }),
                )
                .then((reply): void => {
                  port.postMessage(reply);
                  port.close();
                });
              break;
            }

            case 'oo-rpc-insert-image': {
              // The editor's user wants to insert an image: present a workspace
              // file picker and send its content back to the host.
              handleInsertImage(expectRpcPort(event), workspaceFile.workspaceHandle);
              break;
            }

            case 'oo-rpc-get-participant-name': {
              handleGetParticipantNameRequest(expectRpcPort(event), event.data.deviceId);
              break;
            }

            case 'oo-rpc-encrypt-batch': {
              handleEncryptBatchRequest(
                expectRpcPort(event),
                event.data.flatCleartexts,
                event.data.offsets,
                options,
                workspaceFile.workspaceHandle,
              );
              break;
            }

            case 'oo-rpc-generate-auth-token': {
              handleGenerateAuthTokenRequest(expectRpcPort(event), options, workspaceFile.workspaceHandle);
              break;
            }

            case 'oo-rpc-decrypt-batch': {
              handleDecryptBatchRequest(
                expectRpcPort(event),
                event.data.keyIndex,
                event.data.flatCiphertexts,
                event.data.offsets,
                options,
                workspaceFile.workspaceHandle,
              );
              break;
            }
          }
        },
        { signal: controller.signal },
      );
      window.nativeAPI.log('debug', `Loading frame at ${frameUrl}`);
      frame.src = frameUrl.href;
    });
  } catch (e: unknown) {
    controller.abort();
    handlers.onError(new EditicsError(EditicsErrorCodes.FrameLoadFailed, String(e)));
    return undefined;
  }

  onlyOfficeLog('debug', 'Host frame is ready, preparing the document');

  if (!frame.contentWindow) {
    controller.abort();
    handlers.onError(new EditicsError(EditicsErrorCodes.FrameNotLoaded));
    return undefined;
  }

  // Asks the host for an export of the document's current state: the export
  // is a conversion of the document back to its original office format or to
  // PDF, just like the save flow, hence the generous timeouts.
  const exportFromHost = (
    command: 'oo-rpc-convert-to-pdf' | 'oo-rpc-export-document',
    timeoutMs: number,
    label: string,
  ): Promise<Uint8Array> => {
    if (!frame.contentWindow) {
      return Promise.reject(new EditicsError(EditicsErrorCodes.FrameNotLoaded));
    }
    return rpcToHost<EditicsRpcConvertToPdfReply | EditicsRpcExportDocumentReply>(
      frame.contentWindow,
      { command },
      hostOrigin,
      timeoutMs,
    ).then(
      (reply): Uint8Array => {
        // `data` comes from the frame's realm, `instanceof Uint8Array` would be false
        if (reply.data !== undefined && ArrayBuffer.isView(reply.data)) {
          return reply.data;
        }
        const details = reply.error ?? 'no data';
        onlyOfficeLog('error', `${label} failed: ${details}`);
        throw new EditicsError(EditicsErrorCodes.ConversionFailed, details);
      },
      (): Uint8Array => {
        onlyOfficeLog('error', `${label} request timed out`);
        throw new EditicsError(EditicsErrorCodes.ConversionTimeout);
      },
    );
  };

  return {
    controller,
    save: (): Promise<boolean> => {
      if (!frame.contentWindow) {
        return Promise.resolve(false);
      }
      // The reply travels on the port transferred with the `oo-rpc-request-save`
      // message: a host page reloaded mid-save would never answer (see
      // `oo-event-host-ready`), hence the generous timeout.
      return rpcToHost<EditicsRpcSaveReply>(frame.contentWindow, { command: 'oo-rpc-request-save' }, hostOrigin, SAVE_TIMEOUT_MS).then(
        (reply): boolean => reply.success === true,
        (): boolean => {
          onlyOfficeLog('error', 'Save request timed out');
          handlers.onSaveStateChange?.(SaveState.Error);
          return false;
        },
      );
    },
    setTheme: (theme: EditicsOpenOptions['theme']): void => {
      frame.contentWindow?.postMessage({ command: 'oo-event-set-theme', theme } satisfies EditicsParentToHostMessage, hostOrigin);
    },
    convertToPdf: (): Promise<Uint8Array> => exportFromHost('oo-rpc-convert-to-pdf', PDF_CONVERSION_TIMEOUT_MS, 'PDF conversion'),
    exportDocument: (): Promise<Uint8Array> => exportFromHost('oo-rpc-export-document', SAVE_TIMEOUT_MS, 'Document export'),
    closeSession: (): Promise<void> => {
      if (!frame.contentWindow) {
        return Promise.resolve();
      }
      // The host notifies the editics server of the leave (sending the `close`
      // client event) before replying: it must have been sent by the time the
      // host page is torn down with the navigation away from the editor.
      return rpcToHost<EditicsRpcCloseSessionReply>(
        frame.contentWindow,
        { command: 'oo-rpc-close-session' },
        hostOrigin,
        HOST_READY_TIMEOUT_MS,
      ).then(
        (): void => undefined,
        (): void => {
          // The host page is going to be torn down anyway (and the SSE stream
          // teardown also notifies the server of the leave): just carry on.
          onlyOfficeLog('warn', 'The host page did not confirm the session close, carrying on');
        },
      );
    },
  };
}

// Persists an assigned editics document into the workspace file (see the `oo-rpc-persist` message):
// the `persistTime` comes from the editics server's assignment and ends up in the
// `FileContentOrigin::Editics` of the persisted manifest version (so that concurrent persists of
// the same session get automatically resolved by keeping the latest, see libparsec's merge).
//
// No `parsecPersistOutcome` editics client event is ever sent from here on failure (the editics
// server only expects `success`/`notReady` outcomes, any other failure means the assignee leaves
// the document session, see the editics protocol): the host either lets the parent take over (it
// asks the user what to do, then orders the session closed through `closeSession`), or reports the
// error and closes the session itself.
async function handlePersistRequest(
  port: MessagePort,
  persistTimeMs: number,
  data: Uint8Array,
  options: EditicsOpenOptions,
  handlers: EditicsEventHandlers,
  workspaceFile: EditicsWorkspaceFile,
): Promise<void> {
  const postReply = (reply: EditicsRpcPersistReply): void => {
    port.postMessage(reply);
    port.close();
  };

  try {
    const collaborative = options.collaborative;
    if (!collaborative) {
      postReply({ success: false, details: 'no collaborative session' });
      return;
    }

    const result = await editicsPersistDocument(
      workspaceFile.workspaceHandle,
      collaborative.documentId as EntryID,
      DateTime.fromMillis(persistTimeMs),
      data,
    );
    if (result.ok) {
      switch (result.value) {
        case EditicsPersistDocumentOutcome.Done: {
          postReply({ success: true });
          return;
        }
        case EditicsPersistDocumentOutcome.Confined: {
          // The workspace file has become confined (prevent sync pattern): the
          // persist has been done in local only, the other participants would
          // never see the persisted state. The parent takes over: it asks the
          // user what to do and orders the session closed once done.
          onlyOfficeLog('warn', 'The editics document has been persisted in a confined workspace file');
          handlers.onWorkspaceFileInvalid?.('confined');
          postReply({ success: false, handled: true, details: 'the workspace file is confined' });
          return;
        }
        case EditicsPersistDocumentOutcome.Unreachable: {
          // The workspace file has been removed in the meantime (or replaced by
          // a folder): the persist could not write it back. The parent takes
          // over: it asks the user what to do and orders the session closed
          // once done.
          onlyOfficeLog('warn', 'The editics document could not be persisted: the workspace file is unreachable');
          handlers.onWorkspaceFileInvalid?.('deleted');
          postReply({ success: false, handled: true, details: 'the workspace file is unreachable' });
          return;
        }
      }
    }
    if (result.error.tag === WorkspaceEditicsPersistDocumentErrorTag.EntryIsBusy) {
      // The local overwrite of the workspace file timed out (the file's update
      // lock is held, e.g. the file is currently opened in write mode in the
      // mountpoint): we cannot persist right now, but the session is otherwise
      // fine. Tell the host so it reports a `notReady` outcome to the editics
      // server, which will re-assign the persist round (possibly to another
      // participant) on its next monitor cycle.
      onlyOfficeLog('warn', 'The editics document persist timed out on the local file overwrite');
      postReply({ success: false, notReady: true, details: 'local file overwrite timed out' });
      return;
    }
    // Unexpected persist failure (offline, internal error...): the host
    // reports the error and closes the session itself.
    onlyOfficeLog('error', `Failed to persist the editics document: ${result.error.tag}`);
    postReply({ success: false, details: result.error.tag });
  } catch (e: unknown) {
    // The reply must be posted whatever happens, otherwise the host would
    // wait for it until its request times out.
    onlyOfficeLog('error', `Unexpected error while persisting the editics document: ${String(e)}`);
    postReply({ success: false, details: String(e) });
  }
}

async function handleInsertImage(port: MessagePort, workspaceHandle: WorkspaceHandle): Promise<void> {
  const postReply = (reply: EditicsRpcImageReply): void => {
    port.postMessage(reply);
    port.close();
  };

  try {
    const image = await selectImage({ workspaceHandle });
    if (image === null) {
      postReply({
        error: 'cancelled',
      });
      return;
    }

    postReply({
      fileName: image.name,
      data: image.content,
    });
  } catch (e: unknown) {
    // The reply must be posted whatever happens, otherwise the host would
    // wait for it until its request times out.
    onlyOfficeLog('error', `Unexpected error while inserting an image: ${String(e)}`);
    postReply({ error: String(e) });
  }
}

async function handleGetParticipantNameRequest(port: MessagePort, deviceId: DeviceID): Promise<void> {
  let participantName: string | undefined = undefined;
  try {
    const result = await getUserInfoFromDeviceID(deviceId);
    if (result.ok) {
      participantName = result.value.humanHandle.label;
    } else {
      onlyOfficeLog('warn', `Failed to resolve the participant name of the device ${deviceId}`);
    }
  } catch (e: unknown) {
    // The reply must be posted whatever happens, otherwise the host would
    // wait for it until its request times out.
    onlyOfficeLog('error', `Unexpected error while resolving the participant name: ${String(e)}`);
  }
  const reply = { participantName } satisfies EditicsRpcParticipantNameReply;
  port.postMessage(reply);
  port.close();
}

// The session payload buffers are freshly allocated (by libparsec on this
// side, by `TextEncoder.encode`/`Uint8Array.fromBase64` on the host side) and
// not used anymore once the reply is posted, so they can be transferred back
// instead of being copied by the structured clone. The ownership check keeps
// us safe should a future caller pass a view on a shared buffer (transferring
// it would detach the other views' data); empty buffers are left to the
// structured clone, which copies nothing for them.
function transferBuffer(data: Uint8Array): Transferable[] {
  return data.byteOffset === 0 && data.byteLength > 0 && data.byteLength === data.buffer.byteLength && data.buffer instanceof ArrayBuffer
    ? [data.buffer]
    : [];
}

async function handleEncryptBatchRequest(
  port: MessagePort,
  flatCleartexts: Uint8Array,
  offsets: number[],
  options: EditicsOpenOptions,
  workspaceHandle: WorkspaceHandle,
): Promise<void> {
  const postReply = (payload: EditicsRpcEncryptBatchReply, transfer: Transferable[] = []): void => {
    port.postMessage(payload, transfer);
    port.close();
  };

  try {
    const collaborative = options.collaborative;
    if (!collaborative) {
      postReply({ error: 'no collaborative session' });
      return;
    }

    const result = await editicsEncryptBatch(workspaceHandle, collaborative.documentId, flatCleartexts, offsets);
    if (!result.ok) {
      onlyOfficeLog('warn', `Failed to encrypt the editics payloads: ${JSON.stringify(result.error)}`);
      postReply({ error: `failed to encrypt the payloads (${result.error.tag})` });
      return;
    }
    const [keyIndex, flatCiphertexts, ciphertextOffsets] = result.value;
    // The host page carries the key index as a plain number (the wire schema
    // uses JSON, which cannot serialize bigints).
    postReply({ keyIndex: Number(keyIndex), flatCiphertexts, offsets: ciphertextOffsets }, transferBuffer(flatCiphertexts));
  } catch (e: unknown) {
    // The reply must be posted whatever happens, otherwise the host would
    // wait for it until its request times out.
    onlyOfficeLog('error', `Unexpected error while encrypting the editics payloads: ${String(e)}`);
    postReply({ error: String(e) });
  }
}

async function handleDecryptBatchRequest(
  port: MessagePort,
  keyIndex: number,
  flatCiphertexts: Uint8Array,
  offsets: number[],
  options: EditicsOpenOptions,
  workspaceHandle: WorkspaceHandle,
): Promise<void> {
  const postReply = (payload: EditicsRpcDecryptBatchReply, transfer: Transferable[] = []): void => {
    port.postMessage(payload, transfer);
    port.close();
  };

  try {
    const collaborative = options.collaborative;
    if (!collaborative) {
      postReply({ error: 'no collaborative session' });
      return;
    }

    const result = await editicsDecryptBatch(
      workspaceHandle,
      collaborative.documentId as EntryID,
      BigInt(keyIndex),
      flatCiphertexts,
      offsets,
    );
    if (!result.ok) {
      onlyOfficeLog('warn', `Failed to decrypt the editics payloads: ${JSON.stringify(result.error)}`);
      postReply({ error: `failed to decrypt the payloads (${result.error.tag})` });
      return;
    }
    const [flatCleartexts, cleartextOffsets] = result.value;
    postReply({ flatCleartexts: flatCleartexts, offsets: cleartextOffsets }, transferBuffer(flatCleartexts));
  } catch (e: unknown) {
    // The reply must be posted whatever happens, otherwise the host would
    // wait for it until its request times out.
    onlyOfficeLog('error', `Unexpected error while decrypting the editics payloads: ${String(e)}`);
    postReply({ error: String(e) });
  }
}

async function handleGenerateAuthTokenRequest(
  port: MessagePort,
  options: EditicsOpenOptions,
  workspaceHandle: WorkspaceHandle,
): Promise<void> {
  const postReply = (payload: EditicsRpcTokenReply): void => {
    port.postMessage(payload);
    port.close();
  };

  try {
    const collaborative = options.collaborative;
    if (!collaborative) {
      postReply({ error: 'no collaborative session' });
      return;
    }

    const result = await editicsGenerateAuthToken(workspaceHandle, collaborative.documentId);
    if (!result.ok) {
      onlyOfficeLog('warn', `Failed to generate the editics token: ${JSON.stringify(result.error)}`);
      postReply({ error: `failed to generate the token (${result.error.tag})` });
      return;
    }
    postReply({ token: result.value });
  } catch (e: unknown) {
    // The reply must be posted whatever happens, otherwise the host would
    // wait for it until its request times out.
    onlyOfficeLog('error', `Unexpected error while generating the editics token: ${String(e)}`);
    postReply({ error: String(e) });
  }
}

// Opens the workspace image picker (see `ImageSelectionModal`) and resolves
// with the name and content of the image, or `null` if the user cancelled.
async function selectImage(options: { workspaceHandle: WorkspaceHandle }): Promise<{ name: string; content: Uint8Array } | null> {
  const modal = await modalController.create({
    component: ImageSelectionModal,
    canDismiss: true,
    cssClass: 'image-selection-modal',
    componentProps: {
      workspaceHandle: options.workspaceHandle,
      title: 'fileEditors.insertImage.title',
      okButtonLabel: 'fileEditors.insertImage.insert',
    },
  });
  await modal.present();
  const { data, role } = await modal.onWillDismiss();
  await modal.dismiss();
  return role === MsModalResult.Confirm ? (data as { name: string; content: Uint8Array }) : null;
}
