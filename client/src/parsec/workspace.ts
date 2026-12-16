// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

import { DataCache } from '@/common/cache';
import { entryStat } from '@/parsec/file';
import { getClientInfo } from '@/parsec/login';
import {
  CertificateBasedInfoOrigin,
  ClientArchiveWorkspaceError,
  ClientCreateWorkspaceError,
  ClientListWorkspacesError,
  ClientListWorkspacesInfoError,
  ClientListWorkspaceTimelineError,
  ClientListWorkspaceUserRoleChangesError,
  ClientListWorkspaceUsersError,
  ClientRenameWorkspaceError,
  ClientSelfPromoteToWorkspaceOwnerError,
  ClientShareWorkspaceError,
  ClientStartWorkspaceError,
  ConnectionHandle,
  EditicsPersistDocumentOutcome,
  EntryID,
  FsPath,
  HumanHandle,
  MountpointHandle,
  MountpointToOsPathError,
  MountpointToOsPathErrorTag,
  MountpointUnmountError,
  ParsecWorkspacePathAddr,
  ParsecWorkspacePathAddrAndRedirectionURL,
  RealmArchivingConfigurationTag,
  RequestedRealmArchivingConfigurationTag,
  Result,
  SystemPath,
  UserID,
  UserTuple,
  WorkspaceDecryptEditicsError,
  WorkspaceDecryptPathAddrError,
  WorkspaceEditicsGenerateAuthTokenError,
  WorkspaceEditicsPersistDocumentError,
  WorkspaceEditicsPreparedDocumentSession,
  WorkspaceEditicsPreparedDocumentSessionError,
  WorkspaceEncryptEditicsError,
  WorkspaceGeneratePathAddrError,
  WorkspaceHandle,
  WorkspaceID,
  WorkspaceInfo,
  WorkspaceInfoError,
  WorkspaceInfoErrorTag,
  WorkspaceInfoItem,
  WorkspaceMountError,
  WorkspaceMountErrorTag,
  WorkspaceName,
  WorkspaceRole,
  WorkspaceStopError,
  WorkspaceTimelineEvent,
  WorkspaceUserRoleChange,
} from '@/parsec/types';
import { getUserInfo, getUserInfoFromDeviceID } from '@/parsec/user';
import { generateNoHandleError } from '@/parsec/utils';
import { CertificateBasedInfoOriginTag, libparsec, RealmArchivingConfiguration, WorkspaceTimelineEntryTag } from '@/plugins/libparsec';
import { getConnectionHandle } from '@/router';
import { DateTime } from 'luxon';

export async function initializeWorkspace(
  workspaceId: WorkspaceID,
  connectionHandle: ConnectionHandle | null = null,
): Promise<Result<WorkspaceInfo, WorkspaceInfoError | ClientStartWorkspaceError>> {
  const startResult = await startWorkspace(workspaceId, connectionHandle);
  if (!startResult.ok) {
    return startResult;
  }

  const startedWorkspaceResult = await getWorkspaceInfo(startResult.value);
  if (!startedWorkspaceResult.ok) {
    return startedWorkspaceResult;
  }
  return startedWorkspaceResult;
}

function getArchivedTimestamp(configTag: RealmArchivingConfigurationTag, originInfo: CertificateBasedInfoOrigin): DateTime | undefined {
  if (configTag === RealmArchivingConfigurationTag.Archived && originInfo.tag === CertificateBasedInfoOriginTag.Certificate) {
    return DateTime.fromSeconds(originInfo.timestamp as any as number);
  }
  return undefined;
}

function getDeletionDate(config: RealmArchivingConfiguration): DateTime | undefined {
  if (config.tag === RealmArchivingConfigurationTag.DeletionPlanned) {
    return DateTime.fromSeconds(config.deletionDate as any as number);
  }
  return undefined;
}

