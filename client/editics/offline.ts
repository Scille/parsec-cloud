// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

// Support for offline edition mode.
//
// The whole edition is done locally: the document is loaded from the bytes
// provided by the parent window, and the OnlyOffice editor is driven by the
// `OfflineMockServer` below, which answers its co-authoring protocol by
// itself (single user, no server involved).
//
// Document saving is delegated to the parent window: it is the only side
// with access to libparsec, so it is the one writing the document back into
// the Parsec workspace (see the `oo-rpc-save` message).

import type OO from 'onlyoffice-editor';
import type { EditicsModeController } from './common';
import {
  convertFromNativeFormat,
  getApi,
  isDocumentModified,
  postToParent,
  prepareDocumentContent,
  requestParentDocumentContent,
  rpcToParent,
} from './common';
import type { EditicsOpenOptions, EditicsRpcSaveReply } from './parent_host_api';

// --- OfflineMockServer -----------------------------------------------------

// The OnlyOffice editor still runs its co-authoring state machine over the
// wrapper's message bridge, so it expects a "server" to answer the `auth`
// handshake, the save-lock requests and the element (block) locks.
class OfflineMockServer implements OO.MockServer {
  editor: OO.DocEditor;
  userId: string;
  username: string;
  // Server-assigned participant index (see `answerAuth` event). The OnlyOffice
  // protocol identifies users by the composite `<idOriginal><indexUser>` ID.
  indexUser: number;
  compositeUserId: string;
  // Monotonic change counter (the OnlyOffice "puckerIndex"): the total number
  // of changes the server has stored. Used to answer the saveChanges flow
  // (`savePartChanges`/`unSaveLock`).
  syncChangesIndex: number;
  // Absolute change index at which the in-progress save starts (the
  // "save point" reported back in the final `unSaveLock`).
  saveChangesIndex: number;
  // Document loading is done concurrently with OnlyOffice editor init, this
  // promise is then used once the `auth` handshake is done to load the .bin in
  // OnlyOffice.
  documentContentLoading: Promise<Uint8Array> | undefined;

  constructor(editor: OO.DocEditor, userId: string, username: string, documentContentLoading: Promise<Uint8Array>) {
    this.editor = editor;
    this.userId = userId;
    this.username = username;
    this.indexUser = 1;
    this.compositeUserId = this.userId + this.indexUser;
    this.syncChangesIndex = 0;
    this.saveChangesIndex = 0;
    this.documentContentLoading = documentContentLoading;
  }

