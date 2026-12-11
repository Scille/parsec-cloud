// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

import { ClientConfig } from '@/parsec/types';
import { MountpointMountStrategyTag, WorkspaceStorageCacheSizeTag } from '@/plugins/libparsec';

export const MOCK_WAITING_TIME = 800;
export const DEFAULT_HANDLE = 42;

export async function wait(delay: number): Promise<void> {
  if (delay <= 0) {
    return;
  }
  return new Promise((res) => setTimeout(res, delay));
}

export function getClientConfig(): ClientConfig {
  return {
    configDir: window.getConfigDir(),
    dataBaseDir: window.getDataBaseDir(),
    mountpointMountStrategy: { tag: MountpointMountStrategyTag.Directory, baseDir: window.getMountpointBaseDir() },
    workspaceStorageCacheSize: { tag: WorkspaceStorageCacheSizeTag.Default },
    withMonitors: true,
    preventSyncPattern: null,
    logLevel: null,
  };
}
