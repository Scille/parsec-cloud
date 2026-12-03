// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

export enum EditorIssueStatus {
  UnsupportedFileType = 'unsupported_file_type',
  NetworkOffline = 'network_offline',
  EditionNotAvailable = 'edition_not_available',
  LoadingTimeout = 'loading_timeout',
  CollaborativeUnavailable = 'collaborative_unavailable',
  ImportFromUrlUnavailable = 'import_from_url_unavailable',
}

export enum EditorErrorTitle {
  GenericError = 'fileViewers.errors.titles.genericError',
  UnsupportedFileType = 'fileViewers.errors.titles.unsupportedFileType',
  EditionNotAvailable = 'fileViewers.errors.titles.editionNotAvailable',
  NetworkOffline = 'fileEditors.errors.titles.networkOffline',
  TooLongToOpen = 'fileEditors.errors.titles.tooLongToOpen',
  CollaborativeUnavailable = 'fileEditors.errors.titles.collaborativeUnavailable',
  ImportFromUrlUnavailable = 'fileEditors.errors.titles.importFromUrlUnavailable',
}

export enum EditorErrorMessage {
  EditableOnlyOnSystem = 'fileViewers.errors.informationEditDownload',
  NetworkOffline = 'fileEditors.errors.networkOfflineMessage',
  TooLongToOpenOnWeb = 'fileEditors.errors.tooLongToOpenOnWeb',
  TooLongToOpenOnDesktop = 'fileEditors.errors.tooLongToOpenOnDesktop',
  CollaborativeUnavailable = 'fileEditors.errors.collaborativeUnavailableMessage',
  ImportFromUrlUnavailable = 'fileEditors.errors.importFromUrlUnavailableMessage',
}

export enum EditorButtonAction {
  BackToFiles = 'fileEditors.actions.backToFiles',
  Close = 'fileEditors.actions.close',
  Wait = 'fileEditors.actions.wait',
  OpenOfflineMode = 'fileEditors.actions.openOfflineMode',
}
