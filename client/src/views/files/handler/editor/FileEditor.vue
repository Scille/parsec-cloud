<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS -->

<template>
  <div class="file-editor-container">
    <iframe
      class="file-editor"
      ref="editorFrame"
      v-if="!error"
      v-show="frameReady"
    />
    <div
      v-if="!error && !appReady"
      class="loading-container"
    >
      <div class="loading-content">
        <!-- prettier-ignore -->
        <ms-image
          :image="(ResourcesManager.instance().get(Resources.LogoIcon, LogoIconGradient) as string)"
          class="logo-img"
        />
        <ms-spinner title="fileEditors.loading" />
      </div>
    </div>
    <div
      v-if="error"
      class="file-editor-error"
    >
      <div class="error-content">
        <div class="error-content-text">
          <ion-text class="error-content-text__title">{{ $msTranslate('fileEditors.globalTitle') }}</ion-text>
          <ion-text class="error-content-text__message">{{ $msTranslate(error) }}</ion-text>
        </div>
        <div class="error-content-buttons">
          <ion-button
            class="error-content-buttons__item color-secondary"
            @click="routerGoBack()"
          >
            {{ $msTranslate(EditorButtonAction.BackToFiles) }}
          </ion-button>
        </div>
      </div>

      <div
        class="error-advices"
        v-show="showErrorTips"
      >
        <ion-text class="error-advices__title">{{ $msTranslate('fileEditors.advices.title') }}</ion-text>
        <ion-list class="error-advices-list ion-no-padding">
          <ion-item class="error-advices-list__item ion-no-padding">
            <ion-icon
              class="item-icon"
              :icon="checkmarkCircle"
            />
            {{ $msTranslate('fileEditors.advices.advice1') }}
          </ion-item>
          <ion-item class="error-advices-list__item ion-no-padding">
            <ion-icon
              class="item-icon"
              :icon="checkmarkCircle"
            />
            {{ $msTranslate('fileEditors.advices.advice2') }}
          </ion-item>
        </ion-list>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { getFileContent } from '@/common/file';
import FolderSelectionModal from '@/components/files/explorer/FolderSelectionModal.vue';
import {
  ClientInfo,
  closeFile,
  createFile,
  editicsPrepareDocumentSession,
  EntryName,
  entryStat,
  entryStatById,
  FsPath,
  getClientInfo,
  getWorkspaceInfo,
  openFile,
  openFileById,
  Path,
  WorkspaceHandle,
  WorkspaceStatEntryErrorTag,
  writeFile,
} from '@/parsec';
import { currentRouteIs, getFileHandlerMode, getWorkspaceHandle, routerGoBack, Routes } from '@/router';
import {
  EditicsError,
  EditicsErrorCodes,
  EditicsHostSession,
  EditicsSaveState,
  getEditicsDocumentType,
  getEditicsIframeOrigin,
  openDocument,
} from '@/services/editics';
import { Env } from '@/services/environment';
import { Resources, ResourcesManager } from '@/services/resourcesManager';
import { longLocaleCodeToShort } from '@/services/translation';
import { EditorButtonAction, EditorErrorTitle, EditorIssueStatus } from '@/views/files/handler/editor';
import EditorIssueModal from '@/views/files/handler/editor/EditorIssueModal.vue';
import { FileHandlerMode, SaveState } from '@/views/files/handler/types';
import { FileContentInfo } from '@/views/files/handler/viewer/utils';
import type { EditicsCollaborativeOptions, EditicsDocumentTypes, EditicsOpenOptions } from '@editics_parent_host_api';
import { IonButton, IonIcon, IonItem, IonList, IonText, modalController } from '@ionic/vue';
import { checkmarkCircle } from 'ionicons/icons';
import { I18n, LogoIconGradient, MsAlertModal, MsImage, MsModalResult, MsReportTheme, MsSpinner, Theme, useTheme } from 'megashark-lib';
import { onMounted, onUnmounted, ref, useTemplateRef, watch } from 'vue';

// Time to wait for the document to be fully loaded (fonts, dictionaries, etc.) before offering
// the user the option to keep waiting or give up, see openTimeoutModal(). OnlyOffice's own assets
// (sdkjs, fonts, dictionaries) are heavy and can take a while to load on first use, so this is
// generous on purpose (the editor shows a loading state in the meantime).
const READY_TIMEOUT_MS = 30_000;
const AUTOSAVE_INTERVAL = 600_000;

