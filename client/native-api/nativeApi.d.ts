// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

// Contract between the Electron app (`client/electron`) and the page (`client/src`):
// - `NativeAPI` is what `electron/src/preload.ts` exposes as `window.nativeAPI`
//   (`src/main.ts` also provides a web implementation of it).
// - `WindowToPageEvents` lists the events Electron sends to the page.
//

export type LogLevel = 'debug' | 'info' | 'warn' | 'error';
export type LogSource = 'GUI' | 'libparsec';
export type ThemePreference = 'system' | 'light' | 'dark';
export type Theme = 'light' | 'dark';

export type SSOResult =
  { ok: true; value: { code: string; state: string } } | { ok: false; error: { error: string; description?: string } };

export interface ParsecMenuAction {
  type: 'action';
  label: string;
  accelerator?: string;
  // Either a page action (starts with `parsec-`, sent back with `parsec-menu-action-clicked`)
  // or an Electron menu role (e.g. `copy`).
  action?: string;
  children?: ParsecMenuItem[];
  disabled?: boolean;
  hidden?: boolean;
}

export interface ParsecMenuSeparator {
  type: 'separator';
}

export type ParsecMenuItem = ParsecMenuAction | ParsecMenuSeparator;

export type SSOResult =
  { ok: true; value: { code: string; state: string } } | { ok: false; error: { error: string; description?: string | null } };

// Event name -> arguments passed to the listener.
export interface WindowToPageEvents {
  'parsec-open-path-failed': [path: string, error: string];
  'parsec-update-availability': [updateAvailable: boolean, version?: string];
  'parsec-open-link': [link: string];
  'parsec-close-request': [force?: boolean];
  'parsec-clean-up-before-update': [];
  'parsec-is-dev-mode': [devMode: boolean];
  'parsec-print-to-console': [level: LogLevel, message: string];
  'parsec-long-paths-disabled': [];
  // Only listened to by the preload script.
  'parsec-custom-branding-folder': [path: string];
  'parsec-log-records': [source: LogSource, logs: string];
  'parsec-sso-complete': [result: SSOResult];
  'parsec-menu-action-clicked': [action: string];
}

export type WindowToPageEvent = keyof WindowToPageEvents;

export interface NativeAPI {
  sendConfig: (config: object) => void;
  receive: <E extends WindowToPageEvent>(event: E, f: (...args: WindowToPageEvents[E]) => Promise<void>) => () => void;
  closeApp: () => void;
  openFile: (path: string) => void;
  sendMountpointFolder: (path: string) => void;
  // `force` is only used by the web implementation, to mock an update in tests.
  getUpdateAvailability: (force?: boolean) => void;
  updateApp: () => void;
  prepareUpdate: () => void;
  log: (level: LogLevel, message: string) => void;
  pageIsInitialized: () => void;
  initError: (error?: string) => void;
  openConfigDir: () => void;
  seeInExplorer: (path: string) => void;
  getLogs: (source: LogSource) => void;
  openPopup: (url: string) => boolean;
  readCustomFile: (file: string) => Promise<ArrayBuffer | undefined>;
  setupActionMenu: (items: ParsecMenuItem[]) => void;
  setWindowTheme: (themePreference: ThemePreference, theme: Theme, overlay: boolean) => void;
  declareEditicsServerOriginForCsp: (origin: string) => Promise<void>;
}
