# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from .addr import (
    ParsecWorkspacePathAddr,
    ParsecWorkspacePathAddrAndRedirectionURL,
)
from .client import CertificateBasedInfoOrigin, RealmArchivingConfiguration
from .common import (
    U32,
    U64,
    BytesVec,
    DateTime,
    DeviceID,
    EntryName,
    ErrorVariant,
    FsPath,
    Handle,
    IndexInt,
    OrganizationID,
    Path,
    RealmRole,
    Ref,
    Result,
    SizeInt,
    Structure,
    U64BasedType,
    Variant,
    VariantItemUnit,
    VersionInt,
    VlobID,
)


class ClientStartWorkspaceError(ErrorVariant):
    class WorkspaceNotFound:
        pass

    class Internal:
        pass


async def client_start_workspace(
    client: Handle, realm_id: VlobID
) -> Result[Handle, ClientStartWorkspaceError]:
    raise NotImplementedError


class WorkspaceStopError(ErrorVariant):
    class Internal:
        pass


async def workspace_stop(workspace: Handle) -> Result[None, WorkspaceStopError]:
    raise NotImplementedError


class StartedWorkspaceInfo(Structure):
    client: Handle
    id: VlobID
    name: EntryName
    name_origin: CertificateBasedInfoOrigin
    self_role: RealmRole
    self_role_origin: CertificateBasedInfoOrigin
    archiving_configuration: RealmArchivingConfiguration
    archiving_configuration_origin: CertificateBasedInfoOrigin
    mountpoints: list[tuple[Handle, Path]]


class WorkspaceInfoError(ErrorVariant):
    class Internal:
        pass


async def workspace_info(workspace: Handle) -> Result[StartedWorkspaceInfo, WorkspaceInfoError]:
    raise NotImplementedError


class WorkspaceWatchEntryOneShotError(ErrorVariant):
    class Offline:
        pass

    class Stopped:
        pass

    class EntryNotFound:
        pass

    class NoRealmAccess:
        pass

    class RealmDeleted:
        pass

    class InvalidKeysBundle:
        pass

    class InvalidCertificate:
        pass

    class InvalidManifest:
        pass

    class Internal:
        pass


async def workspace_watch_entry_oneshot(
    workspace: Handle, path: FsPath
) -> Result[VlobID, WorkspaceWatchEntryOneShotError]:
    raise NotImplementedError


class WorkspaceMountError(ErrorVariant):
    class Disabled:
        pass

    class Internal:
        pass


async def workspace_mount(workspace: Handle) -> Result[tuple[Handle, Path], WorkspaceMountError]:
    raise NotImplementedError


class MountpointUnmountError(ErrorVariant):
    class Internal:
        pass


async def mountpoint_unmount(mountpoint: Handle) -> Result[None, MountpointUnmountError]:
    raise NotImplementedError


class MountpointToOsPathError(ErrorVariant):
    class Internal:
        pass


async def mountpoint_to_os_path(
    mountpoint: Handle, parsec_path: FsPath
) -> Result[Path, MountpointToOsPathError]:
    raise NotImplementedError


class WorkspaceCreateFileError(ErrorVariant):
    class Offline:
        pass

    class Stopped:
        pass

    class ReadOnlyRealm:
        pass

    class NoRealmAccess:
        pass

    class RealmDeleted:
        pass

    class ParentNotFound:
        pass

    class ParentNotAFolder:
        pass

    class EntryExists:
        pass

    class InvalidKeysBundle:
        pass

    class InvalidCertificate:
        pass

    class InvalidManifest:
        pass

    class Internal:
        pass


class WorkspaceCreateFolderError(ErrorVariant):
    class Offline:
        pass

    class Stopped:
        pass

    class ReadOnlyRealm:
        pass

    class NoRealmAccess:
        pass

    class RealmDeleted:
        pass

    class ParentNotFound:
        pass

    class ParentNotAFolder:
        pass

    class EntryExists:
        pass

    class InvalidKeysBundle:
        pass

    class InvalidCertificate:
        pass

    class InvalidManifest:
        pass

    class Internal:
        pass


class WorkspaceRemoveEntryError(ErrorVariant):
    class Offline:
        pass

    class Stopped:
        pass

    class ReadOnlyRealm:
        pass

    class CannotRemoveRoot:
        pass

    class EntryNotFound:
        pass

    class NoRealmAccess:
        pass

    class RealmDeleted:
        pass

    class EntryIsFile:
        pass

    class EntryIsFolder:
        pass

    class EntryIsNonEmptyFolder:
        pass

    class InvalidKeysBundle:
        pass

    class InvalidCertificate:
        pass

    class InvalidManifest:
        pass

    class Internal:
        pass


