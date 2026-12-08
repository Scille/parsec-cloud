// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

export enum EditorIssueStatus {
  UnsupportedFileType = 'unsupported_file_type',
  NetworkOffline = 'network_offline',
  EditionNotAvailable = 'edition_not_available',
  LoadingTimeout = 'loading_timeout',
  CollaborativeUnavailable = 'collaborative_unavailable',
  ImportFromUrlUnavailable = 'import_from_url_unavailable',
  WorkspaceFileDeleted = 'workspace_file_deleted',
  WorkspaceFileConfined = 'workspace_file_confined',
  WorkspaceFileUnavailable = 'workspace_file_unavailable',
}

export enum EditorErrorTitle {
  GenericError = 'fileViewers.errors.titles.genericError',
  UnsupportedFileType = 'fileViewers.errors.titles.unsupportedFileType',
  EditionNotAvailable = 'fileViewers.errors.titles.editionNotAvailable',
  NetworkOffline = 'fileEditors.errors.titles.networkOffline',
  TooLongToOpen = 'fileEditors.errors.titles.tooLongToOpen',
  CollaborativeUnavailable = 'fileEditors.errors.titles.collaborativeUnavailable',
  ImportFromUrlUnavailable = 'fileEditors.errors.titles.importFromUrlUnavailable',
  WorkspaceFileDeleted = 'fileEditors.errors.titles.workspaceFileDeleted',
  WorkspaceFileConfined = 'fileEditors.errors.titles.workspaceFileConfined',
}

export enum EditorErrorMessage {
  EditableOnlyOnSystem = 'fileViewers.errors.informationEditDownload',
  NetworkOffline = 'fileEditors.errors.networkOfflineMessage',
  TooLongToOpenOnWeb = 'fileEditors.errors.tooLongToOpenOnWeb',
  TooLongToOpenOnDesktop = 'fileEditors.errors.tooLongToOpenOnDesktop',
  CollaborativeUnavailable = 'fileEditors.errors.collaborativeUnavailableMessage',
  ImportFromUrlUnavailable = 'fileEditors.errors.importFromUrlUnavailableMessage',
  WorkspaceFileDeleted = 'fileEditors.errors.workspaceFileDeletedMessage',
  WorkspaceFileConfined = 'fileEditors.errors.workspaceFileConfinedMessage',
  WorkspaceFileUnavailable = 'fileEditors.errors.workspaceFileUnavailableMessage',
}

export enum EditorButtonAction {
  BackToFiles = 'fileEditors.actions.backToFiles',
  Close = 'fileEditors.actions.close',
  Wait = 'fileEditors.actions.wait',
  OpenOfflineMode = 'fileEditors.actions.openOfflineMode',
  SaveToNewLocation = 'fileEditors.actions.saveToNewLocation',
  CloseWithoutSaving = 'fileEditors.actions.closeWithoutSaving',
  SaveAndClose = 'fileEditors.actions.saveAndClose',
}