  onMessage(msg: OO.OOClientEvent): void {
    switch (msg.type) {
      case 'auth':
        const participant = {
          id: this.compositeUserId,
          idOriginal: this.userId,
          username: this.username,
          indexUser: this.indexUser,
          connectionId: 'conn-local',
          isCloseCoAuthoring: false,
          view: false,
        };

        this.editor.sendMessageToOO({ type: 'authChanges', changes: [] } satisfies OO.OOServerEventAuthChanges);

        this.editor.sendMessageToOO({
          type: 'auth',
          result: 1,
          sessionId: 'local-session',
          participants: [participant],
          locks: [],
          changesIndex: 0,
          indexUser: this.indexUser,
          buildVersion: '5.2.6',
          buildNumber: 2,
          licenseType: 3,
          settings: {
            binaryChanges: false,
          },
        } satisfies OO.OOServerEventAuth);

        // Note the `as` cast: the field is set to `undefined` only after it has been used.
        (this.documentContentLoading as Promise<Uint8Array>).then(
          (bin: Uint8Array) => this.editor.loadBinary(bin),
          (err: Error) => {
            console.error('Error while loading the document', err);
            postToParent({ command: 'oo-event-error', details: `Error while loading the document: ${err}`, kind: 'generic' });
          },
        );
        this.documentContentLoading = undefined;
        break;

      case 'isSaveLock':
        // Grant the save lock immediately so `asc_Save`'s `askSaveChanges`
        // resolves without the ~10 s timeout.
        this.editor.sendMessageToOO({ type: 'saveLock', saveLock: false } satisfies OO.OOServerEventSaveLock);
        break;

      case 'unSaveLock':
        // Cancellation of an in-progress save: release the save lock and
        // acknowledge with -1 indices.
        this.editor.sendMessageToOO({ type: 'unSaveLock', index: -1, time: -1, syncChangesIndex: -1 } satisfies OO.OOServerEventUnSaveLock);
        break;

      case 'saveChanges':
        // Only need to drive the client's save state machine: chunk acks + final unSaveLock

        if (msg.startSaveChanges) {
          // The save point of this save is the change index it starts at
          // (the previous total).
          this.saveChangesIndex = this.syncChangesIndex;
        }
        // OnlyOffice editor is always configured in JSON change mode (i.e.
        // `binaryChanges: false`), so `changes` is a JSON-serialized array of
        // `<cleartext length>;<base64(cleartext)>` fragments.
        const changes = JSON.parse(msg.changes as string) as unknown[];
        this.syncChangesIndex += changes.length;
        if (msg.endSaveChanges) {
          this.editor.sendMessageToOO({
            type: 'unSaveLock',
            index: this.saveChangesIndex,
            time: Date.now(),
            syncChangesIndex: this.syncChangesIndex,
          } satisfies OO.OOServerEventUnSaveLock);
        } else {
          // Acknowledge the chunk so the client emits the next one (the -1
          // index leaves the client's save point unchanged).
          this.editor.sendMessageToOO({
            type: 'savePartChanges',
            changesIndex: msg.startSaveChanges ? this.saveChangesIndex : -1,
            syncChangesIndex: this.syncChangesIndex,
          } satisfies OO.OOServerEventSavePartChanges);
        }
        break;

      case 'getLock':
        // Element locks (cell ranges, slide objects, ...) are requested by the
        // editors even in single-user mode (the edit is applied optimistically
        // and the reply updates the lock table).

        const blocks = (typeof msg.block === 'string' ? [msg.block] : msg.block) || [];
        const locks: { [key: string]: { user: string; time: number; block: unknown } } = {};
        for (let i = 0; i < blocks.length; i++) {
          const b = blocks[i];
          const key = typeof b === 'object' && b !== null ? b.guid : b;
          if (key !== undefined) {
            locks[key] = {
              user: this.compositeUserId,
              time: typeof b === 'object' && b !== null && b.time !== undefined ? b.time : Date.now(),
              block: b,
            };
          }
        }
        this.editor.sendMessageToOO({ type: 'getLock', locks: locks } satisfies OO.OOServerEventGetLock);
        break;

      case 'unLockDocument':
        // Fire-and-forget cleanup (there is no other participant to notify
        // and no auth lock to manage in single-user offline mode); only an
        // in-progress save needs an answer.
        if (msg.isSave) {
          this.editor.sendMessageToOO({
            type: 'unSaveLock',
            index: -1,
            time: -1,
            syncChangesIndex: -1,
          } satisfies OO.OOServerEventUnSaveLock);
        }
        break;

      default:
        // Other message types (cursor, meta, authChangesAck, openDocument,
        // ...) are not relevant in single-user offline mode: ignore them.
        console.debug('ignored message', msg);
        break;
    }
  }
}

// --- OfflineMode -----------------------------------------------------------

// The offline mode controller (see `EditicsModeController`): tracks the
// editor's own dirty state to report the save state to the parent (the Parsec
// topbar save indicator), and drives the manual saves (serialize the
// document, ask the parent to write it back into the workspace, then
// complete the editor's save handshake).
export class OfflineMode implements EditicsModeController {
  private options: EditicsOpenOptions;
  // The last editor dirty state reported to the parent (see `notifySaveState`).
  private lastModified = false;
  // The polling fallback tracking the editor's dirty state (see `onDocumentReady`).
  private saveIntervalId: ReturnType<typeof setInterval> | undefined;
  // The manual save in flight (see `requestSave`): concurrent requests share it.
  private pendingSave: Promise<EditicsRpcSaveReply> | undefined;
  // Resolves `pendingSave` once the save settles (see `onEditorSaveBytes`).
  private resolvePendingSave: ((reply: EditicsRpcSaveReply) => void) | undefined;

  constructor(options: EditicsOpenOptions) {
    this.options = options;
  }

  // The document's content is fetched from the parent and converted to
  // OnlyOffice's native format right away, so both run in parallel with the
  // (slow) OnlyOffice scripts download and the editor's boot.
  createMockServer(editor: OO.DocEditor): Promise<OO.MockServer> {
    const documentContentLoading = (async () => {
      const documentContent = await requestParentDocumentContent();
      return prepareDocumentContent(this.options, documentContent);
    })();
    return Promise.resolve(new OfflineMockServer(editor, this.options.authorId, this.options.authorLabel, documentContentLoading));
  }

