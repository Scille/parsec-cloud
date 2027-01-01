// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

import { highlight, HighlightSegment, match, MatchResult } from '@/common/search';
import { cookEntryStat } from '@/parsec/file';
import { DeviceID, EntryName, EntryStat, FileType, FsPath, UserInfo, WorkspaceHandle } from '@/parsec/types';
import { getUserInfoFromDeviceID } from '@/parsec/user';
import { getWorkspaceName } from '@/parsec/workspace';
import { libparsec, EntryStat as ParsecEntryStat } from '@/plugins/libparsec';

export interface SearchResult {
  workspaceHandle: WorkspaceHandle;
  workspaceName: EntryName;
  stats: EntryStat;
  parent: FsPath;
  titleMatch: boolean;
  highlightedName?: Array<HighlightSegment>;
  highlightedPath?: Array<HighlightSegment>;
}

export async function* fileSearch(
  workspaceHandle: WorkspaceHandle,
  root: FsPath,
  pattern: string,
  signal: AbortSignal,
): AsyncGenerator<SearchResult> {
  function monitoredMatch(value: FsPath | EntryName): Array<MatchResult> {
    const matches = match(pattern, value);
    return matches;
  }

  const lastUpdaters = new Map<DeviceID, UserInfo | undefined>();

  async function buildEntryStat(stat: ParsecEntryStat, name: EntryName, path: FsPath): Promise<EntryStat> {
    if (!lastUpdaters.has(stat.lastUpdater)) {
      const userInfoResult = await getUserInfoFromDeviceID(stat.lastUpdater);
      lastUpdaters.set(stat.lastUpdater, userInfoResult.ok ? userInfoResult.value : undefined);
    }
    const entryStat = cookEntryStat(stat, name, path, lastUpdaters.get(stat.lastUpdater));
    return entryStat;
  }

  const rootResult = match(pattern, root);
  const stack: Array<{ path: FsPath; highlightedParent?: Array<HighlightSegment> }> = [
    {
      path: root,
      highlightedParent: rootResult.length ? highlight(root, rootResult) : undefined,
    },
  ];

  const wkName = await getWorkspaceName(workspaceHandle);

  while (stack.length) {
    if (signal.aborted) {
      return;
    }
    const { path, highlightedParent } = stack.pop()!;
    const statsResult = await libparsec.workspaceStatFolderChildren(workspaceHandle, path);
    if (!statsResult.ok) {
      continue;
    }
    for (const [name, stat] of statsResult.value) {
      if (stat.confinementPoint) {
        continue;
      }
      const entryPath = path === '/' ? `/${name}` : `${path}/${name}`;
      const isFile = stat.tag === FileType.File;
      const result = monitoredMatch(name);

      if (result.length || highlightedParent) {
        const entryStat = await buildEntryStat(stat, name, entryPath);

        // Could have been aborted while listing the folder or getting the stats
        if (signal.aborted) {
          return;
        }
        yield {
          workspaceHandle: workspaceHandle,
          workspaceName: wkName,
          stats: entryStat,
          parent: path,
          titleMatch: result.length > 0,
          highlightedName: result.length ? highlight(name, result) : undefined,
          highlightedPath: highlightedParent,
        };
      }
      if (!isFile) {
        const pathResult = monitoredMatch(entryPath);
        stack.push({
          path: entryPath,
          highlightedParent: pathResult.length ? highlight(entryPath, pathResult) : undefined,
        });
      }

      if (signal.aborted) {
        return;
      }
    }
  }
}
