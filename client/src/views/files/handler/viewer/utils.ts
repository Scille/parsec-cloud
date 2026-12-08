// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

import { FileContentType } from '@/common/fileTypes';
import { EntryID, EntryName, FsPath, WorkspaceHandle } from '@/parsec';
import { DateTime } from 'luxon';

export interface FileContentInfo {
  extension: string;
  contentType: FileContentType;
  fileName: EntryName;
  path: FsPath;
  // The entry ID of the file: unlike the path, it survives a move/rename of
  // the file while the file handler is open (used by the editics file editor
  // to monitor the workspace file backing the document session).
  entryId: EntryID;
  // Whether the file is confined (i.e. excluded from the synchronization by
  // the prevent sync pattern). Always `false` for a file opened from the
  // workspace history (confined files are a client-side synchronization
  // concept, the history is read-only anyway).
  isConfined: boolean;
  workspaceHandle: WorkspaceHandle;
  timestamp?: DateTime;
  size: number;
}

export const PlaybackSpeeds = [0.25, 0.5, 1, 1.5, 2];

export enum PlaybackSpeed {
  Speed_0_25 = 0,
  Speed_0_5 = 1,
  Speed_1 = 2,
  Speed_1_5 = 3,
  Speed_2 = 4,
}