class WorkspaceMoveEntryError(ErrorVariant):
    class Offline:
        pass

    class Stopped:
        pass

    class SourceNotFound:
        pass

    class CannotMoveRoot:
        pass

    class ReadOnlyRealm:
        pass

    class NoRealmAccess:
        pass

    class RealmDeleted:
        pass

    class DestinationExists:
        pass

    class DestinationNotFound:
        pass

    class InvalidKeysBundle:
        pass

    class InvalidCertificate:
        pass

    class InvalidManifest:
        pass

    class Internal:
        pass


class WorkspaceStatEntryError(ErrorVariant):
    class Offline:
        pass

    class Stopped:
        pass

    class EntryNotFound:
        pass

    class NoRealmAccess:
        pass

    class RealmDeleted:
        pass

    class InvalidKeysBundle:
        pass

    class InvalidCertificate:
        pass

    class InvalidManifest:
        pass

    class Internal:
        pass


class EntryStat(Variant):
    class File:
        confinement_point: VlobID | None
        id: VlobID
        parent: VlobID
        created: DateTime
        updated: DateTime
        base_version: VersionInt
        is_placeholder: bool
        need_sync: bool
        size: SizeInt
        last_updater: DeviceID

    class Folder:
        confinement_point: VlobID | None
        id: VlobID
        parent: VlobID
        created: DateTime
        updated: DateTime
        base_version: VersionInt
        is_placeholder: bool
        need_sync: bool
        last_updater: DeviceID


async def workspace_stat_entry(
    workspace: Handle,
    path: Ref[FsPath],
) -> Result[EntryStat, WorkspaceStatEntryError]:
    raise NotImplementedError


async def workspace_stat_entry_by_id_ignore_confinement_point(
    workspace: Handle,
    entry_id: VlobID,
) -> Result[EntryStat, WorkspaceStatEntryError]:
    raise NotImplementedError


async def workspace_stat_entry_by_id(
    workspace: Handle,
    entry_id: VlobID,
) -> Result[EntryStat, WorkspaceStatEntryError]:
    raise NotImplementedError


class FileTimelineMove(Structure):
    previous_parent: VlobID
    previous_parent_name: EntryName | None
    parent: VlobID
    parent_name: EntryName | None


class FileTimelineEntry(Variant):
    class Created:
        timestamp: DateTime
        author: DeviceID
        entry_id: VlobID
        version: VersionInt
        occurred_at: DateTime
        size: SizeInt

    class Replaced:
        timestamp: DateTime
        author: DeviceID
        entry_id: VlobID
        version: VersionInt
        occurred_at: DateTime
        size: SizeInt
        previous_entry_id: VlobID
        previous_size: SizeInt

    class Modified:
        timestamp: DateTime
        author: DeviceID
        entry_id: VlobID
        version: VersionInt
        occurred_at: DateTime
        size: SizeInt
        previous_size: SizeInt | None
        moved: FileTimelineMove | None


class WorkspaceListFileTimelineError(ErrorVariant):
    class Offline:
        pass

    class Stopped:
        pass

    class EntryNotFound:
        pass

    class EntryIsFolder:
        pass

    class NoRealmAccess:
        pass

    class RealmDeleted:
        pass

    class InvalidKeysBundle:
        pass

    class InvalidCertificate:
        pass

    class InvalidManifest:
        pass

    class Internal:
        pass


async def workspace_list_file_timeline(
    workspace: Handle,
    entry_id: VlobID,
) -> Result[list[FileTimelineEntry], WorkspaceListFileTimelineError]:
    raise NotImplementedError


class WorkspaceStatFolderChildrenError(ErrorVariant):
    class Offline:
        pass

    class Stopped:
        pass

    class EntryNotFound:
        pass

    class EntryIsFile:
        pass

    class NoRealmAccess:
        pass

    class RealmDeleted:
        pass

    class InvalidKeysBundle:
        pass

    class InvalidCertificate:
        pass

    class InvalidManifest:
        pass

    class Internal:
        pass


async def workspace_stat_folder_children(
    workspace: Handle,
    path: Ref[FsPath],
) -> Result[list[tuple[EntryName, EntryStat]], WorkspaceStatFolderChildrenError]:
    raise NotImplementedError


