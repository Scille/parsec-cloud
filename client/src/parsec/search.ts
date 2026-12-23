// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

import { statFolderChildren } from '@/parsec/file';
import { EntryName, EntryStat, FsPath, WorkspaceHandle } from '@/parsec/types';
import { getWorkspaceName } from '@/parsec/workspace';
import * as FastFuzzy from 'fast-fuzzy';

export interface FileSearchResult {
  workspaceHandle: WorkspaceHandle;
  workspaceName: EntryName;
  stats: EntryStat;
  parent: FsPath;
  titleMatch: boolean;
  highlightedName?: Array<HighlightSegment>;
  highlightedPath?: Array<HighlightSegment>;
}

// Part of a name or path, `match` indicating if it should be highlighted.
// Names are user inputs: segments are rendered as text (never as HTML) so that
// they cannot inject anything in the page.
export interface HighlightSegment {
  text: string;
  match: boolean;
}

export interface MatchResult {
  index: number;
  length: number;
}

function match(pattern: string, value: FsPath | EntryName): Array<MatchResult> {
  const matches = [];
  let index = 0;
  // It matches the first occurrence, so we call it multiple times, moving the index in the string
  while (index < value.length) {
    const result = FastFuzzy.search(pattern, [value.slice(index)], {
      returnMatchData: true,
      ignoreCase: true,
      ignoreSymbols: false,
      threshold: pattern.length < 5 ? 0.9 : 0.75,
    });
    if (result && result.length > 0) {
      matches.push({ index: result[0].match.index + index, length: result[0].match.length });
      index += result[0].match.index + result[0].match.length;
    } else {
      index += value.length;
    }
  }
  return matches;
}

function highlight(value: FsPath | EntryName, matches: Array<MatchResult>): Array<HighlightSegment> {
  const segments: Array<HighlightSegment> = [];
  let lastIndex = 0;

  for (const matchResult of matches) {
    if (matchResult.index > lastIndex) {
      segments.push({ text: value.slice(lastIndex, matchResult.index), match: false });
    }
    segments.push({ text: value.slice(matchResult.index, matchResult.index + matchResult.length), match: true });
    lastIndex = matchResult.index + matchResult.length;
  }
  if (lastIndex < value.length) {
    segments.push({ text: value.slice(lastIndex), match: false });
  }
  return segments;
}

export const SearchInternals = {
  match,
  highlight,
};

export async function* fileSearch(
  workspaceHandle: WorkspaceHandle,
  root: FsPath,
  pattern: string,
  signal: AbortSignal,
): AsyncGenerator<FileSearchResult> {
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
    const statsResult = await statFolderChildren(workspaceHandle, path, true, true);
    if (!statsResult.ok) {
      continue;
    }
    for (const entry of statsResult.value) {
      const result = match(pattern, entry.name);

      if (result.length) {
        yield {
          workspaceHandle: workspaceHandle,
          workspaceName: wkName,
          stats: entry,
          parent: path,
          titleMatch: true,
          highlightedName: highlight(entry.name, result),
          highlightedPath: highlightedParent,
        };
      } else if (highlightedParent) {
        yield {
          workspaceHandle: workspaceHandle,
          workspaceName: wkName,
          stats: entry,
          parent: path,
          titleMatch: false,
          highlightedName: undefined,
          highlightedPath: highlightedParent,
        };
      }
      if (!entry.isFile()) {
        const pathResult = match(pattern, entry.path);
        stack.push({
          path: entry.path,
          highlightedParent: pathResult.length ? highlight(entry.path, pathResult) : undefined,
        });
      }

      if (signal.aborted) {
        return;
      }
    }
  }
}
