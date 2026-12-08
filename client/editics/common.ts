// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

import type OO from 'onlyoffice-editor';
import type {
  EditicsHostToParentMessage,
  EditicsOpenOptions,
  EditicsRpcConvertToPdfReply,
  EditicsRpcDocumentContentReply,
  EditicsRpcExportDocumentReply,
  EditicsRpcImageReply,
  EditicsRpcSaveReply,
} from './parent_host_api';

// `__EDITICS_ONLYOFFICE_BASE__` & `__EDITICS_X2T_BASE__` are build-time
// constants injected by the `editics-build-time-paths` plugin (see
// `scripts/vite_plugin_editics.ts`): they point to the versioned OnlyOffice
// asset folders (e.g. `onlyoffice/9.3.0.140-parsec0/`), in order to handle
// cache busting when upgrading the dependencies.
declare const __EDITICS_ONLYOFFICE_BASE__: string;
declare const __EDITICS_X2T_BASE__: string;
// Note `window.location.href`: the assets are resolved relative to the editics
// host page. This is needed for web release where the application is mounted
// below a `/client/` path prefix.
const ONLYOFFICE_API_URL = new URL(`${__EDITICS_ONLYOFFICE_BASE__}web-apps/apps/api/documents/api.js`, window.location.href).href;
const X2T_SCRIPT_URL = new URL(`${__EDITICS_X2T_BASE__}x2t.js`, window.location.href).href;

export const parentWindow = window.parent;

// The host page is served from a dedicated origin, so the parent (Parsec app)
// origin is provided by the parent in the URL.
function getParentOrigin(): string {
  const param = new URLSearchParams(window.location.hash.slice(1)).get('parentOrigin');
  if (!param) {
    throw new Error('Missing `parentOrigin` URL parameter');
  }
  // Normalize (and reject anything that is not a valid URL)
  return new URL(param).origin;
}

export const PARENT_ORIGIN = getParentOrigin();

export function postToParent(message: EditicsHostToParentMessage, transfer: Transferable[] = []): void {
  parentWindow.postMessage(message, PARENT_ORIGIN, transfer);
}

// Sends an RPC to the parent (see the `oo-rpc-*` messages in
// `parent_host_api.ts`) and resolves with the payload it posts back on the
// MessagePort transferred along with the message. The extra `transfer` list
// can be used to hand over payload buffers instead of copying them (the port
// is always transferred along with them).
export function rpcToParent<T>(request: EditicsHostToParentMessage, transfer: Transferable[] = []): Promise<T> {
  return new Promise((resolve) => {
    const channel = new MessageChannel();
    channel.port1.onmessage = (ev: MessageEvent<T>): void => {
      channel.port1.close();
      resolve(ev.data);
    };
    parentWindow.postMessage(request, PARENT_ORIGIN, [channel.port2, ...transfer]);
  });
}

// Safety net for the RPCs the host cannot wait on forever (e.g. the crypto
// requests, which block the document opening or the editor event flow):
// rejects with `message` when the parent did not answer within `timeoutMs`.
export function withRpcTimeout<T>(request: Promise<T>, timeoutMs: number, message: string): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout((): void => {
      reject(new Error(message));
    }, timeoutMs);
    request.then(
      (value) => {
        clearTimeout(timer);
        resolve(value);
      },
      (error) => {
        clearTimeout(timer);
        reject(error);
      },
    );
  });
}

function loadScript(src: string): Promise<void> {
  return new Promise(function (resolve, reject) {
    const script = document.createElement('script');
    script.src = src;
    script.onload = function () {
      resolve();
    };
    script.onerror = function () {
      reject(new Error(`Failed to load ${src}`));
    };
    document.head.appendChild(script);
  });
}

// --- x2t conversion ------------------------------------------------------
//
// OnlyOffice only supports its .bin internal format, so we use x2t to convert
// the document (e.g. docx -x2t-> bin for opening, then bin -x2t-> docx for saving).
//
// The conversion process produces two things:
// - The .bin file to be loaded by OnlyOffice.
// - Additional media files (e.g. images) that are referenced in the document. They
//   are referenced by name in the document (e.g. `foo.png`) and end up exported in
//   a `media` folder next to the .bin file.
//
// The `media` folder is kept in the in-memory file system, this is because it is
// needed whenever we convert back the document ot its original format (i.e.
// when saving the document).

interface X2TFileSystem {
  mkdir: (path: string) => void;
  writeFile: (path: string, data: Uint8Array | string) => void;
  readFile: (path: string) => Uint8Array;
  readdir: (path: string) => string[];
  unlink: (path: string) => void;
}

interface X2TModule {
  FS: X2TFileSystem;
  ccall: (name: string, returnType: string, argTypes: string[], args: unknown[]) => number;
  onRuntimeInitialized?: () => void;
}

// Type the interface exposed by `onlyoffice-x2t/x2t.js`
declare global {
  interface Window {
    // onlyoffice-x2t needs this global object for its own initialization.
    // Note the very generic name, this is because onlyoffice-x2t is just a
    // emscripten module without any wrapper.
    Module?: X2TModule;
  }
}

const NATIVE_EXTENSION = 'bin';
const X2T_FONTS_DIR = '/working/fonts';

let x2tModulePromise: Promise<X2TModule> | undefined;