export async function listWorkspaces(
  handle: ConnectionHandle | null = null,
): Promise<Result<Array<WorkspaceInfo>, ClientListWorkspacesError>> {
  if (!handle) {
    handle = getConnectionHandle();
  }

  if (handle !== null) {
    const result = await libparsec.clientListWorkspaces(handle);

    if (result.ok) {
      const returnValue: Array<WorkspaceInfo> = [];
      for (const wkInfo of result.value) {
        const startResult = await startWorkspace(wkInfo.id, handle);
        if (!startResult.ok) {
          continue;
        }
        let mountpoints: Array<[MountpointHandle, SystemPath]> = [];
        const getInfo = await libparsec.workspaceInfo(startResult.value);
        if (getInfo.ok) {
          mountpoints = getInfo.value.mountpoints;
        }
        const rootStat = await entryStat(startResult.value, '/');
        const info: WorkspaceInfo = {
          id: wkInfo.id,
          isStarted: true,
          isBootstrapped: wkInfo.isBootstrapped,
          name: wkInfo.name,
          nameOrigin: wkInfo.nameOrigin,
          selfRole: wkInfo.selfRole,
          selfRoleOrigin: wkInfo.selfRoleOrigin,
          archivingConfiguration: wkInfo.archivingConfiguration,
          archivingConfigurationOrigin: wkInfo.archivingConfigurationOrigin,
          canSelfPromoteToOwner: wkInfo.canSelfPromoteToOwner,
          sharing: [],
          size: 0,
          lastUpdated: DateTime.now(),
          created: rootStat.ok ? rootStat.value.created : undefined,
          availableOffline: true,
          mountpoints: mountpoints,
          handle: startResult.value,
          isArchived: wkInfo.archivingConfiguration.tag === RealmArchivingConfigurationTag.Archived,
          archivedOn: getArchivedTimestamp(wkInfo.archivingConfiguration.tag, wkInfo.archivingConfigurationOrigin),
          isTrashed: wkInfo.archivingConfiguration.tag === RealmArchivingConfigurationTag.DeletionPlanned,
          deletionDate: getDeletionDate(wkInfo.archivingConfiguration),
        };
        returnValue.push(info);
      }
      return { ok: true, value: returnValue };
    } else {
      return result;
    }
  }
  return generateNoHandleError<ClientListWorkspacesError>();
}

export async function listAvailableWorkspaces(
  handle: ConnectionHandle | null = null,
): Promise<Result<Array<WorkspaceInfo>, ClientListWorkspacesError>> {
  const result = await listWorkspaces(handle);
  if (result.ok) {
    result.value = result.value.filter((workspace) => !workspace.isArchived && !workspace.isTrashed);
  }
  return result;
}

export async function listArchivedWorkspaces(
  handle: ConnectionHandle | null = null,
): Promise<Result<Array<WorkspaceInfo>, ClientListWorkspacesError>> {
  const result = await listWorkspaces(handle);
  if (result.ok) {
    result.value = result.value.filter((workspace) => workspace.isArchived);
  }
  return result;
}

export async function listTrashedWorkspaces(
  handle: ConnectionHandle | null = null,
): Promise<Result<Array<WorkspaceInfo>, ClientListWorkspacesError>> {
  const result = await listWorkspaces(handle);
  if (result.ok) {
    result.value = result.value.filter((workspace) => workspace.isTrashed);
  }
  return result;
}

export async function listWorkspacesInfo(): Promise<Result<Array<WorkspaceInfoItem>, ClientListWorkspacesInfoError>> {
  const handle = getConnectionHandle();
  if (handle !== null) {
    return await libparsec.clientListWorkspacesInfo(handle);
  }
  return generateNoHandleError<ClientListWorkspacesInfoError>();
}

export async function getWorkspaceInfo(workspaceHandle: WorkspaceHandle): Promise<Result<WorkspaceInfo, WorkspaceInfoError>> {
  const result = await listWorkspaces();
  if (result.ok) {
    const workspace = result.value.find((wk) => wk.handle === workspaceHandle);
    if (workspace) {
      return { ok: true, value: workspace };
    }
    return { ok: false, error: { tag: WorkspaceInfoErrorTag.Internal, error: 'not-found' } };
  }
  return { ok: false, error: { tag: WorkspaceInfoErrorTag.Internal, error: result.error.error } };
}

const WORKSPACE_NAMES_CACHE = new DataCache<WorkspaceHandle, string>();

export async function getWorkspaceName(workspaceHandle: WorkspaceHandle, ignoreCache?: boolean): Promise<string> {
  if (!ignoreCache) {
    const name = WORKSPACE_NAMES_CACHE.get(workspaceHandle);

    if (name) {
      return name;
    }
  }

  const result = await getWorkspaceInfo(workspaceHandle);
  if (!result.ok) {
    return '';
  }
  WORKSPACE_NAMES_CACHE.set(workspaceHandle, result.value.name);
  return result.value.name;
}

