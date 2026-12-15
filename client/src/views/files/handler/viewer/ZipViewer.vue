<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS -->

<template>
  <file-viewer-wrapper>
    <template #viewer>
      <ms-report-text
        v-if="error"
        :theme="MsReportTheme.Error"
      >
        {{ $msTranslate(error) }}
      </ms-report-text>
      <div>
        <header-breadcrumbs
          root-name="ARCHIVE"
          :path-nodes="breadcrumbs"
          @change="navigateTo"
          :from-header-page="false"
        />
        <ms-spinner v-show="loading" />
        <p
          v-show="currentPath !== '/'"
          @click="navigateToParent"
        >
          PARENT
        </p>
        <p>{{ currentPath }}</p>
        <ul>
          <li
            v-for="entry in currentEntries"
            :key="`${entry.path}/${entry.name}`"
            @click="entry.isFolder && navigateTo(entry)"
          >
            {{ entry.name }}<br />
            <span v-if="!entry.isFolder">
              Size: {{ $msTranslate(formatFileSize(entry.size)) }} Compressed size: {{ $msTranslate(formatFileSize(entry.compressedSize)) }}
              <br />
            </span>
            <span v-if="entry.date">{{ $msTranslate(I18n.formatDate(entry.date, 'full')) }}<br /></span>
            <ion-icon
              v-show="entry.encrypted"
              :class="entry.encrypted"
              :icon="lockClosed"
            />
            <ion-icon
              v-show="!entry.isFolder && !entry.encrypted"
              :class="entry.encrypted"
              :icon="lockOpen"
            />
          </li>
        </ul>
      </div>
    </template>
  </file-viewer-wrapper>
</template>

<script setup lang="ts">
import { formatFileSize } from '@/common/file';
import { closeFile, entryStat, EntryStatFile, FileDescriptor, openFile, Path, readFile, WorkspaceHandle } from '@/parsec';
import { FileViewerWrapper } from '@/views/files/handler/viewer';
import { FileContentInfo } from '@/views/files/handler/viewer/utils';
import { IonIcon } from '@ionic/vue';
import * as zip from '@zip.js/zip.js';
import { lockClosed, lockOpen } from 'ionicons/icons';
import { DateTime } from 'luxon';
import { I18n, MsReportText, MsReportTheme, MsSpinner } from 'megashark-lib';
import { computed, onMounted, ref, shallowRef } from 'vue';

interface ZipEntry {
  name: string;
  size: number;
  compressedSize: number;
  isFolder: boolean;
  path: string;
  encrypted: boolean;
  date?: DateTime;
}

class ParsecReader extends zip.Reader<void> {
  constructor(
    private workspaceHandle: WorkspaceHandle,
    private fd: FileDescriptor,
    fileSize: number,
  ) {
    super();
    this.size = fileSize;
  }

  async readUint8Array(offset: number, length: number): Promise<Uint8Array> {
    const result = await readFile(this.workspaceHandle, this.fd, offset, length);
    if (!result.ok) {
      throw new Error(result.error.tag);
    }
    return result.value;
  }
}

const props = defineProps<{
  contentInfo: FileContentInfo;
}>();

const loading = ref(true);
const error = ref('');
const currentPath = ref('/');
const allEntries = shallowRef<Array<ZipEntry>>([]);

const breadcrumbs = computed(() => {
  const nodes: Array<RouterPathNode> = [];
  const parts = Path.quickParse(currentPath.value);

  id: number;
  display?: string;
  title?: Translatable;
  icon?: string;
  popoverIcon?: string;
  route: Routes;
  params?: object;
  query?: Query;

  for (const [index, part] of parts.entries()) {
    nodes.push({
      id: index,
      display: part,
      title: part,

    });
  }

  return parts;
});

const currentEntries = computed(() => {
  return allEntries.value.filter((e) => e.path === currentPath.value).sort((a, b) => {
    return (Number(b.isFolder) - Number(a.isFolder) || a.name.localeCompare(b.name));
  });
});

onMounted(async () => {
  let fd: FileDescriptor | undefined = undefined;
  try {
    loading.value = true;
    const statsResult = await entryStat(props.contentInfo.workspaceHandle, props.contentInfo.path);
    if (!statsResult.ok) {
      throw new Error('Failed to stat file');
    }
    if (!statsResult.value.isFile()) {
      throw new Error('Not a file');
    }
    const fdResult = await openFile(props.contentInfo.workspaceHandle, props.contentInfo.path, { read: true });
    if (!fdResult.ok) {
      throw new Error('Failed to open file');
    }
    fd = fdResult.value;
    const reader = new ParsecReader(props.contentInfo.workspaceHandle, fd, (statsResult.value as EntryStatFile).size);
    const zipReader = new zip.ZipReader(reader);
    await loadEntries(zipReader.getEntriesGenerator());
    await zipReader.close();
  } catch (e: unknown) {
    window.nativeAPI.log('error', `Failed to load zip file: ${e}`);
    error.value = 'fileViewers.zip.loadDocumentError';
  } finally {
    if (fd) {
      await closeFile(props.contentInfo.workspaceHandle, fd);
    }
    loading.value = false;
  }
});

function navigateTo(entry: ZipEntry): void {
  currentPath.value = Path.quickJoin(entry.path, entry.name);
}

async function navigateToParent(): Promise<void> {
  if (currentPath.value !== '/') {
    currentPath.value = await Path.parent(currentPath.value);
  }
}

function splitAndNormalizePath(path: string): { path: string; name: string } {
  path = path.replaceAll('\\', '/');
  if (!path.startsWith('/')) {
    path = `/${path}`;
  }
  if (path.endsWith('/')) {
    path = path.slice(0, -1);
  }
  const { parent, current } = Path.quickParent(path);
  return { path: parent, name: current };
}

async function loadEntries(generator: AsyncGenerator<zip.Entry, boolean>): Promise<void> {
  const knownDirs = new Map<string, [string, string]>();
  const files = new Array<ZipEntry>();
  for await (const entry of generator) {
    const { path, name } = splitAndNormalizePath(entry.filename);
    if (!path.length || !name.length) {
      continue;
    }
    if (entry.directory) {
      knownDirs.set(Path.quickJoin(path, name), [path, name]);
    }
    let { parent, current } = Path.quickParent(path);
    while (current !== '/') {
      knownDirs.set(Path.quickJoin(parent, current), [parent, current]);
      ({ parent, current } = Path.quickParent(parent));
    }
    if (!entry.directory) {
      files.push({
        name: name,
        size: entry.uncompressedSize,
        compressedSize: entry.compressedSize,
        isFolder: false,
        path: path,
        date: entry.lastModDate.valueOf() > 0 ? DateTime.fromJSDate(entry.lastModDate) : undefined,
        encrypted: entry.encrypted,
      });
    }
  }
  const dirs = Array.from(knownDirs.values(), ([dirPath, dirName]) => {
    return {
      name: dirName,
      path: dirPath,
      size: 0,
      compressedSize: 0,
      encrypted: false,
      date: undefined,
      isFolder: true,
    };
  });
  allEntries.value = [...dirs, ...files];
}
</script>

<style scoped lang="scss"></style>
