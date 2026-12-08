// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

export enum PageToWindowChannel {
  ConfigUpdate = 'parsec-config-update',
  CloseApp = 'parsec-close-app',
  OpenFile = 'parsec-open-file',
  MountpointUpdate = 'parsec-mountpoint-update',
  UpdateAvailabilityRequest = 'parsec-update-availability-request',
  UpdateApp = 'parsec-update-app',
  PrepareUpdate = 'parsec-prepare-update',
  Log = 'parsec-log',
  PageIsInitialized = 'parsec-page-is-initialized',
  OpenConfigDir = 'parsec-open-config-dir',
  CriticalError = 'parsec-critical-error',
  MacfuseNotInstalled = 'parsec-macfuse-not-installed',
  SeeInExplorer = 'parsec-see-in-explorer',
  PageInitError = 'parsec-page-init-error',
  DeclareEditicsServerOriginForCsp = 'parsec-declare-editics-server-origin-for-csp',
  GetLogs = 'parsec-get-logs',
  OpenPopup = 'parsec-open-popup',
  SetupActionMenu = 'parsec-setup-action-menu',
  SetWindowTheme = 'parsec-set-window-theme',
}