  // Track the editor's own dirty state to report the save state to the
  // parent. Only an editable document can become dirty: a viewer reports
  // nothing (it has nothing to save anyway).
  onDocumentReady(): void {
    if (this.options.mode !== 'edit') {
      return;
    }
    const api = getApi();
    // Immediate updates where the editor fires the event. NB: not every
    // build/path does (the cell editor in particular doesn't fire it when adding
    // a worksheet), hence the polling fallback below.
    if (api && typeof api.attachEvent === 'function') {
      api.attachEvent('asc_onDocumentModifiedChanged', () => this.notifySaveState());
    }
    // Polling fallback: query the editor's own dirty state periodically.
    // The topbar indicator is not latency-critical, 1s is plenty.
    this.saveIntervalId = setInterval(() => this.notifySaveState(), 1000);
  }

  // The OnlyOffice editor called us with an export of the document (i.e. its
  // native serialization, see `events.onSave` in `buildConfig`): convert it
  // back to the file's original format and ask the parent window (the only
  // side with access to libparsec) to persist it. Throws on error so the
  // editor's save handshake knows the save failed.
  async onEditorSaveBytes(binBytes: Uint8Array): Promise<void> {
    postToParent({ command: 'oo-event-save-state', state: 'saving' });
    let reply: EditicsRpcSaveReply;
    try {
      const documentContent = await convertFromNativeFormat(binBytes, this.options.documentName, this.options.documentExtension);
      const result = await rpcToParent<EditicsRpcSaveReply>({ command: 'oo-rpc-save', data: documentContent });
      reply =
        result !== undefined && result.success === true ? { success: true } : { success: false, error: result?.error ?? 'save failed' };
    } catch (e: unknown) {
      reply = { success: false, error: String(e) };
      this.settlePendingSave(reply);
      postToParent({ command: 'oo-event-save-state', state: 'error' });
      throw e;
    }
    this.settlePendingSave(reply);
    postToParent({ command: 'oo-event-save-state', state: reply.success ? 'saved' : 'error' });
    if (!reply.success) {
      throw new Error(reply.error);
    }
  }

  // Runs a full save: ask the editor to run its save flow (`asc_Save` ->
  // serialize -> `onSave` -> parent write -> save handshake), with
  // `onEditorSaveBytes` settling the returned promise. Concurrent requests
  // share a single in-flight save.
  requestSave(): Promise<EditicsRpcSaveReply> {
    if (this.options.mode !== 'edit' || !isDocumentModified()) {
      // Nothing editable/dirty: nothing to save.
      return Promise.resolve({ success: true });
    }
    if (this.pendingSave !== undefined) {
      // A save is already in flight: the concurrent callers all await the
      // same save.
      return this.pendingSave;
    }
    this.pendingSave = new Promise<EditicsRpcSaveReply>((resolve) => {
      this.resolvePendingSave = resolve;
    });
    const pending = this.pendingSave;
    // Clear the in-flight tracking once settled, so a later request starts
    // a new save instead of sharing the completed one.
    pending.finally(() => {
      if (this.pendingSave === pending) {
        this.pendingSave = undefined;
      }
    });
    window.ooDocEditor?.save();
    return pending;
  }

  close(): void {
    if (this.saveIntervalId !== undefined) {
      clearInterval(this.saveIntervalId);
      this.saveIntervalId = undefined;
    }
  }

  // Offline mode has no server to notify of the leave.
  waitForClose(): Promise<void> {
    return Promise.resolve();
  }

  // Reports the editor's own dirty state to the parent (the Parsec topbar
  // save indicator): nothing is emitted until the document actually needs
  // attention, so a freshly opened document keeps its save indicator hidden.
  private notifySaveState(): void {
    const modified = isDocumentModified();
    if (modified === this.lastModified) {
      return;
    }
    this.lastModified = modified;
    postToParent({ command: 'oo-event-save-state', state: modified ? 'unsaved' : 'saved' });
  }

  // Settles the ongoing manual save (if any, see `requestSave`).
  private settlePendingSave(reply: EditicsRpcSaveReply): void {
    const resolve = this.resolvePendingSave;
    this.resolvePendingSave = undefined;
    resolve?.(reply);
  }
}