function loadX2T(): Promise<X2TModule> {
  if (!x2tModulePromise) {
    x2tModulePromise = new Promise<X2TModule>((resolve, reject) => {
      const module = (window.Module = window.Module || ({} as X2TModule));
      module.onRuntimeInitialized = (): void => {
        module.FS.mkdir('/working');
        module.FS.mkdir('/working/media');
        module.FS.mkdir(X2T_FONTS_DIR);
        module.FS.mkdir('/working/themes');
        resolve(module);
      };
      loadScript(X2T_SCRIPT_URL).catch(reject);
    });
  }
  return x2tModulePromise;
}

function sanitizeFileName(name: string): string {
  const sanitized = name.replace(/[/\\?<>:*|"]/g, '');
  return sanitized || 'file';
}

interface ConversionParams {
  // The input is raw binary instead of base64 (e.g. the renderer stream
  // handed to `APP.downloadAs` for PDF exports).
  noBase64?: boolean;
  // Point x2t to the fonts directory (needed to render text, e.g. for PDF).
  useFontsDir?: boolean;
}

function runConversion(
  module: X2TModule,
  inputFileName: string,
  data: Uint8Array,
  outputFormat: string,
  conversionParams: ConversionParams = {},
): Uint8Array {
  const inputFilePath = `/working/${inputFileName}`;
  module.FS.writeFile(inputFilePath, data);

  const outputFileName = `${inputFileName}.${outputFormat}`;
  const outputFilePath = `/working/${outputFileName}`;
  const paramsFileName = '/working/params.xml';
  const params =
    '<?xml version="1.0" encoding="utf-8"?>' +
    '<TaskQueueDataConvert xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">' +
    `<m_sFileFrom>${inputFilePath}</m_sFileFrom>` +
    '<m_sThemeDir>/working/themes</m_sThemeDir>' +
    `<m_sFileTo>${outputFilePath}</m_sFileTo>` +
    `<m_bIsNoBase64>${conversionParams.noBase64 ? 'true' : 'false'}</m_bIsNoBase64>` +
    `${conversionParams.useFontsDir ? `<m_sFontDir>${X2T_FONTS_DIR}/</m_sFontDir>` : ''}` +
    '</TaskQueueDataConvert>';
  module.FS.writeFile(paramsFileName, params);

  try {
    const ret = module.ccall('main1', 'number', ['string'], [paramsFileName]);
    try {
      return module.FS.readFile(outputFilePath);
    } catch {
      throw new Error(`x2t conversion to ${outputFormat} produced no output (code ${ret})`);
    }
  } finally {
    // Clean up even on failure, so a failed conversion doesn't leave its files behind.
    // Additional medias in the document got extracted to `/working/media`.
    // We must keep this directory since it will be used when converting back the
    // document to its original format (i.e. when saving the document).
    for (const path of [paramsFileName, inputFilePath, outputFilePath]) {
      try {
        module.FS.unlink(path);
      } catch {
        // Not created (e.g. no output on failure)
      }
    }
  }
}

async function convertToNativeFormat(data: Uint8Array, fileName: string): Promise<Uint8Array> {
  const module = await loadX2T();

  // The media of the document being converted are extracted into the x2t
  // virtual filesystem (see `collectMediaFiles` below): start fresh so a
  // document opened after another one in the same host page cannot pick up
  // the media of its predecessor.
  resetMediaFiles(module);

  const safeName = sanitizeFileName(fileName);
  const nativeContent = runConversion(module, safeName, data, NATIVE_EXTENSION);

  collectMediaFiles(module);
  return nativeContent;
}

// --- document media (images) ---------------------------------------------
//
// Converting a document to the native .bin format makes x2t extract its
// embedded media files (images) next to the output file, under `media/`:
// the .bin itself only references them by name (e.g. `image1.png`). The
// editor asks for a loadable URL for each of those names through the
// `getImageURL` host hook (see `window.APP.getImageURL`), which we answer
// with a blob URL wrapping the bytes kept in memory.
//
// The files are also left in the x2t virtual filesystem so that converting
// the .bin back to the original document format on save re-embeds them.

const MEDIA_DIR = '/working/media';
// Media name (e.g. `image1.png`) -> content, as extracted by the last
// conversion to the native format.
const mediaFiles = new Map<string, Uint8Array>();
// Media name -> blob URL already handed to the editor (kept so that repeated
// requests for the same image reuse the same blob instead of leaking one
// per request).
const mediaUrls = new Map<string, string>();

const IMAGE_MIME_TYPES: Record<string, string> = {
  bmp: 'image/bmp',
  gif: 'image/gif',
  jpeg: 'image/jpeg',
  jpg: 'image/jpeg',
  png: 'image/png',
  svg: 'image/svg+xml',
  tif: 'image/tiff',
  tiff: 'image/tiff',
  webp: 'image/webp',
};

function mediaName(name: string): string {
  // The editor refers to the media files with their bare name, but be lenient
  // and accept the `media/`-prefixed form too.
  return name.startsWith('media/') ? name.slice('media/'.length) : name;
}

function imageMimeType(name: string): string {
  const extension = name.slice(name.lastIndexOf('.') + 1).toLowerCase();
  return IMAGE_MIME_TYPES[extension] ?? 'application/octet-stream';
}

// Drops the media of any previously converted document (both from the x2t
// virtual filesystem and from memory).
function resetMediaFiles(module: X2TModule): void {
  for (const name of module.FS.readdir(MEDIA_DIR)) {
    if (name !== '.' && name !== '..') {
      module.FS.unlink(`${MEDIA_DIR}/${name}`);
    }
  }
  mediaFiles.clear();
  for (const url of mediaUrls.values()) {
    URL.revokeObjectURL(url);
  }
  mediaUrls.clear();
}

// Keeps the media extracted by the conversion of the document being opened.
function collectMediaFiles(module: X2TModule): void {
  for (const name of module.FS.readdir(MEDIA_DIR)) {
    if (name === '.' || name === '..') {
      continue;
    }
    try {
      mediaFiles.set(name, module.FS.readFile(`${MEDIA_DIR}/${name}`));
    } catch {
      // Unreadable entry (should not happen): skip it, the editor will just
      // render the corresponding image as unloaded.
    }
  }
}

// The media collected by the last conversion to the native format (see
// `collectMediaFiles`), as archive entries: this is what the collaborative
// mode uploads to (or injects from) the edition session alongside the .bin.
export function getCollectedMediaFiles(): Array<[string, Uint8Array]> {
  return Array.from(mediaFiles.entries());
}

// `MockServer.getImageURL`: resolves a media name referenced by the document
// into a URL the editor can load. An empty string makes the editor fall back
// to loading the name directly as a URL, which is the right thing for the
// names that are already loadable as-is (e.g. the data: URLs of images
// inserted during the session).
function getMediaUrl(name: string): string {
  const key = mediaName(name);
  let url = mediaUrls.get(key);
  if (url === undefined) {
    const content = mediaFiles.get(key);
    if (content === undefined) {
      return '';
    }
    url = URL.createObjectURL(new Blob([content.slice()], { type: imageMimeType(key) }));
    mediaUrls.set(key, url);
    registerMediaUrl(key, url);
  }
  return url;
}

// The subset of the editor iframe's window we need to register media URLs
// (see `registerMediaUrl`).
interface EditorWindowWithUrlMaps {
  AscCommon?: {
    g_oDocumentUrls?: {
      addImageUrl?: (name: string, url: string) => void;
    };
  };
}

// Registers a media blob URL in the editor's URL maps (`g_oDocumentUrls`):
// the editor uses them to resolve media names into loadable URLs and, the
// other way around, to map an image URL back to its media name when
// serializing (e.g. so that an image referenced by its blob URL keeps its
// plain `image1.png` name in the saved document).
// This mirrors what the reference CryptPad integration does when serving
// an image.
function registerMediaUrl(key: string, url: string): void {
  const editorFrame = document.querySelector('iframe[name="frameEditor"]') as HTMLIFrameElement | null;
  const editorWindow = editorFrame?.contentWindow as EditorWindowWithUrlMaps | undefined;
  editorWindow?.AscCommon?.g_oDocumentUrls?.addImageUrl?.(key, url);
}

async function convertFromNativeFormat(data: Uint8Array, fileName: string, extension: string): Promise<Uint8Array> {
  if (extension === NATIVE_EXTENSION) {
    return data;
  }

  const module = await loadX2T();
  const safeName = `${sanitizeFileName(fileName)}.${NATIVE_EXTENSION}`;
  return runConversion(module, safeName, data, extension);
}

export { convertFromNativeFormat };

// Serializes the whole document to OnlyOffice's native wire format, or
// `undefined` if the editor cannot serialize it. Used by both the offline and
// collaborative persist flows.
export function serializeDocument(): Uint8Array | undefined {
  const api = getApi();
  const wire = api && typeof api.asc_nativeGetFile === 'function' ? api.asc_nativeGetFile() : undefined;
  return wire !== undefined ? new TextEncoder().encode(wire) : undefined;
}

export async function prepareDocumentContent(options: EditicsOpenOptions, documentContent: Uint8Array): Promise<Uint8Array> {
  if (documentContent.byteLength === 0) {
    throw new Error(`Cannot open an empty document: ${options.documentName}`);
  }
  if (options.documentExtension === NATIVE_EXTENSION) {
    return documentContent;
  }
  return convertToNativeFormat(documentContent, options.documentName);
}

// --- editor state --------------------------------------------------------

// Expose the OnlyOffice API globally since tests need to drive the editor
declare global {
  interface Window {
    ooDocEditor: OO.DocEditor | null;
    ooDocumentReady: boolean;
  }
}

window.ooDocEditor = null;
window.ooDocumentReady = false;

function getApi(): OO.OOApi | null {
  return window.ooDocEditor ? window.ooDocEditor.getApi() : null;
}

// --- save protocol -------------------------------------------------------

// In-flight save tracking: used to signal the completion of a parent-requested
// save (`oo-rpc-request-save`) once the last save triggered by it settles.
let saveInflight = 0;
// Where the completion of the ongoing parent-requested save is posted, i.e.
// the port transferred with the `oo-rpc-request-save` message (see
// `onSaveRequest`); it is closed once the save settles.
let manualSavePort: MessagePort | undefined = undefined;
let lastSaveError: string | null = null;

// Signals the completion of the ongoing parent-requested save (if any) on
// its port.
function finishManualSave(success: boolean, error?: string, nothingToSave?: boolean): void {
  const port = manualSavePort;
  manualSavePort = undefined;
  if (port) {
    port.postMessage({ success, error, nothingToSave } satisfies EditicsRpcSaveReply);
    port.close();
  }
}

// Ask the parent window (only he has access to libparsec) to persist the document
function requestParentSave(bytes: Uint8Array): Promise<EditicsRpcSaveReply> {
  return rpcToParent({ command: 'oo-rpc-save', data: bytes });
}

// Actual save operation (the OnlyOffice editor called us with an export of the document)
async function onSaveBytes(binDocumentContent: Uint8Array, options: EditicsOpenOptions): Promise<void> {
  saveInflight += 1;
  lastSaveError = null;
  try {
    const documentContent = await convertFromNativeFormat(binDocumentContent, options.documentName, options.documentExtension);
    const result = await requestParentSave(documentContent);
    if (!result || result.success !== true) {
      lastSaveError = (result && result.error) || 'save failed';
    }
  } catch (e) {
    lastSaveError = String(e);
  } finally {
    saveInflight -= 1;
    if (manualSavePort !== undefined && saveInflight === 0) {
      finishManualSave(!lastSaveError, lastSaveError ?? undefined);
    }
  }
  if (lastSaveError) {
    throw new Error(lastSaveError);
  }
}

// The document currently opened by `openEditor` (there is at most one, see
// `openEditor`): the save flow needs its conversion options.
let currentOptions: EditicsOpenOptions | undefined = undefined;

// Collaborative mode only: the session tracking used by the save flow (see
// `onSaveRequest`). Registered by the collaborative host page through
// `setCollaborativeSessionTracking`.
export interface CollaborativeSession {
  // Whether the session has changes not persisted in the workspace file yet
  // (the editor's own "modified" state is not a valid indicator there, as
  // its changes are flushed to the session continuously).
  hasUnpersistedChanges: () => boolean;
  // Sends a `parsecRequestWorkspacePersist` client event to the editics
  // server: the persist round is then orchestrated by the server (it may
  // assign the persist to another participant), and completes through the
  // `parsecWorkspacePersisted` broadcast. The `oo-event-save-state` events
  // ('saving'/'saved'/'unsaved') emitted by the session drive the parent's
  // save indicator.
  requestWorkspacePersist: () => void;
  // Resolves the ongoing parent-requested save (see `onSaveRequest`): set by
  // the save flow before `requestWorkspacePersist`, invoked by the session
  // when the round settles (a success is only reported here when the
  // persisted broadcast covers our state, otherwise the parent's save
  // request times out on its own side).
  onPersistSettled?: (success: boolean) => void;
  // The document finished loading: a workspace persist assignment received
  // while the document was still loading is held until then (see
  // `CollaborativeEditicsServer.handleAssignWorkspacePersist`).
  onDocumentReady: () => void;
  // The editor's own dirty state changed (its changes not yet flushed to the
  // session are not covered by the persist tracking): the session recomputes
  // the save state.
  onEditorModifiedChanged: () => void;
  close: () => void;
  // Resolves once the `close` client event has been sent to the editics server
  // (see `CollaborativeEditicsServer.waitForClose`).
  waitForClose: () => Promise<void>;
}
let collaborativeSession: CollaborativeSession | undefined = undefined;

export function setCollaborativeSessionTracking(session: CollaborativeSession): void {
  collaborativeSession = session;
}
export function getCollaborativeSession(): CollaborativeSession | undefined {
  return collaborativeSession;
}

export function onSaveRequest(port: MessagePort): void {
  const reply = (payload: EditicsRpcSaveReply): void => {
    port.postMessage(payload);
    port.close();
  };
  if (!window.ooDocEditor || !window.ooDocumentReady) {
    // Nothing editable was ever opened (or it failed to).
    reply({ success: true, nothingToSave: true });
    return;
  }
  const api = getApi();
  const modified = api && typeof api.isDocumentModified === 'function' ? api.isDocumentModified() : true;
  if (currentOptions?.collaborative !== undefined) {
    // Collaborative mode: the workspace persist is orchestrated by the editics
    // server (the server decides who persists, so that the participants don't
    // concurrently export redundant - and manifest conflicting - versions of
    // the document, see the `parsec*WorkspacePersist*` events). The editor's
    // own "modified" state only tells whether it has changes not flushed to
    // the session yet, while the workspace file must be persisted whenever
    // the session accumulated changes.
    if (!modified && !collaborativeSession?.hasUnpersistedChanges()) {
      reply({ success: true, nothingToSave: true });
      return;
    }
    if (!collaborativeSession) {
      reply({ success: false, error: 'no collaborative session' });
      return;
    }
    // The server may assign the persist to another participant: the round
    // completes through the `parsecWorkspacePersisted` broadcast, which the
    // session turns into `onPersistSettled` (or the parent's own save request
    // times out if the round fails, since the server doesn't broadcast
    // failures). Don't close the port here, the session resolves it.
    manualSavePort = port;
    collaborativeSession.onPersistSettled = (success: boolean): void => {
      collaborativeSession!.onPersistSettled = undefined;
      finishManualSave(success, success ? undefined : 'the workspace persist failed');
    };
    collaborativeSession.requestWorkspacePersist();
  } else {
    // Offline mode: goes through the wrapped `api.asc_Save`: serializeBinary
    // -> onSave(bytes) -> parent write -> editor save handshake.
    if (!modified) {
      reply({ success: true, nothingToSave: true });
      return;
    }
    manualSavePort = port;
    window.ooDocEditor.save();
  }
}

// --- image insertion -------------------------------------------------------
//
// When the user inserts an image into the document, the editor calls the
// `AddImage` host hook (see `window.APP.AddImage`). The file lives in the
// Parsec workspace, which only the parent can read (libparsec), so the host
// asks the parent to prompt for the workspace-absolute path of the file (e.g.
// `/foo/bar.png`) and to load its content. Once received, the content is
// handed to the editor as a data URL so it doesn't need to fetch anything.

function requestParentImage(): Promise<{ fileName?: string; data: Uint8Array }> {
  return rpcToParent<EditicsRpcImageReply>({ command: 'oo-rpc-insert-image' }).then((reply) => {
    if (reply.data !== undefined) {
      return { fileName: reply.fileName, data: reply.data };
    }
    throw new Error(reply.error ?? 'no image data');
  });
}

function bytesToDataUrl(bytes: Uint8Array, fileName?: string, mimeType?: string): string {
  if (!mimeType) {
    mimeType = fileName ? imageMimeType(fileName) : 'application/octet-stream';
  }
  return `data:${mimeType};base64,${bytes.toBase64()}`;
}

// --- PDF conversion --------------------------------------------------------
//
// The parent asks for a PDF export of the document's current state.
// Only one conversion runs at a time: a request received while another
// one is in progress is rejected.
//
// We ask the editor to "download as" PDF: it lays out the pages itself and hands
// the resulting renderer stream to `APP.downloadAs`, which x2t then turns
// into a PDF.
const PDF_EXPORT_TIMEOUT_MS = 15000;

let pdfConversionInProgress = false;

// The export waiting for the editor to call `APP.downloadAs` (or `APP.downloadAsError`).
interface PendingPdfExport {
  resolve: (dataContainer: OO.OOHostDataContainer) => void;
  reject: (error: unknown) => void;
}
let pendingPdfExport: PendingPdfExport | undefined;

// Takes the pending export, so that it's settled only once.
function takePendingPdfExport(): PendingPdfExport | undefined {
  const pending = pendingPdfExport;
  pendingPdfExport = undefined;
  return pending;
}

// The subset of the editor iframe's window used by the PDF conversion.
interface EditorWindow {
  // To trigger a download-as
  Asc?: {
    asc_CDownloadOptions?: new (fileType: number) => unknown;
    c_oAscFileType?: Record<string, number>;
  };
  // To access the fonts loaded by the editor
  AscFonts?: {
    g_font_files?: Array<{ Id: string; Status: number; stream_index: number }>;
    g_fonts_streams?: Array<EditorFontStream | undefined>;
    GetUint8ArrayFromPointer?: (pointer: number, size: number) => Uint8Array;
  };
}

// A font file content, as stored by the editor in `AscFonts.g_fonts_streams`.
type EditorFontStream =
  // Loaded but not used yet (`AscFonts.FontStream`)
  | { asc_marker?: undefined; data: Uint8Array; size: number }
  // Once used, the content is moved into the font engine's wasm memory and
  // `data` becomes a pointer in it.
  | { asc_marker: true; data: number; len: number };

function getEditorWindow(): EditorWindow | null {
  return (document.querySelector<HTMLIFrameElement>('iframe[name="frameEditor"]')?.contentWindow as EditorWindow | null) ?? null;
}

// Asks the editor to lay out the document for PDF and resolves with the
// resulting renderer stream.
function exportRendererStream(): Promise<Uint8Array> {
  return new Promise((resolve, reject) => {
    const api = getApi();
    const asc = getEditorWindow()?.Asc;
    const fileType = asc?.c_oAscFileType?.PDF;
    if (!api || typeof api.asc_DownloadAs !== 'function' || !asc?.asc_CDownloadOptions || fileType === undefined) {
      reject(new Error('editor does not support PDF export'));
      return;
    }

    // `asc_DownloadAs` starts a blocking action (the editor shows a "Downloading
    // document" modal). The editor ends it itself, whether the export succeeds
    // (`APP.downloadAs` calling back `cb(null)`) or fails (reported through
    // `APP.downloadAsError`, see our sdkjs fork).
    // The timeout is only a safety net in case the editor never answers.
    const timer = setTimeout(() => {
      takePendingPdfExport()?.reject(new Error('editor did not export the document'));
    }, PDF_EXPORT_TIMEOUT_MS);

    pendingPdfExport = {
      resolve: (dataContainer): void => {
        clearTimeout(timer);
        const data = dataContainer.data;
        if (ArrayBuffer.isView(data)) {
          resolve(new Uint8Array(data.buffer, data.byteOffset, data.byteLength));
        } else {
          reject(new Error(`unexpected export data (${Object.prototype.toString.call(data)})`));
        }
      },
      reject: (error): void => {
        clearTimeout(timer);
        reject(error);
      },
    };

    try {
      (api.asc_DownloadAs as (options: unknown) => void)(new asc.asc_CDownloadOptions(fileType));
    } catch (e: unknown) {
      // The export crashed synchronously (e.g. while laying out an image). The
      // editor already reported it through `APP.downloadAsError`, this only
      // covers errors thrown before the export started.
      takePendingPdfExport()?.reject(e);
    }
  });
}

// Called by the editor (`APP.downloadAs`) once `asc_DownloadAs` has serialized the document.
function onDownloadAs(dataContainer: OO.OOHostDataContainer, cb: (result: null) => void): void {
  const pending = takePendingPdfExport();
  // Hand the data over before ending the editor's action
  if (pending) {
    pending.resolve(dataContainer);
  } else {
    // Not triggered by us (download-as is not available in the UI): ignore
    console.warn('Ignoring unexpected download-as from the editor');
  }
  // `null` ends the editor's blocking action without downloading anything.
  cb(null);
}

// Called by the editor (`APP.downloadAsError`) when `asc_DownloadAs` failed to
// serialize the document. The editor has already ended its blocking action.
function onDownloadAsError(error: unknown): void {
  const pending = takePendingPdfExport();
  if (pending) {
    pending.reject(error);
  } else {
    console.warn('Ignoring unexpected download-as error from the editor', error);
  }
}

// x2t needs the font files to render the text into the PDF: the renderer
// stream only references the fonts by name, and x2t looks them up among
// the files of its fonts directory.
//
// Rather than fetching them, we reuse the ones the editor has loaded to lay out
// the document.
// - `AscFonts.g_font_files` has one entry per font file listed in `AllFonts.js`,
//   `Status === 0` meaning the file is loaded,
// - `AscFonts.g_fonts_streams[stream_index]` holds its content.

// Fonts already written into the x2t filesystem by a previous conversion.
const x2tFonts = new Set<string>();

function getEditorFontContent(ascFonts: NonNullable<EditorWindow['AscFonts']>, stream: EditorFontStream): Uint8Array | undefined {
  let content: Uint8Array | undefined;
  if (stream.asc_marker) {
    content = ascFonts.GetUint8ArrayFromPointer?.(stream.data, stream.len);
  } else if (ArrayBuffer.isView(stream.data)) {
    content = stream.data.subarray(0, stream.size);
  }
  return content ? new Uint8Array(content) : undefined;
}

function copyEditorFontsToX2T(module: X2TModule): void {
  const ascFonts = getEditorWindow()?.AscFonts;
  const files = ascFonts?.g_font_files;
  const streams = ascFonts?.g_fonts_streams;
  if (!ascFonts || !files || !streams) {
    console.warn('Cannot access the editor fonts, the PDF will be missing text');
    return;
  }

  let copied = 0;
  for (const file of files) {
    if (file.Status !== 0 || file.stream_index < 0) {
      continue;
    }
    // e.g. `/fonts/arial.ttf` -> `arial.ttf`
    const name = file.Id.slice(file.Id.lastIndexOf('/') + 1);
    if (!name || x2tFonts.has(name)) {
      continue;
    }
    const stream = streams[file.stream_index];
    const content = stream ? getEditorFontContent(ascFonts, stream) : undefined;
    if (!content) {
      console.warn(`Cannot get the content of font ${file.Id}`);
      continue;
    }
    module.FS.writeFile(`${X2T_FONTS_DIR}/${name}`, content);
    x2tFonts.add(name);
    copied += 1;
  }
  console.debug(`Copied ${copied} font(s) to x2t, ${x2tFonts.size} available`);
}

async function convertToPdf(): Promise<Uint8Array> {
  const rendererStream = await exportRendererStream();
  const module = await loadX2T();
  copyEditorFontsToX2T(module);
  return runConversion(module, 'export.bin', rendererStream, 'pdf', { noBase64: true, useFontsDir: true });
}

export async function onConvertToPdfRequest(port: MessagePort): Promise<void> {
  // Always reply, so the parent's request never hangs.
  const reply = (payload: EditicsRpcConvertToPdfReply): void => {
    port.postMessage(payload);
    port.close();
  };
  if (!window.ooDocEditor || !window.ooDocumentReady) {
    reply({ error: 'document not ready' });
    return;
  }
  if (pdfConversionInProgress) {
    reply({ error: 'conversion already in progress' });
    return;
  }
  pdfConversionInProgress = true;
  try {
    const data = await convertToPdf();
    reply({ data });
  } catch (e: unknown) {
    console.error('PDF conversion failed', e);
    reply({ error: String(e) });
  } finally {
    pdfConversionInProgress = false;
  }
}

// --- document export ------------------------------------------------------
//
// The parent asks for the document's current state converted back to the
// file's original office format (e.g. to save it to a new workspace location
// after the original file has been deleted, or to save it locally before
// closing the session of a file that has become confined). Unlike the save
// flows, this does not run the editor's save handshake: the exported bytes
// are simply handed back to the parent.

export async function onExportDocumentRequest(port: MessagePort): Promise<void> {
  // Always reply, so the parent's request never hangs.
  const reply = (payload: EditicsRpcExportDocumentReply): void => {
    port.postMessage(payload);
    port.close();
  };
  const options = currentOptions;
  if (!window.ooDocEditor || !window.ooDocumentReady || !options) {
    reply({ error: 'document not ready' });
    return;
  }
  try {
    const wire = serializeDocument();
    if (wire === undefined) {
      throw new Error('could not serialize the document');
    }
    const data = await convertFromNativeFormat(wire, options.documentName, options.documentExtension);
    reply({ data });
  } catch (e: unknown) {
    console.error('Document export failed', e);
    reply({ error: String(e) });
  }
}

// --- session close -------------------------------------------------------
//
// The parent orders the end of the session (e.g. the workspace file has been
// deleted or has become confined): notify the editics server of the leave
// (the `close` client event is sent by the collaborative session, the SSE
// stream teardown covers the rest). Resolves once the leave has been sent,
// so the parent can tear the host page down right after.

export async function closeSession(): Promise<void> {
  const session = collaborativeSession;
  if (!session) {
    return;
  }
  session.close();
  await session.waitForClose();
}

// --- editor dirty state (for the Parsec topbar save indicator) -----------

let lastModified = false;

function notifySaveState(): void {
  const api = getApi();
  const modified = api && typeof api.isDocumentModified === 'function' ? !!api.isDocumentModified() : false;
  if (modified === lastModified) {
    return;
  }
  lastModified = modified;
  postToParent({ command: 'oo-event-save-state', state: modified ? 'unsaved' : 'saved' });
}

// Whether the editor has changes not flushed to the session yet. In
// collaborative mode the save state combines this with the session's own
// persist tracking (the editor's changes are only counted once flushed to
// the session, see `CollaborativeEditicsServer`).
export function isDocumentModified(): boolean {
  const api = getApi();
  return api && typeof api.isDocumentModified === 'function' ? !!api.isDocumentModified() : false;
}

function trackSaveState(options: EditicsOpenOptions): void {
  const api = getApi();
  if (!api) {
    return;
  }
  if (options.collaborative !== undefined) {
    // Collaborative mode: the save state is driven by the workspace persist
    // (see `CollaborativeSession`), but the editor's own dirty state is
    // still an input of it: notify the session when it changes.
    if (typeof api.attachEvent === 'function') {
      api.attachEvent('asc_onDocumentModifiedChanged', () => collaborativeSession?.onEditorModifiedChanged());
    }
    return;
  }
  // Offline mode: the save state is the editor's own dirty state.
  // Immediate updates where the editor fires the event. NB: not every
  // build/path does (the cell editor in particular doesn't fire it when adding
  // a worksheet), hence the polling fallback below.
  if (typeof api.attachEvent === 'function') {
    api.attachEvent('asc_onDocumentModifiedChanged', notifySaveState);
  }
  // Polling fallback: query the editor's own dirty state periodically.
  // The topbar indicator is not latency-critical, 1s is plenty.
  setInterval(notifySaveState, 1000);
}

// --- editor start --------------------------------------------------------

// CSS code to hide the "File > Advanced Settings" panel.
const HIDE_ADVANCED_SETTINGS_CSS = '#fm-btn-settings, #slot-btn-interface-theme { display: none !important; }';

function getUiTheme(theme: EditicsOpenOptions['theme']): string {
  return theme === 'dark' ? 'theme-dark' : 'theme-classic-light';
}

// Applies a new theme, e.g. received from the parent through `oo-event-set-theme`
export function setTheme(theme: EditicsOpenOptions['theme']): void {
  const editorFrame = document.querySelector('iframe[name="frameEditor"]') as HTMLIFrameElement | null;
  const editorWindow = editorFrame?.contentWindow as any | undefined;
  editorWindow?.Common?.UI?.Themes?.setTheme?.(getUiTheme(theme));
}

//
// Importing content from a URL (e.g. "Insert image > From URL") is not
// supported.
interface UrlDialogStub {
  on: () => UrlDialogStub;
  show: () => UrlDialogStub;
  close: () => void;
}

function disableImportFromUrl(): void {
  const editorWindow = getEditorWindow() as { Common?: { Views?: object } } | null;
  const views = editorWindow?.Common?.Views;
  if (!views) {
    console.warn('Cannot access the editor views, import from URL is not disabled');
    return;
  }
  function ImportFromUrlDialogStub(): UrlDialogStub {
    const stub: UrlDialogStub = {
      on: () => stub,
      show: () => {
        postToParent({ command: 'oo-event-import-from-url-unavailable' });
        return stub;
      },
      close: () => {},
    };
    return stub;
  }
  Object.defineProperty(views, 'ImageFromUrlDialog', {
    get: () => ImportFromUrlDialogStub,
    set: () => {},
    configurable: true,
  });
}

function buildConfig(options: EditicsOpenOptions): OO.DocEditorConfig {
  const offline = options.collaborative === undefined;
  return {
    offline,
    // SDK's periodic autosave (this value is only tested against zero, it is not an interval).
    // - Offline: disabled as the saves are driven by the parent.
    // - Collaborative mode: must stay enabled as it is what sends the local changes
    //   to the server and broadcasts the cursor.
    autosave: offline ? 0 : 1,
    width: '100%',
    height: '100%',
    documentType: options.documentType,
    document: {
      title: options.documentName,
      // A truthy placeholder URL: the vanilla `_checkConfigParams` rejects an
      // empty one. It is never fetched: the document bytes come from
      // `loadBinary()` below.
      url: 'parsec://editics-document',
      permissions: {
        edit: options.mode === 'edit',
        // TODO: Download-as / print would need an x2t conversion by the host (see
        // the deferred save-as work). Keep them hidden for now.
        download: false,
        print: false,
      },
    },
    editorConfig: {
      mode: options.mode,
      lang: options.locale,
      user: {
        id: options.authorId,
        name: options.authorLabel,
      },
      customization: {
        compactHeader: false,
        chat: false,
        comments: false,
        help: false,
        about: false,
        feedback: false,
        anonymous: { request: false },
        uiTheme: getUiTheme(options.theme),
      },
    },
    events: {
      onAppReady: function () {
        disableImportFromUrl();
        postToParent({ command: 'oo-event-app-ready' });
      },
      onDocumentReady: function () {
        window.ooDocumentReady = true;
        trackSaveState(options);
        // A workspace persist assignment may be held until the document is
        // ready (see `CollaborativeEditicsServer.handleAssignWorkspacePersist`).
        collaborativeSession?.onDocumentReady();
        postToParent({ command: 'oo-event-document-ready' });
      },
      // The wrapper serializes the whole document and calls this hook on
      // every `asc_Save` (i.e. every tick of the collaborative autosave loop
      // while the user is typing!): only the offline mode uses it, where
      // `asc_Save` is only ever called for a manual save (the loop is
      // disabled, see `autosave` above). The collaborative mode persists
      // through `onSaveRequest` instead (see the comment there).
      ...(offline && {
        onSave: async function (bytes: Uint8Array) {
          await onSaveBytes(bytes, options);
        },
      }),
      onError: function (event: { data?: unknown }) {
        postToParent({
          command: 'oo-event-error',
          details: event && event.data !== undefined ? JSON.stringify(event.data) : String(event),
        });
      },
      // The editor asks the host page to reopen the document from scratch.
      // It is emitted in place of an error dialog when the co-authoring connection
      // was severed with a recoverable close code (e.g. `restore` code 4010: our
      // reconnection was refused because the document changed while we were away)
      // and the editor has no unsaved local changes (in which case the editor stays
      // in read-only mode without trying to reconnect to the server).
      onRequestRefreshFile: function (event: { data?: unknown }) {
        console.warn('Editor requested a document refresh, reloading the host page', event?.data ?? '');
        window.location.reload();
      },
    },
  };
}

// --- document content -----------------------------------------------------
//
// The parent is the only side with workspace access, so the document's
// content is fetched from it on demand: some flows never need the bytes at
// all (the collaborative mode reading the session's content), and the ones
// that do (the offline mode opening a document, the collaborative mode
// uploading the session's initial content) only need them once.

export function requestParentDocumentContent(): Promise<Uint8Array> {
  return rpcToParent<EditicsRpcDocumentContentReply>({ command: 'oo-rpc-get-document-content' }).then((reply) => {
    if (reply.data !== undefined) {
      return reply.data;
    }
    throw new Error(reply.error ?? 'no document content');
  });
}

// Loads a converted document (i.e. its .bin, along with the media files
// extracted during x2t conversion) into the editor: the media are injected
// into the x2t virtual filesystem and the in-memory media map first
// (overwriting any leftover of a conversion that was discarded, e.g. by the
// collaborative mode when the session already had a content), then the .bin
// is handed to the editor.
//
// Notes:
// - This helper is only used in collaborative mode.
// - The callers load a document at most once and always strictly after their awaited conversion.
export async function loadDocument(editor: OO.DocEditor, bin: Uint8Array, medias: Array<[string, Uint8Array]>): Promise<void> {
  const module = await loadX2T();
  for (const [name, content] of medias) {
    module.FS.writeFile(`${MEDIA_DIR}/${name}`, content.slice());
    mediaFiles.set(name, content.slice());
  }
  editor.loadBinary(bin);
}

// `openEditor` is expected to be called only once since it loads OnlyOffice
// scripts and set global variables (e.g. `window.APP`, `window.ooDocEditor`).
export async function openEditor(
  options: EditicsOpenOptions,
  makeServer: (editor: OO.DocEditor) => Promise<OO.MockServer> | OO.MockServer,
): Promise<void> {
  currentOptions = options;

  await loadScript(ONLYOFFICE_API_URL);

  // 1. Create & initialize the editor

  // Clear the editor theme setting from the local storage since it has priority
  // over the configuration passed during init.
  // This is a defensive measure since this local storage attribute is only set when
  // the user manually sets a theme from the advanced settings, which are currently
  // disabled.
  localStorage.removeItem('ui-theme-id');

  const config = buildConfig(options);
  const editor = new window.DocsAPI.DocEditor('placeholder');
  const server = await makeServer(editor);
  window.APP = {
    // PDF print is not available, end the editor's action without doing anything
    printPdf: (_dataContainer, cb) => {
      cb(null);
    },
    // Used by the PDF conversion
    downloadAs: onDownloadAs,
    downloadAsError: onDownloadAsError,
    // Resolves the media names referenced by the document
    getImageURL: (name: string, callback: (url: string) => void) => {
      // The name can in fact be a self-containing data URL (i.e. `data:[<media-type>][;base64],<data>`).
      // This is typically the case when inserting a new image during the edition session.
      if (name.startsWith('data:')) {
        callback(name);
      } else {
        callback(getMediaUrl(name));
      }
    },

    AddImage: (callback: (res: { url: string; [key: string]: unknown }) => void, errorCallback: () => void) => {
      // The parent prompts for the path of a workspace file and loads it; the
      // editor gets a data URL so it doesn't have to fetch the file itself.
      requestParentImage().then(
        (reply) => {
          // Don't use `URL.createObjectURL` here: on document save, this URL is
          // persisted verbatim into the saved Editor.bin, then x2t only supports
          // data URL (and hence the image would vanish from the document).
          const url = bytesToDataUrl(reply.data, reply.fileName);
          callback({ url });
        },
        () => errorCallback(),
      );
    },

    UploadImageFiles: (
      files: File[],
      _documentId: string,
      _documentUserId: string,
      _jwt: string,
      callback: (err: number | null, urls: string[]) => void,
    ) => {
      Promise.all(
        Array.from(files).map(async (file) => bytesToDataUrl(new Uint8Array(await file.arrayBuffer()), file.name, file.type)),
      ).then(
        (urls) => callback(null, urls),
        () => callback(0, []),
      );
    },
  };
  await editor.init(config, server);
  window.ooDocEditor = editor;
  // Entirely hide the advanced settings, this is to avoid weird quirks with not
  // well tested configuration combinations (e.g. customizing the theme from there
  // conflicts with the theme selection from Parsec's own settings).
  // We might change this for a finer grain approach later on if some settings in
  // the advanced settings end up being really needed by end users.
  editor.injectCSS(HIDE_ADVANCED_SETTINGS_CSS);

  // 2. Load the document and start the actual edition

  // Without a license the editor idles in WaitAuth with no permissions and
  // never opens the document.
  editor.sendMessageToOO({
    type: 'license',
    license: {
      type: 3,
      mode: 0,
      rights: 1,
      buildVersion: '7.3.3',
      buildNumber: 8,
      light: false,
      branding: false,
      customization: false,
      liveViewerSupport: true,
      protectionSupport: true,
      isAnonymousSupport: true,
      advancedApi: false,
    },
  } satisfies OO.OOServerEventLicense);
}