export async function createWorkspace(name: WorkspaceName): Promise<Result<WorkspaceID, ClientCreateWorkspaceError>> {
  const handle = getConnectionHandle();

  if (handle !== null) {
    return await libparsec.clientCreateWorkspace(handle, name);
  }
  return generateNoHandleError<ClientCreateWorkspaceError>();
}

export async function renameWorkspace(newName: WorkspaceName, id: WorkspaceID): Promise<Result<null, ClientRenameWorkspaceError>> {
  const handle = getConnectionHandle();

  if (handle !== null) {
    return await libparsec.clientRenameWorkspace(handle, id, newName);
  }
  return generateNoHandleError<ClientRenameWorkspaceError>();
}

export async function getWorkspaceSharing(
  workspaceId: WorkspaceID,
  includeAllUsers = false,
  includeSelf = false,
): Promise<Result<Array<[UserTuple, WorkspaceRole | null]>, ClientListWorkspaceUsersError>> {
  const handle = getConnectionHandle();

  if (handle !== null) {
    let selfId: UserID | null = null;

    if (!includeSelf) {
      const clientResult = await getClientInfo();
      if (clientResult.ok) {
        selfId = clientResult.value.userId;
      }
    }

    const result = await libparsec.clientListWorkspaceUsers(handle, workspaceId);
    if (result.ok) {
      const value: Array<[UserTuple, WorkspaceRole | null]> = [];

      for (const sharing of result.value) {
        if (includeSelf || (!includeSelf && selfId !== sharing.userId)) {
          value.push([
            {
              id: sharing.userId,
              humanHandle: sharing.humanHandle,
              profile: sharing.currentProfile,
            },
            sharing.currentRole,
          ]);
        }
      }
      if (includeAllUsers) {
        const usersResult = await libparsec.clientListUsers(handle, true);
        if (usersResult.ok) {
          for (const user of usersResult.value) {
            if (!value.find((item) => item[0].id === user.id) && (includeSelf || (!includeSelf && user.id !== selfId))) {
              value.push([
                {
                  id: user.id,
                  humanHandle: user.humanHandle,
                  profile: user.currentProfile,
                },
                null,
              ]);
            }
          }
        }
      }
      value.sort(
        (item1, item2) => item1[0].humanHandle.label.localeCompare(item2[0].humanHandle.label) || item1[0].id.localeCompare(item2[0].id),
      );
      return { ok: true, value: value };
    }
    return result;
  }
  return generateNoHandleError<ClientListWorkspaceUsersError>();
}

export async function shareWorkspace(
  workspaceId: WorkspaceID,
  userId: UserID,
  role: WorkspaceRole | null,
): Promise<Result<null, ClientShareWorkspaceError>> {
  const handle = getConnectionHandle();

  if (handle !== null) {
    return await libparsec.clientShareWorkspace(handle, workspaceId, userId, role);
  }
  return generateNoHandleError<ClientShareWorkspaceError>();
}

export async function startWorkspace(
  workspaceId: WorkspaceID,
  connectionHandle: ConnectionHandle | null = null,
): Promise<Result<WorkspaceHandle, ClientStartWorkspaceError>> {
  if (!connectionHandle) {
    connectionHandle = getConnectionHandle();
  }

  if (connectionHandle !== null) {
    return await libparsec.clientStartWorkspace(connectionHandle, workspaceId);
  }
  return generateNoHandleError<ClientStartWorkspaceError>();
}

export async function stopWorkspace(workspaceHandle: WorkspaceHandle): Promise<Result<null, WorkspaceStopError>> {
  const handle = getConnectionHandle();

  if (handle !== null) {
    return await libparsec.workspaceStop(workspaceHandle);
  }
  return generateNoHandleError<WorkspaceStopError>();
}

export async function mountWorkspace(
  workspaceHandle: WorkspaceHandle,
): Promise<Result<[MountpointHandle, SystemPath], WorkspaceMountError>> {
  const startedWorkspaceResult = await getWorkspaceInfo(workspaceHandle);
  if (!startedWorkspaceResult.ok) {
    return { ok: false, error: { tag: WorkspaceMountErrorTag.Internal, error: startedWorkspaceResult.error.error } };
  } else {
    if (startedWorkspaceResult.value.mountpoints.length > 0) {
      return { ok: true, value: startedWorkspaceResult.value.mountpoints[0] };
    }
  }
  return await libparsec.workspaceMount(workspaceHandle);
}