// How often the workspace file backing the document session is checked (see
// `checkWorkspaceFile`): it can be deleted (e.g. by the user or another
// client) or become confined (e.g. moved under a folder matching the prevent
// sync pattern) while the editor is open. The check is a stat by entry ID,
// i.e. a local cache read, so polling at this rate is cheap.
const WORKSPACE_FILE_MONITOR_INTERVAL_MS = 5_000;

const { theme } = useTheme();
const editorFrame = useTemplateRef<HTMLIFrameElement>('editorFrame');
const error = ref('');
const showErrorTips = ref(false);
const loadFinished = ref(false);
let session: EditicsHostSession | undefined = undefined;
const frameReady = ref(false);
// The host page is loaded (`frameReady`), but OnlyOffice's editor is still
// booting: in order not to show an unfinished (untimely light-themed) editor,
// the loading overlay stays on top of the frame until the editor application
// signals it is ready (`oo-event-app-ready`, i.e. it is displaying its own
// loading UI from that point on). The overlay is also dismissed on document
// ready (in case the app-ready event never arrives, e.g. on a page reload) and
// on error (to show the error screen).
const appReady = ref(false);
let readyTimeoutId: ReturnType<typeof setTimeout> | undefined;
let timeoutModalReAskId: ReturnType<typeof setTimeout> | undefined;
let autoSaveTimeoutId: any = undefined;

// Whether the document session currently open is collaborative (set by
// `loadEditor`): the workspace file monitor only cares about confinement in
// collaborative mode (in offline mode a confined file is expected — it is
// how confined files are opened in the first place — and confinement does
// not break the local saves either).
let sessionIsCollaborative = false;
// The interval id of the workspace file monitor (see `checkWorkspaceFile`).
let workspaceFileMonitorId: ReturnType<typeof setInterval> | undefined;
// Whether the workspace file backing the document session has been detected
// as invalid (deleted or confined) and is already being handled: the monitor
// tick, a failing assigned persist and the `onWorkspaceFileInvalid`
// notification can race, the handling (dialog + save + close) must run once.
let workspaceFileInvalidHandled = false;

const {
  contentInfo,
  readOnly,
  userInfo = undefined,
} = defineProps<{
  contentInfo: FileContentInfo;
  readOnly?: boolean;
  userInfo?: ClientInfo;
}>();

const emits = defineEmits<{
  (event: 'fileLoaded'): void;
  (event: 'fileError'): void;
  (event: 'onSaveStateChange', saveState: SaveState): void;
}>();

defineExpose({ save, convertToPdf });

function getEditorTheme(): EditicsOpenOptions['theme'] {
  return theme.value === Theme.Dark ? 'dark' : 'light';
}

watch(theme, () => {
  session?.setTheme(getEditorTheme());
});

onMounted(async () => {
  // The document type is resolved from the file content type detected on this
  // side (see getEditicsDocumentType), so it is always known by the time
  // the open options are constructed.
  const documentType = getEditicsDocumentType(contentInfo.contentType);

  if (documentType === undefined) {
    error.value = EditorErrorTitle.UnsupportedFileType;
    await openIssueModal(EditorIssueStatus.UnsupportedFileType);
    return;
  }

  await loadEditor(documentType);
});

onUnmounted(() => {
  if (readyTimeoutId) {
    clearTimeout(readyTimeoutId);
  }
  // The timeout modal re-asks every 15s while the user keeps waiting: abort
  // the re-ask chain when the editor is closed, otherwise it outlives the
  // component (its closure keeps checking this instance's `loadFinished`,
  // which can never become true once the editor was left) and pops the
  // dialog over whichever editor is reopened next.
  if (timeoutModalReAskId) {
    clearTimeout(timeoutModalReAskId);
  }
  if (autoSaveTimeoutId) {
    clearTimeout(autoSaveTimeoutId);
  }
  if (workspaceFileMonitorId) {
    clearInterval(workspaceFileMonitorId);
    workspaceFileMonitorId = undefined;
  }
  if (session) {
    session.controller.abort();
    session = undefined;
  }
});