async def workspace_stat_folder_children_by_id(
    workspace: Handle,
    entry_id: VlobID,
) -> Result[list[tuple[EntryName, EntryStat]], WorkspaceStatFolderChildrenError]:
    raise NotImplementedError


class MoveEntryMode(Variant):
    CanReplace = VariantItemUnit()
    CanReplaceFileOnly = VariantItemUnit()
    NoReplace = VariantItemUnit()
    Exchange = VariantItemUnit()


async def workspace_move_entry(
    workspace: Handle,
    src: FsPath,
    dst: FsPath,
    mode: MoveEntryMode,
) -> Result[None, WorkspaceMoveEntryError]:
    raise NotImplementedError


async def workspace_rename_entry_by_id(
    workspace: Handle,
    src_parent_id: VlobID,
    src_name: EntryName,
    dst_name: EntryName,
    mode: MoveEntryMode,
) -> Result[None, WorkspaceMoveEntryError]:
    raise NotImplementedError


async def workspace_create_folder(
    workspace: Handle, path: FsPath
) -> Result[VlobID, WorkspaceCreateFolderError]:
    raise NotImplementedError


async def workspace_create_folder_all(
    workspace: Handle, path: FsPath
) -> Result[VlobID, WorkspaceCreateFolderError]:
    raise NotImplementedError


async def workspace_create_file(
    workspace: Handle, path: FsPath
) -> Result[VlobID, WorkspaceCreateFileError]:
    raise NotImplementedError


async def workspace_remove_entry(
    workspace: Handle, path: FsPath
) -> Result[None, WorkspaceRemoveEntryError]:
    raise NotImplementedError


async def workspace_remove_file(
    workspace: Handle, path: FsPath
) -> Result[None, WorkspaceRemoveEntryError]:
    raise NotImplementedError


async def workspace_remove_folder(
    workspace: Handle, path: FsPath
) -> Result[None, WorkspaceRemoveEntryError]:
    raise NotImplementedError


async def workspace_remove_folder_all(
    workspace: Handle, path: FsPath
) -> Result[None, WorkspaceRemoveEntryError]:
    raise NotImplementedError


class OpenOptions(Structure):
    read: bool
    write: bool
    truncate: bool
    create: bool
    create_new: bool


class FileDescriptor(U64BasedType):
    custom_from_rs_u64 = "|raw: u64| -> Result<_, String> { Ok(libparsec::FileDescriptor(raw)) }"
    custom_to_rs_u64 = "|fd: libparsec::FileDescriptor| -> Result<_, &'static str> { Ok(fd.0) }"


class WorkspaceIsFileContentLocalError(ErrorVariant):
    class Offline:
        pass

    class Stopped:
        pass

    class NoRealmAccess:
        pass

    class RealmDeleted:
        pass

    class EntryNotFound:
        pass

    class InvalidKeysBundle:
        pass

    class InvalidCertificate:
        pass

    class InvalidManifest:
        pass

    class Internal:
        pass

    class NotAFile:
        pass


async def workspace_is_file_content_local(
    workspace: Handle, path: FsPath
) -> Result[bool, WorkspaceIsFileContentLocalError]:
    raise NotImplementedError


class WorkspaceOpenFileError(ErrorVariant):
    class Offline:
        pass

    class Stopped:
        pass

    class ReadOnlyRealm:
        pass

    class NoRealmAccess:
        pass

    class RealmDeleted:
        pass

    class EntryNotFound:
        pass

    class EntryNotAFile:
        pass

    class EntryExistsInCreateNewMode:
        pass

    class InvalidKeysBundle:
        pass

    class InvalidCertificate:
        pass

    class InvalidManifest:
        pass

    class Internal:
        pass


async def workspace_open_file(
    workspace: Handle, path: FsPath, mode: OpenOptions
) -> Result[FileDescriptor, WorkspaceOpenFileError]:
    raise NotImplementedError


async def workspace_open_file_by_id(
    workspace: Handle,
    entry_id: VlobID,
    mode: OpenOptions,
) -> Result[FileDescriptor, WorkspaceOpenFileError]:
    raise NotImplementedError


async def workspace_open_file_and_get_id(
    workspace: Handle, path: FsPath, mode: OpenOptions
) -> Result[tuple[FileDescriptor, VlobID], WorkspaceOpenFileError]:
    raise NotImplementedError


