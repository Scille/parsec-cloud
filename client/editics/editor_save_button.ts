// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

// Control over the OnlyOffice editor's own save buttons (the toolbar's and
// the header quick access one).
//
// By default the editor's own save button follows `asc_isDocumentCanSave()`,
// i.e. "the local changes have not been flushed to the co-authoring session
// yet". This is wrong in the collaborative mode: the flushes happen
// continuously while the document is persisted into the workspace file by
// the server-orchestrated rounds, so the button would get disabled right
// after every flush even though nothing has been persisted yet. Instead the
// button must follow the persist state, i.e. the same state as the save
// indicator reported to the parent (see `CollaborativeMode` in
// `collaborative.ts`): enabled while the session has changes that are not
// persisted into the workspace file yet (or the editor has local changes),
// disabled once everything is persisted.
//
// The button is controlled through its `cantSave` lock, the very one the
// editor recomputes on its own (see `disableSaveButton` in the web-apps Main
// controllers): adding/removing the lock (un)disables the button, while the
// other locks it may hold (e.g. `lostConnect` while the co-authoring
// transport is down) keep their say.

import type { EditorToolbarButton, EditorWebAppsApplication } from './common';
import { getEditorWindow } from './common';

// The save button of the OnlyOffice editor's own toolbar (`btnSave`), or
// `undefined` when it cannot be reached yet (the editor UI is not booted, a
// viewer has no save button, or an unexpected layout): the word editor
// exposes its toolbar view directly (`getView()`), the cell and presentation
// editors register it under the 'Toolbar' name (see the respective
// `disableSaveButton` implementations in their Main controllers).
function getEditorSaveButton(): EditorToolbarButton | undefined {
  const editorWindow = getEditorWindow();
  const app: EditorWebAppsApplication | undefined = editorWindow?.DE ?? editorWindow?.SSE ?? editorWindow?.PE;
  const toolbarController = app?.getController?.('Toolbar');
  return toolbarController?.getView?.()?.btnSave ?? toolbarController?.getView?.('Toolbar')?.btnSave;
}

// The save button of the OnlyOffice editor's own header (the quick access
// toolbar, `#slot-btn-dt-save`), or `undefined` when it cannot be reached
// yet: it follows the toolbar save button's state (the web-apps mirrors the
// latter's `disabled` signal onto it, see `onBtnChangeState` in its Toolbar
// controller), and its click goes through the same `tryToSave` (the header's
// `save` event).
function getEditorHeaderSaveButton(): EditorToolbarButton | undefined {
  const editorWindow = getEditorWindow();
  const app: EditorWebAppsApplication | undefined = editorWindow?.DE ?? editorWindow?.SSE ?? editorWindow?.PE;
  return app?.getController?.('Viewport')?.getView?.('Common.Views.Header')?.btnSave;
}

// Sets the OnlyOffice editor's own save button enabled state (see the
// notes above). Does nothing when the button cannot be reached: the editor's
// own behavior is then left untouched.
export function setEditorSaveButtonEnabled(enabled: boolean): void {
  const btnSave = getEditorSaveButton();
  const editorWindow = getEditorWindow();
  const lockControls = editorWindow?.Common?.Utils?.lockControls;
  const cantSave = editorWindow?.Common?.enumLock?.cantSave;
  if (btnSave === undefined || lockControls === undefined || cantSave === undefined) {
    return;
  }
  lockControls(cantSave, !enabled, { array: [btnSave] });
}

// The click handler to install on the OnlyOffice editor's own save buttons
// once they become reachable (see `hookEditorSaveButton`): the editor's UI
// is set up asynchronously around the document load (see
// `createDelayedElements` in its Toolbar controller), so the installation is
// retried by the periodic save button sync until it succeeds.
let pendingEditorSaveButtonClickHook: (() => boolean) | undefined = undefined;

// Hooks a click handler on the OnlyOffice editor's own save buttons: the
// toolbar's (`#id-toolbar-btn-save`) and the header quick access one
// (`#slot-btn-dt-save`). By default a click only flushes the local changes
// to the co-authoring session (see `tryToSave` in the web-apps Toolbar
// controller), which is not enough in the collaborative mode: the buttons are
// enabled when the session has unpersisted changes (see
// `setEditorSaveButtonEnabled`), and clicking them must then also ask the
// editics server to persist the document (the server-orchestrated round
// completes through the `parsecPersisted` broadcast, like the parent's own
// save request does).
// The handler runs on the buttons' Backbone-style 'click' events, the very
// ones the web-apps' own handlers listen to, whatever the state of the
// editor's own save logic (e.g. the click still persists when the editor has
// no local changes to flush).
// The two buttons are hooked independently (they do not become reachable at
// the same time): the installation of the missing one(s) is retried by the
// periodic save button sync, giving up after a while so a layout without
// any of them doesn't retry forever.
function hookEditorSaveButton(onClick: () => void): void {
  let attemptsLeft = 30;
  let toolbarHooked = false;
  let headerHooked = false;
  const install = (): boolean => {
    if (!toolbarHooked) {
      const btnSave = getEditorSaveButton();
      if (btnSave !== undefined && typeof btnSave.on === 'function') {
        btnSave.on('click', onClick);
        toolbarHooked = true;
      }
    }
    if (!headerHooked) {
      const headerBtnSave = getEditorHeaderSaveButton();
      if (headerBtnSave !== undefined && typeof headerBtnSave.on === 'function') {
        headerBtnSave.on('click', onClick);
        headerHooked = true;
      }
    }
    if (toolbarHooked && headerHooked) {
      return true;
    }
    attemptsLeft -= 1;
    // Done (giving up) once the attempts are exhausted, `false` meaning
    // "keep retrying" for the periodic sync (see
    // `startEditorSaveButtonSync`).
    return attemptsLeft <= 0;
  };
  if (!install()) {
    pendingEditorSaveButtonClickHook = install;
  }
}

// Recomputes the OnlyOffice editor's save button state from the given
// predicate (the same state as the save indicator reported to the parent,
// see the notes above). Also retries the pending click hook installation, if
// any (see `hookEditorSaveButton`).
export function syncEditorSaveButton(isUnsaved: () => boolean): void {
  if (pendingEditorSaveButtonClickHook !== undefined && pendingEditorSaveButtonClickHook()) {
    pendingEditorSaveButtonClickHook = undefined;
  }
  setEditorSaveButtonEnabled(isUnsaved());
}

// The periodic re-assertion of the save button state, a safety net against
// the recomputes we don't hook (e.g. the `edit:complete` notifications the
// web-apps sends on toolbar interactions). The check is purely local, this
// is cheap. This also retries the pending click hook installation, if any.
// Cleared by `stopEditorSaveButtonSync` (the session close).
let syncIntervalId: ReturnType<typeof setInterval> | undefined = undefined;

// Hooks the save button clicks (see `hookEditorSaveButton`) and starts the
// periodic save button sync (see `syncEditorSaveButton`).
export function startEditorSaveButtonSync(onClick: () => void, isUnsaved: () => boolean): void {
  hookEditorSaveButton(onClick);
  syncEditorSaveButton(isUnsaved);
  syncIntervalId = setInterval(() => syncEditorSaveButton(isUnsaved), 1000);
}

// Stops the periodic save button sync (see `startEditorSaveButtonSync`).
export function stopEditorSaveButtonSync(): void {
  if (syncIntervalId !== undefined) {
    clearInterval(syncIntervalId);
    syncIntervalId = undefined;
  }
}