export async function unmountWorkspace(workspace: WorkspaceInfo): Promise<Result<null, MountpointUnmountError>> {
  let error: MountpointUnmountError | null = null;

  for (let i = workspace.mountpoints.length - 1; i >= 0; i--) {
    const result = await libparsec.mountpointUnmount(workspace.mountpoints[i][0]);

    if (result.ok) {
      workspace.mountpoints.splice(i, 1);
    } else {
      error = result.error;
    }
  }

  if (error) {
    return generateNoHandleError<MountpointUnmountError>();
  }

  return { ok: true, value: null };
}

export async function archiveWorkspace(workspace: WorkspaceID): Promise<Result<null, ClientArchiveWorkspaceError>> {
  const handle = getConnectionHandle();
  if (!handle) {
    return generateNoHandleError<ClientArchiveWorkspaceError>();
  }
  return await libparsec.clientArchiveWorkspace(handle, workspace, { tag: RequestedRealmArchivingConfigurationTag.Archived });
}

export async function restoreWorkspace(workspace: WorkspaceID): Promise<Result<null, ClientArchiveWorkspaceError>> {
  const handle = getConnectionHandle();
  if (!handle) {
    return generateNoHandleError<ClientArchiveWorkspaceError>();
  }
  return await libparsec.clientArchiveWorkspace(handle, workspace, { tag: RequestedRealmArchivingConfigurationTag.Available });
}

export async function trashWorkspace(
  workspace: WorkspaceID,
  archivingPeriodInSeconds: number,
): Promise<Result<null, ClientArchiveWorkspaceError>> {
  const handle = getConnectionHandle();
  if (!handle) {
    return generateNoHandleError<ClientArchiveWorkspaceError>();
  }
  return await libparsec.clientArchiveWorkspace(handle, workspace, {
    tag: RequestedRealmArchivingConfigurationTag.DeletionPlanned,
    archivingPeriodInSeconds,
  });
}

export async function getPathLink(
  workspaceHandle: WorkspaceHandle,
  path: string,
  timestamp: DateTime | null = null,
): Promise<Result<ParsecWorkspacePathAddrAndRedirectionURL, WorkspaceGeneratePathAddrError>> {
  if (timestamp) {
    window.nativeAPI.log('warn', 'Parameter `timestamp` is ignored');
  }
  return await libparsec.workspaceGeneratePathAddr(workspaceHandle, path);
}

export async function decryptFileLink(
  workspaceHandle: WorkspaceHandle,
  link: ParsecWorkspacePathAddr,
): Promise<Result<FsPath, WorkspaceDecryptPathAddrError>> {
  return await libparsec.workspaceDecryptPathAddr(workspaceHandle, link);
}

export interface SharedWithInfo {
  workspace: WorkspaceInfo;
  user: UserID;
  userRole: WorkspaceRole;
}

export async function getWorkspacesSharedWith(user: UserID): Promise<Result<Array<SharedWithInfo>, ClientListWorkspacesError>> {
  const result = await listWorkspaces();

  if (!result.ok) {
    return result;
  }
  const retValue: Array<SharedWithInfo> = [];

  for (const workspace of result.value) {
    const sharingResult = await getWorkspaceSharing(workspace.id, false, false);
    if (!sharingResult.ok) {
      continue;
    }
    const sharing = sharingResult.value.find((item) => item[0].id === user);

    if (sharing && sharing[1]) {
      retValue.push({
        workspace: workspace,
        user: user,
        userRole: sharing[1],
      });
    }
  }

  return {
    ok: true,
    value: retValue,
  };
}

export async function getSystemPath(
  workspaceHandle: WorkspaceHandle,
  entryPath: FsPath,
): Promise<Result<SystemPath, MountpointToOsPathError>> {
  const infoResult = await getWorkspaceInfo(workspaceHandle);

  if (!infoResult.ok) {
    return { ok: false, error: { tag: MountpointToOsPathErrorTag.Internal, error: 'internal' } };
  }
  if (infoResult.value.mountpoints.length === 0) {
    return { ok: false, error: { tag: MountpointToOsPathErrorTag.Internal, error: 'not mounted' } };
  }
  return await libparsec.mountpointToOsPath(infoResult.value.mountpoints[0][0], entryPath);
}

export async function selfPromoteToWorkspaceOwner(workspaceId: WorkspaceID): Promise<Result<null, ClientSelfPromoteToWorkspaceOwnerError>> {
  const handle = getConnectionHandle();
  if (!handle) {
    return generateNoHandleError<ClientSelfPromoteToWorkspaceOwnerError>();
  }
  return await libparsec.clientSelfPromoteToWorkspaceOwner(handle, workspaceId);
}