class WorkspaceFdCloseError(ErrorVariant):
    class Stopped:
        pass

    class BadFileDescriptor:
        pass

    class Internal:
        pass


async def workspace_fd_close(
    workspace: Handle, fd: FileDescriptor
) -> Result[None, WorkspaceFdCloseError]:
    raise NotImplementedError


class WorkspaceFdStatError(ErrorVariant):
    class BadFileDescriptor:
        pass

    class Internal:
        pass


class FileStat(Structure):
    id: VlobID
    created: DateTime
    updated: DateTime
    base_version: VersionInt
    is_placeholder: bool
    need_sync: bool
    size: SizeInt


async def workspace_fd_stat(
    workspace: Handle, fd: FileDescriptor
) -> Result[FileStat, WorkspaceFdStatError]:
    raise NotImplementedError


class WorkspaceFdFlushError(ErrorVariant):
    class Stopped:
        pass

    class BadFileDescriptor:
        pass

    class NotInWriteMode:
        pass

    class Internal:
        pass


async def workspace_fd_flush(
    workspace: Handle, fd: FileDescriptor
) -> Result[None, WorkspaceFdFlushError]:
    raise NotImplementedError


class WorkspaceFdReadError(ErrorVariant):
    class Offline:
        pass

    class ServerBlockstoreUnavailable:
        pass

    class Stopped:
        pass

    class BadFileDescriptor:
        pass

    class NotInReadMode:
        pass

    class NoRealmAccess:
        pass

    class RealmDeleted:
        pass

    class InvalidBlockAccess:
        pass

    class InvalidKeysBundle:
        pass

    class InvalidCertificate:
        pass

    class Internal:
        pass


async def workspace_fd_read(
    workspace: Handle, fd: FileDescriptor, offset: U64, size: U64
) -> Result[bytes, WorkspaceFdReadError]:
    raise NotImplementedError


class WorkspaceFdResizeError(ErrorVariant):
    class BadFileDescriptor:
        pass

    class NotInWriteMode:
        pass

    class Internal:
        pass


async def workspace_fd_resize(
    workspace: Handle, fd: FileDescriptor, length: U64, truncate_only: bool
) -> Result[None, WorkspaceFdResizeError]:
    raise NotImplementedError


class WorkspaceFdWriteError(ErrorVariant):
    class BadFileDescriptor:
        pass

    class NotInWriteMode:
        pass

    class Internal:
        pass


async def workspace_fd_write(
    workspace: Handle, fd: FileDescriptor, offset: U64, data: Ref[bytes]
) -> Result[U64, WorkspaceFdWriteError]:
    raise NotImplementedError


async def workspace_fd_write_constrained_io(
    workspace: Handle, fd: FileDescriptor, offset: U64, data: Ref[bytes]
) -> Result[U64, WorkspaceFdWriteError]:
    raise NotImplementedError


async def workspace_fd_write_start_eof(
    workspace: Handle,
    fd: FileDescriptor,
    data: Ref[bytes],
) -> Result[U64, WorkspaceFdWriteError]:
    raise NotImplementedError


class WorkspaceGeneratePathAddrError(ErrorVariant):
    class Stopped:
        pass

    class Offline:
        pass

    class NotAllowed:
        pass

    class RealmDeleted:
        pass

    class NoKey:
        pass

    class InvalidKeysBundle:
        pass

    class Internal:
        pass


async def workspace_generate_path_addr(
    workspace: Handle,
    path: Ref[FsPath],
) -> Result[ParsecWorkspacePathAddrAndRedirectionURL, WorkspaceGeneratePathAddrError]:
    raise NotImplementedError


class WorkspaceDecryptPathAddrError(ErrorVariant):
    class Stopped:
        pass

    class Offline:
        pass

    class NotAllowed:
        pass

    class RealmDeleted:
        pass

    class KeyNotFound:
        pass

    class CorruptedKey:
        pass

    class CorruptedData:
        pass

    class InvalidCertificate:
        pass

    class InvalidKeysBundle:
        pass

    class Internal:
        pass


async def workspace_decrypt_path_addr(
    workspace: Handle,
    link: Ref[ParsecWorkspacePathAddr],
) -> Result[FsPath, WorkspaceDecryptPathAddrError]:
    raise NotImplementedError


class CryptpadSessionKeys(Structure):
    view_key: str
    edit_key: str | None