// Persists the original-format document bytes prepared by the offline host
// into the workspace file it was opened from. This is the workspace-access
// side of the offline editor: the iframe hosting the editor only gets to send
// us `save` requests (see services/onlyoffice.ts), never libparsec itself.
async function saveToWorkspace(workspaceHandle: WorkspaceHandle, data: Uint8Array): Promise<void> {
  if (!contentInfo) {
    throw new Error('missing content info');
  }
  const { path } = contentInfo;

  // Overwrite the file in place: opening with truncate keeps the same entry
  // (id, path, history), unlike the create-temporary-then-rename dance used
  // for new files.
  const fdResult = await openFile(workspaceHandle, path, { write: true, truncate: true });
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

// --- workspace file monitoring -------------------------------------------
//
// The workspace file backing the document session can become invalid while
// the editor is open: deleted (by the user or another client, possibly
// through a parent folder removal) or confined (e.g. moved under a folder
// matching the prevent sync pattern). This is watched by a periodic stat of
// the entry by ID every `WORKSPACE_FILE_MONITOR_INTERVAL_MS`: a move/rename
// keeps the entry valid (only its actual removal doesn't), and the stat is a
// local cache read, so polling at this rate is cheap.

function startWorkspaceFileMonitor(): void {
  if (workspaceFileMonitorId) {
    return;
  }
  workspaceFileMonitorId = setInterval((): void => {
    void checkWorkspaceFile();
  }, WORKSPACE_FILE_MONITOR_INTERVAL_MS);
}

function stopWorkspaceFileMonitor(): void {
  if (workspaceFileMonitorId) {
    clearInterval(workspaceFileMonitorId);
    workspaceFileMonitorId = undefined;
  }
}

async function checkWorkspaceFile(): Promise<void> {
  if (!session || workspaceFileInvalidHandled || error.value) {
    return;
  }
  const workspaceHandle = contentInfo.workspaceHandle;
  const statResult = await entryStatById(workspaceHandle, contentInfo.entryId);
  if (!statResult.ok) {
    // Anything but a removal is treated as a transient hiccup and retried on
    // the next tick (e.g. the local cache is being repopulated).
    if (statResult.error.tag === WorkspaceStatEntryErrorTag.EntryNotFound) {
      await handleWorkspaceFileInvalid('deleted');
    } else {
      window.nativeAPI.log('warn', `Editics: cannot stat the workspace file: ${statResult.error.tag}`);
    }
    return;
  }
  // The entry is no longer a file: only a buggy/malicious client can do
  // this, there is nothing to save into anymore.
  if (!statResult.value.isFile()) {
    await handleWorkspaceFileInvalid('deleted');
    return;
  }
  // In offline mode a confined file is expected (this is how confined files
  // are opened in the first place) and the local saves work regardless of the
  // confinement: only the collaborative mode has to care.
  if (sessionIsCollaborative && statResult.value.isConfined()) {
    await handleWorkspaceFileInvalid('confined');
  }
}

// The workspace file backing the document session has been detected as
// invalid (deleted or confined), either by the monitor above or by a failing
// assigned persist (see `onWorkspaceFileInvalid`): ask the user what to do,
// save the document accordingly, then end the session and leave the editor.
// The handling runs at most once, the detection sources can race.
async function handleWorkspaceFileInvalid(reason: 'deleted' | 'confined'): Promise<void> {
  if (workspaceFileInvalidHandled) {
    return;
  }
  workspaceFileInvalidHandled = true;
  stopWorkspaceFileMonitor();
  if (autoSaveTimeoutId) {
    clearTimeout(autoSaveTimeoutId);
    autoSaveTimeoutId = undefined;
  }
  // The user is about to decide what to do with the document (and the
  // workspace file is invalid anyway): skip the unsaved-changes guard when
  // leaving the editor route (see `FileHandler.checkSaved`).
  emits('onSaveStateChange', SaveState.None);
  window.nativeAPI.log('warn', `Editics: the workspace file is no longer valid (${reason}), closing the edition`);

  if (readOnly || contentInfo.timestamp) {
    // Viewer: nothing to save (and it may not even have the right to), the
    // editor is simply closed.
    await openIssueModal(EditorIssueStatus.WorkspaceFileUnavailable, false);
    await closeEditorSession();
    return;
  }

  if (reason === 'confined') {
    // Single action: save the document locally (a plain write: the file is
    // confined, nothing would be synchronized anyway) and close the editor.
    // Reopening the file will then land in offline mode (see `loadEditor`).
    const role = await openIssueModal(EditorIssueStatus.WorkspaceFileConfined, false);
    if (role === MsModalResult.Confirm) {
      const documentContent = await exportCurrentDocument();
      // The user explicitly asked for the document to be saved: if it could
      // not be exported or written, say so instead of closing silently.
      if (documentContent === undefined || !(await saveToWorkspaceById(documentContent))) {
        await showSaveFailureAlert();
      }
    }
    await closeEditorSession();
    return;
  }

  // The file has been deleted: loop until the user either saves the document
  // to a new location or gives up (the location picker can be cancelled,
  // e.g. after a mis-click, without losing the document).
  for (;;) {
    const role = await openIssueModal(EditorIssueStatus.WorkspaceFileDeleted, false);
    if (role !== MsModalResult.Confirm) {
      break;
    }
    if (await saveDocumentToNewLocation()) {
      break;
    }
  }
  await closeEditorSession();
}

// Ends the document session and leaves the editor: the host notifies the
// editics server of the leave (collaborative mode only, by sending a `close`
// client event) before the host page is torn down with the navigation away.
async function closeEditorSession(): Promise<void> {
  stopWorkspaceFileMonitor();
  await session?.closeSession();
  session?.controller.abort();
  session = undefined;
  await routerGoBack();
}

// Exports the document's current state (saved or not), converted back to the
// file's original office format: the editor is still alive behind the dialogs
// of `handleWorkspaceFileInvalid`, so this covers everything typed so far.
async function exportCurrentDocument(): Promise<Uint8Array | undefined> {
  try {
    return await session?.exportDocument();
  } catch (e: unknown) {
    window.nativeAPI.log('error', `Cannot export the document: ${String(e)}`);
    return undefined;
  }
}

// Saves the document content into the workspace file it was opened from, by
// entry ID (the file may have been moved since it was opened): a plain
// write, unlike the editics persist (no dedicated origin, no synchronization
// round: the file is confined, it is excluded from the synchronization
// anyway).
async function saveToWorkspaceById(data: Uint8Array): Promise<boolean> {
  const workspaceHandle = contentInfo.workspaceHandle;
  const fdResult = await openFileById(workspaceHandle, contentInfo.entryId, { write: true, truncate: true });
  if (!fdResult.ok) {
    window.nativeAPI.log('error', `Cannot open the workspace file for writing: ${JSON.stringify(fdResult.error)}`);
    return false;
  }
  try {
    const writeResult = await writeFile(workspaceHandle, fdResult.value, 0, data);
    if (!writeResult.ok) {
      window.nativeAPI.log('error', `Cannot write the workspace file: ${JSON.stringify(writeResult.error)}`);
      return false;
    }
    return true;
  } finally {
    await closeFile(workspaceHandle, fdResult.value);
  }
}

// Asks the user for a new location and saves the document's current state
// there as a new file. Resolves false when the user cancelled the location
// picker or when the save failed (the caller then re-offers the choice).
async function saveDocumentToNewLocation(): Promise<boolean> {
  const workspaceHandle = contentInfo.workspaceHandle;
  // Start the picker at the file's original parent folder (the file itself is
  // gone, its parent is most likely still around).
  const startingPath = await Path.parent(contentInfo.path);
  const modal = await modalController.create({
    component: FolderSelectionModal,
    canDismiss: true,
    componentProps: {
      title: 'fileEditors.workspaceFile.saveAsTitle',
      startingPath,
      workspaceHandle,
      allowStartingPath: true,
      okButtonLabel: 'fileEditors.actions.saveHere',
    },
  });
  await modal.present();
  const { data, role } = await modal.onWillDismiss();
  await modal.dismiss();
  if (role !== MsModalResult.Confirm || typeof data !== 'string') {
    return false;
  }
  const folderPath = data as FsPath;

  const documentContent = await exportCurrentDocument();
  if (documentContent === undefined) {
    await showSaveFailureAlert();
    return false;
  }

  // Best effort naming: keep the original file name, suffixing it if the
  // target location already has an entry with that name (e.g. `report.docx`
  // -> `report (2).docx`).
  const targetPath = await resolveAvailablePath(workspaceHandle, folderPath);
  if (targetPath === undefined) {
    await showSaveFailureAlert();
    return false;
  }

  const createResult = await createFile(workspaceHandle, targetPath);
  if (!createResult.ok) {
    window.nativeAPI.log('error', `Cannot create the file: ${JSON.stringify(createResult.error)}`);
    await showSaveFailureAlert();
    return false;
  }
  const fdResult = await openFile(workspaceHandle, targetPath, { write: true });
  if (!fdResult.ok) {
    window.nativeAPI.log('error', `Cannot open the new file for writing: ${JSON.stringify(fdResult.error)}`);
    await showSaveFailureAlert();
    return false;
  }
  try {
    const writeResult = await writeFile(workspaceHandle, fdResult.value, 0, documentContent);
    if (!writeResult.ok) {
      window.nativeAPI.log('error', `Cannot write the new file: ${JSON.stringify(writeResult.error)}`);
      await showSaveFailureAlert();
      return false;
    }
    return true;
  } finally {
    await closeFile(workspaceHandle, fdResult.value);
  }
}

// Resolves the path of a new file named after the edited one in `folderPath`,
// suffixing the name (`report.docx` -> `report (2).docx`) while an entry with
// the candidate name already exists. Resolves `undefined` if no name could be
// found (e.g. 100 taken candidates, or the stat keeps failing).
async function resolveAvailablePath(workspaceHandle: WorkspaceHandle, folderPath: FsPath): Promise<FsPath | undefined> {
  const { fileName, extension } = contentInfo;
  for (let attempt = 1; attempt <= 100; attempt++) {
    const candidateName =
      attempt === 1
        ? fileName
        : extension !== '' && fileName.toLowerCase().endsWith(`.${extension.toLowerCase()}`)
          ? (`${fileName.slice(0, -(extension.length + 1))} (${attempt}).${extension}` as EntryName)
          : (`${fileName} (${attempt})` as EntryName);
    const candidatePath = await Path.join(folderPath, candidateName);
    const statResult = await entryStat(workspaceHandle, candidatePath);
    if (!statResult.ok) {
      // The name is available (`EntryNotFound`; any other error would fail
      // the file creation just the same, so it is fine to return the path).
      return candidatePath;
    }
  }
  return undefined;
}

async function showSaveFailureAlert(): Promise<void> {
  const modal = await modalController.create({
    component: MsAlertModal,
    canDismiss: true,
    componentProps: {
      title: 'fileEditors.workspaceFile.saveFailedTitle',
      theme: MsReportTheme.Error,
      message: 'fileEditors.workspaceFile.saveFailedMessage',
    },
  });
  await modal.present();
  await modal.onWillDismiss();
  await modal.dismiss();
}

// Maps the save states reported by the OnlyOffice service onto the states
// displayed by the file handler topbar.
function mapSaveState(state: EditicsSaveState): SaveState {
  switch (state) {
    case EditicsSaveState.Unsaved:
      return SaveState.Unsaved;
    case EditicsSaveState.Saving:
      return SaveState.Saving;
    case EditicsSaveState.Saved:
      return SaveState.Saved;
    case EditicsSaveState.Error:
      return SaveState.Error;
  }
}

// Ends the loading with the error placeholder: without this the loading
// overlay would spin forever (the editor frame is never shown).
function failToOpenEditor(): void {
  error.value = 'fileEditors.errors.titles.frameLoadFailed';
  showErrorTips.value = true;
  loadFinished.value = true;
  emits('fileError');
}

async function loadEditor(documentType: EditicsDocumentTypes): Promise<void> {
  const workspaceHandle = getWorkspaceHandle();

  if (!workspaceHandle) {
    window.nativeAPI.log('error', 'Cannot retrieve workspace handle');
    failToOpenEditor();
    return;
  }
  if (!editorFrame.value) {
    window.nativeAPI.log('error', 'Cannot get the iframe element');
    failToOpenEditor();
    return;
  }
  if (!userInfo) {
    window.nativeAPI.log('error', 'Cannot retrieve user info');
    failToOpenEditor();
    return;
  }
  frameReady.value = false;
  if (session) {
    session.controller.abort();
    session = undefined;
  }

  // Collaborative edition is the default, but it needs the editics server to be
  // online: when it isn't, we let the user choose between going back or editing offline.
  // The offline-only mode (i.e. not as a fallback) is used for:
  // - Read only document: Archived workspace or file history.
  // - `PARSEC_APP_EDITICS_MODE=offline` environ variable is set
  // The offline-only mode can also be forced through the `PARSEC_APP_EDITICS_MODE`
  // environment variable (in which case no dialog is shown).
  let collaborative: EditicsCollaborativeOptions | undefined = undefined;
  const workspaceInfoResult = await getWorkspaceInfo(workspaceHandle);
  const isArchived = workspaceInfoResult.ok && workspaceInfoResult.value.isArchived;
  if (Env.getEditicsMode() === 'collaborative' && !contentInfo.timestamp) {
    if (isArchived) {
      // File from archived workspace could in theory be opened in collaborative
      // mode, however there is not much to gain from it since only viewers are
      // allowed.
      window.nativeAPI.log('info', 'Editics: archived workspace, opening the document in offline mode');
    } else if (contentInfo.isConfined) {
      // A confined file is excluded from the synchronization: nobody else sees
      // it (it may even not exist in their workspace at all), so collaborative
      // editing is pointless (and the workspace persist could never synchronize
      // the document state to the other participants).
      window.nativeAPI.log('info', 'Editics: confined file, opening the document in offline mode');
    } else {
      const clientInfo = await getClientInfo();
      if (!clientInfo.ok || !clientInfo.value.isServerOnline) {
        if (!(await askOpenInOfflineMode())) {
          emits('fileError');
          await routerGoBack();
          return;
        }
      } else {
        const preparedSession = await editicsPrepareDocumentSession(workspaceHandle, contentInfo.path);
        if (!preparedSession.ok) {
          window.nativeAPI.log('error', `Cannot prepare the editics document session: ${JSON.stringify(preparedSession.error)}`);
          failToOpenEditor();
          return;
        }
        if (preparedSession.value.editicsServerUrl === null) {
          // Fall back on the offline mode (no editics server provided by the
          // server configuration, hence editics is disabled server-side).
          window.nativeAPI.log('warn', 'Editics: no editics server configured on the server, falling back on the offline mode');
        } else {
          collaborative = {
            serverUrl: preparedSession.value.editicsServerUrl,
            organizationId: preparedSession.value.organizationId,
            realmId: preparedSession.value.realmId,
            documentId: preparedSession.value.documentId,
          };
        }
      }
    }
  } else if (contentInfo.timestamp) {
    // Older version of a file should under no condition be opened in collaborative
    // mode as it would conflict with other clients trying to open the current
    // version of the file!
    window.nativeAPI.log('info', 'Editics: workspace history, opening the document in offline mode');
  }

  const editicsIframeOrigin = getEditicsIframeOrigin(
    // If not in collaborative mode, the editics server is only needed in web to
    // load the editor pages (and for this any editics server instance will do,
    // so we just take the first one available).
    collaborative !== undefined ? collaborative.serverUrl : (userInfo.serverOrganizationConfig.editicsServerUrls?.[0] ?? null),
  );
  // This should only occur if no editics server is configured and we are in web release
  if (editicsIframeOrigin === undefined) {
    window.nativeAPI.log('error', 'Editics: no editics server available, cannot open the document');
    failToOpenEditor();
    return;
  }

  session = await openDocument(
    {
      documentName: contentInfo.fileName,
      documentExtension: contentInfo.extension,
      documentType,
      authorLabel: userInfo.humanHandle.label,
      authorId: userInfo.deviceId,
      mode: readOnly || contentInfo.timestamp ? 'view' : 'edit',
      locale: longLocaleCodeToShort(I18n.getLocale()),
      theme: getEditorTheme(),
      collaborative,
      editicsIframeOrigin,
    },
    // Content is loaded lazily by the host frame request; if it fails,
    // the error flows back as `oo-event-error` -> onError.
    async (): Promise<Uint8Array | undefined> => await getFileContent(workspaceHandle, contentInfo.path, contentInfo.timestamp),
    {
      onAppReady: (): void => {
        appReady.value = true;
      },
      onImportFromUrlUnavailable: async (): Promise<void> => {
        await openIssueModal(EditorIssueStatus.ImportFromUrlUnavailable, false);
      },
      onDocumentReady: (): void => {
        window.nativeAPI.log('info', 'OnlyOffice editor is ready and document loaded successfully');
        appReady.value = true;
        if (readyTimeoutId) {
          clearTimeout(readyTimeoutId);
          readyTimeoutId = undefined;
        }
        loadFinished.value = true;
        emits('fileLoaded');
      },
      // The editor iframe asks us to persist the document (it has no
      // workspace access itself): convert the OnlyOffice native serialization
      // back to the file's office format and write it to the workspace.
      onSave: async (data: Uint8Array): Promise<void> => {
        await saveToWorkspace(workspaceHandle, data);
      },
      onSaveStateChange: (state: EditicsSaveState): void => {
        if (workspaceFileInvalidHandled) {
          // The invalid workspace file handling is already closing the editor
          // (see `handleWorkspaceFileInvalid`): ignore the state changes, the
          // save indicator is hidden and the autosave has been cancelled.
          return;
        }
        if (autoSaveTimeoutId) {
          clearTimeout(autoSaveTimeoutId);
          autoSaveTimeoutId = undefined;
        }
        if (state === EditicsSaveState.Unsaved || state === EditicsSaveState.Error) {
          autoSaveTimeoutId = setTimeout(save, AUTOSAVE_INTERVAL);
        }
        emits('onSaveStateChange', mapSaveState(state));
      },
      // The collaborative persist raced with a deletion/confinement of the
      // workspace file (the monitor usually catches it first): fall into the
      // same handling as the monitor detection.
      onWorkspaceFileInvalid: (reason: 'deleted' | 'confined'): void => {
        void handleWorkspaceFileInvalid(reason);
      },
      onError: async (err: unknown): Promise<void> => {
        appReady.value = true;
        error.value = 'fileViewers.errors.titles.genericError';
        showErrorTips.value = true;

        if (err instanceof EditicsError) {
          window.nativeAPI.log('info', `Failed to load OnlyOffice: ${err}`);
          switch (err.code) {
            case EditicsErrorCodes.FrameLoadFailed:
            case EditicsErrorCodes.FrameNotLoaded:
              error.value = 'fileEditors.errors.titles.frameLoadFailed';
              break;
            case EditicsErrorCodes.EventError:
              window.nativeAPI.log('error', `Unhandled event error: ${err.details}`);
              break;
          }
        } else {
          window.nativeAPI.log('error', `Unhandled error: ${err}`);
        }
        emits('fileError');
        loadFinished.value = true;
      },
    },
    editorFrame.value,
  );
  sessionIsCollaborative = collaborative !== undefined;
  frameReady.value = true;

  // Watch the workspace file backing the document session: it can be deleted
  // or become confined while the editor is open (see `checkWorkspaceFile`).
  // A file opened from the workspace history is not monitored: it is a
  // read-only snapshot of a past version, its liveness in the current
  // workspace is irrelevant.
  if (!contentInfo.timestamp) {
    startWorkspaceFileMonitor();
  }

  // Give the user the option to keep waiting rather than silently doing nothing if the
  // document takes too long to load. The e2e tests manage their own waits and skip the
  // timeout modal entirely (it would otherwise pop up while the editor assets are still
  // loading and intercept the test's clicks).
  if ((window as any).TESTING !== true) {
    readyTimeoutId = setTimeout(() => {
      if (!loadFinished.value) {
        openTimeoutModal();
      }
    }, READY_TIMEOUT_MS);
  }
}

async function openIssueModal(status: EditorIssueStatus, redirectAfterDismiss = true): Promise<MsModalResult> {
  // Safety check: only show modal if we're still on the file handler/editor route
  if (!currentRouteIs(Routes.FileHandler) || (currentRouteIs(Routes.FileHandler) && getFileHandlerMode() !== FileHandlerMode.Edit)) {
    window.nativeAPI.log('info', 'Skipping modal - user navigated away from editor');
    return MsModalResult.Cancel;
  }
  if (await modalController.getTop()) {
    window.nativeAPI.log('warn', 'A modal is already opened, skipping...');
    return MsModalResult.Cancel;
  }

  const modal = await modalController.create({
    component: EditorIssueModal,
    cssClass: 'editor-issue-modal',
    componentProps: {
      status,
      fileLoaded: loadFinished,
    },
    backdropDismiss: false,
  });

  await modal.present();
  const { role } = await modal.onWillDismiss();

  // Handle redirection if requested (default is true)
  if (redirectAfterDismiss) {
    await routerGoBack();
  }

  return role as MsModalResult;
}

async function askOpenInOfflineMode(): Promise<boolean> {
  const modal = await modalController.create({
    component: EditorIssueModal,
    cssClass: 'editor-issue-modal',
    componentProps: {
      status: EditorIssueStatus.CollaborativeUnavailable,
    },
    backdropDismiss: false,
  });
  await modal.present();
  const { role } = await modal.onWillDismiss();
  return role === MsModalResult.Confirm;
}

async function openTimeoutModal(): Promise<'wait' | 'close'> {
  const WAIT_TIMEOUT = 15000;

  if (loadFinished.value) {
    return 'close';
  }
  const role = await openIssueModal(EditorIssueStatus.LoadingTimeout, false);

  // If user clicks primary button (close/dismiss)
  if (role === MsModalResult.Confirm) {
    if (loadFinished.value) {
      return 'close';
    } else {
      window.nativeAPI.log('info', `User chose to wait, ask them again in ${WAIT_TIMEOUT}ms`);
      timeoutModalReAskId = setTimeout(() => {
        openTimeoutModal();
      }, WAIT_TIMEOUT);
      return 'wait';
    }
  } else if (role === MsModalResult.Cancel) {
    await routerGoBack();
    return 'close';
  }

  // Modal was dismissed (close button) - just close without navigating
  return 'close';
}

async function save(): Promise<boolean> {
  // Ask the editor to save now (its serialization goes through `onSave` →
  // saveToWorkspace above) and wait for the completion. Returns false when it
  // could not be saved, in which case the file handler asks the user whether
  // to discard the changes or stay (see FileHandler.vue checkSaved).
  if (!session) {
    return true;
  }
  return await session.save();
}

// Exports the document's current state (saved or not) to PDF. Throws an
// `EditicsError` if the conversion could not be performed.
async function convertToPdf(): Promise<Uint8Array> {
  if (!session || !loadFinished.value || error.value) {
    throw new EditicsError(EditicsErrorCodes.FrameNotLoaded);
  }
  return await session.convertToPdf();
}
</script>

<style scoped lang="scss">
.file-editor-container {
  // Fills what is left of the file handler layout below the topbar.
  flex: 1;
  min-height: 0;
  // The loading overlay is positioned over the whole editor area.
  position: relative;
}

.file-editor {
  display: block;
  width: 100%;
  height: 100%;
  background: ms.color('surface-base-default');
  border: none;
  user-select: none;
}

.file-editor-error {
  display: flex;
  flex-direction: column;
  gap: ms.spacing('gap-5xl');
  max-width: 32rem;
  margin: auto;
  justify-content: center;
  align-items: center;
  height: 100%;
}

.error-content {
  display: flex;
  flex-direction: column;
  width: 100%;
  gap: ms.spacing('gap-4xl');
  background: ms.color('surface-base-default');
  padding: ms.spacing('padding-4xl');
  border-radius: ms.radius('2xl');
  box-shadow: ms.shadow('light');

  &-text {
    display: flex;
    flex-direction: column;
    gap: ms.spacing('gap-2xl');

    &__title {
      @include ms.font('heading-h4');
      color: ms.color('text-base-heading');
    }

    &__message {
      @include ms.font('body-lg-regular');
      color: ms.color('text-base-description');
    }
  }

  &-buttons__item {
    width: 100%;
  }
}

.error-advices {
  border-top: ms.border('thin') solid ms.color('border-base-default');
  padding: ms.spacing('padding-5xl') ms.spacing('padding-3xl') ms.spacing('padding-3xl');
  display: flex;
  flex-direction: column;
  gap: ms.spacing('gap-3xl');

  &__title {
    @include ms.font('heading-h4');
    color: ms.color('text-base-heading');
  }

  &-list {
    padding-left: ms.spacing('padding-lg');
    list-style-type: circle;
    background: none;

    &__item {
      margin-bottom: 0.5rem;
      display: flex;
      align-items: center;
      gap: ms.spacing('gap-lg');
      color: ms.color('text-base-body');
      --background: none;
      @include ms.font('body-md-regular');

      .item-icon {
        color: ms.color('icon-neutral-default');
        flex-shrink: 0;
        margin-right: 0.5rem;
        font-size: 1rem;
      }
    }
  }
}

.loading-container {
  // Covers the editor frame until OnlyOffice's own loading UI can take
  // over: the overlay must not take part in the layout (the editor frame
  // otherwise gets shrunk to make room for it) and must be opaque (an
  // ancestor's background would otherwise show the half-loaded editor
  // through it).
  position: absolute;
  inset: 0;
  z-index: 10;
  background: ms.color('surface-base-page');
  display: flex;
  justify-content: center;
  align-items: center;
  flex-direction: column;
  user-select: none;
}

@keyframes LogoFadeIn {
  0% {
    opacity: 0;
  }
  100% {
    opacity: 1;
  }
}

.loading-content {
  display: flex;
  justify-content: center;
  align-items: center;
  flex-direction: column;
  width: fit-content;
  gap: ms.spacing('gap-lg');

  .logo-img {
    animation: LogoFadeIn 0.8s ease-in-out;
    width: 3.25rem;
    height: 3.25rem;
  }
}
</style>