export async function getWorkspaceUserRoleChanges(
  workspaceId: WorkspaceID,
  userId: UserID,
): Promise<Result<Array<WorkspaceUserRoleChange>, ClientListWorkspaceUserRoleChangesError>> {
  const handle = getConnectionHandle();
  if (!handle) {
    return generateNoHandleError<ClientListWorkspaceUserRoleChangesError>();
  }
  const result = await libparsec.clientListWorkspaceUserRoleChanges(handle, workspaceId, userId);
  if (result.ok) {
    for (const change of result.value) {
      change.grantedOn = DateTime.fromSeconds(change.grantedOn as any as number);
    }
  }
  return result;
}

export async function getWorkspaceTimeline(
  workspaceId: WorkspaceID,
): Promise<Result<Array<WorkspaceTimelineEvent>, ClientListWorkspaceTimelineError>> {
  const handle = getConnectionHandle();
  if (!handle) {
    return generateNoHandleError<ClientListWorkspaceTimelineError>();
  }
  const result = await libparsec.clientListWorkspaceTimeline(handle, workspaceId);
  if (!result.ok) {
    return result;
  }
  const events: Array<WorkspaceTimelineEvent> = [];

  for (const entry of result.value) {
    entry.timestamp = DateTime.fromSeconds(entry.timestamp as any as number);
    if (entry.tag === WorkspaceTimelineEntryTag.DeletionPlanned) {
      entry.deletionDate = DateTime.fromSeconds(entry.deletionDate as any as number);
    }
    const authorResult = await getUserInfoFromDeviceID(entry.author);
    let recipient: HumanHandle | undefined = undefined;
    if (entry.tag === WorkspaceTimelineEntryTag.UserRoleChanged) {
      const recipientResult = await getUserInfo(entry.userId);
      if (recipientResult.ok) {
        recipient = recipientResult.value.humanHandle;
      }
    }
    events.push({ entry: entry, author: authorResult.ok ? authorResult.value.humanHandle : undefined, recipient: recipient });
  }
  return { ok: true, value: events };
}

export async function editicsGenerateAuthToken(
  workspaceHandle: WorkspaceHandle,
  documentId: EntryID,
): Promise<Result<string, WorkspaceEditicsGenerateAuthTokenError>> {
  return await libparsec.workspaceEditicsGenerateAuthToken(workspaceHandle, documentId);
}

export async function editicsPersistDocument(
  workspaceHandle: WorkspaceHandle,
  entryId: EntryID,
  // The `persistTime` of the `parsecAssignPersist` editics server event (as a luxon DateTime).
  persistTime: DateTime,
  content: Uint8Array,
): Promise<Result<EditicsPersistDocumentOutcome, WorkspaceEditicsPersistDocumentError>> {
  // The bindings expect the datetime as a number of seconds (see e.g. `setCurrentTime`
  // in `src/parsec/history.ts` for the same convention).
  return await libparsec.workspaceEditicsPersistDocument(workspaceHandle, entryId, persistTime.toSeconds() as any as DateTime, content);
}

export async function editicsPrepareDocumentSession(
  workspaceHandle: WorkspaceHandle,
  path: FsPath,
): Promise<Result<WorkspaceEditicsPreparedDocumentSession, WorkspaceEditicsPreparedDocumentSessionError>> {
  return await libparsec.workspaceEditicsPrepareDocumentSession(workspaceHandle, path);
}

export async function editicsEncryptBatch(
  workspaceHandle: WorkspaceHandle,
  documentId: EntryID,
  flatCleartexts: Uint8Array,
  offsets: number[],
): Promise<Result<[bigint, Uint8Array, number[]], WorkspaceEncryptEditicsError>> {
  return await libparsec.workspaceEditicsEncryptBatch(workspaceHandle, documentId, flatCleartexts, offsets);
}

export async function editicsDecryptBatch(
  workspaceHandle: WorkspaceHandle,
  documentId: EntryID,
  keyIndex: bigint,
  flatCiphertexts: Uint8Array,
  offsets: number[],
): Promise<Result<[Uint8Array, number[]], WorkspaceDecryptEditicsError>> {
  return await libparsec.workspaceEditicsDecryptBatch(workspaceHandle, documentId, keyIndex, flatCiphertexts, offsets);
}