class WorkspaceRegisterCryptpadSessionError(ErrorVariant):
    class Offline:
        pass

    class Stopped:
        pass

    class CryptpadUnavailable:
        pass

    class NoRealmAccess:
        pass

    class RealmDeleted:
        pass

    class NoKey:
        pass

    class InvalidKeysBundle:
        pass

    class InvalidCertificate:
        pass

    class InvalidCryptpadSessionKeys:
        pass

    class TimestampOutOfBallpark:
        pass

    class Internal:
        pass


async def workspace_register_cryptpad_session(
    workspace: Handle,
    vlob_id: VlobID,
    candidate_view_key: str,
    candidate_edit_key: str,
) -> Result[CryptpadSessionKeys, WorkspaceRegisterCryptpadSessionError]:
    raise NotImplementedError


class WorkspaceSaveAndSyncFileWithCryptpadError(ErrorVariant):
    class Offline:
        pass

    class Stopped:
        pass

    class ReadOnlyRealm:
        pass

    class NoRealmAccess:
        pass

    class NoRealm:
        pass

    class RealmArchived:
        pass

    class RealmDeleted:
        pass

    class NoKey:
        pass

    class EntryNotFound:
        pass

    class EntryNotAFile:
        pass

    class ServerBlockstoreUnavailable:
        pass

    class InvalidKeysBundle:
        pass

    class InvalidCertificate:
        pass

    class InvalidManifest:
        pass

    class InvalidBlockAccess:
        pass

    class TimestampOutOfBallpark:
        pass

    class Internal:
        pass


async def workspace_save_and_sync_file_with_cryptpad(
    workspace: Handle,
    entry_id: VlobID,
    cryptpad_session_channel_id: str,
    cryptpad_session_timestamp: DateTime,
    content: Ref[bytes],
) -> Result[None, WorkspaceSaveAndSyncFileWithCryptpadError]:
    raise NotImplementedError


class WorkspaceEditicsPreparedDocumentSession(Structure):
    organization_id: OrganizationID
    realm_id: VlobID
    document_id: VlobID
    editics_server_url: str | None


class WorkspaceEditicsPreparedDocumentSessionError(ErrorVariant):
    class Offline:
        pass

    class Stopped:
        pass

    class EntryNotFound:
        pass

    class NoRealmAccess:
        pass

    class RealmDeleted:
        pass

    class InvalidKeysBundle:
        pass

    class InvalidCertificate:
        pass

    class InvalidManifest:
        pass

    class Internal:
        pass


async def workspace_editics_prepare_document_session(
    workspace: Handle,
    path: FsPath,
) -> Result[
    WorkspaceEditicsPreparedDocumentSession, WorkspaceEditicsPreparedDocumentSessionError
]: ...


class WorkspaceEncryptEditicsError(ErrorVariant):
    class Stopped:
        pass

    class Offline:
        pass

    class NoRealmAccess:
        pass

    class RealmDeleted:
        pass

    class NoKey:
        pass

    class InvalidKeysBundle:
        pass

    class InvalidCertificate:
        pass

    class Internal:
        pass


async def workspace_editics_encrypt_batch(
    workspace: Handle,
    document: VlobID,
    flat_cleartexts: Ref[bytes],
    offsets: Ref[list[U32]],
) -> Result[tuple[IndexInt, BytesVec, list[U32]], WorkspaceEncryptEditicsError]:
    raise NotImplementedError


class WorkspaceDecryptEditicsError(ErrorVariant):
    class Stopped:
        pass

    class Offline:
        pass

    class NoRealmAccess:
        pass

    class RealmDeleted:
        pass

    class KeyNotFound:
        pass

    class CorruptedKey:
        pass

    class CorruptedData:
        pass

    class InvalidKeysBundle:
        pass

    class InvalidCertificate:
        pass

    class Internal:
        pass


async def workspace_editics_decrypt_batch(
    workspace: Handle,
    document: VlobID,
    key_index: IndexInt,
    flat_encrypted: Ref[bytes],
    offsets: Ref[list[U32]],
) -> Result[tuple[BytesVec, list[U32]], WorkspaceDecryptEditicsError]:
    raise NotImplementedError


class WorkspaceEditicsGenerateAuthTokenError(ErrorVariant):
    class Stopped:
        pass

    class Internal:
        pass


def workspace_editics_generate_auth_token(
    workspace: Handle,
    document: VlobID,
) -> Result[str, WorkspaceEditicsGenerateAuthTokenError]:
    raise NotImplementedError
