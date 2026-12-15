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
      <div class="zip-viewer">
        <header-breadcrumbs
          class="zip-viewer-breadcrumbs"
          :root-name="I18n.valueAsTranslatable(contentInfo.fileName)"
          :nodes="breadcrumbs"
          @change="onBreadcrumbClicked"
          :from-header-page="false"
        />
        <div class="zip-viewer-content">
          <ms-spinner
            v-show="loading"
            class="zip-viewer-spinner"
          />
          <ul class="zip-list">
            <li
              v-for="entry in currentEntries"
              :key="`${entry.path}/${entry.name}`"
              class="zip-item"
              :class="{ 'zip-item--folder': entry.isFolder }"
              @click="entry.isFolder && navigateTo(entry)"
            >
              <ms-image
                :image="entry.isFolder ? Folder : getFileIcon(entry.name)"
                class="zip-item__icon"
              />
              <span
                class="zip-item__name"
                :title="entry.name"
              >
                {{ entry.name }}
              </span>
              <span class="zip-item__size">
                {{ entry.isFolder ? '' : $msTranslate(formatFileSize(entry.size)) }}
              </span>
              <span class="zip-item__date">
                {{ entry.date ? $msTranslate(I18n.formatDate(entry.date, 'short')) : '' }}
              </span>
              <ion-icon
                v-if="entry.encrypted"
                class="zip-item__lock"
                :icon="lockClosed"
              />
              <span
                v-else
                class="zip-item__lock"
              />
            </li>
          </ul>
        </div>
      </div>
    </template>
  </file-viewer-wrapper>
</template>

<script setup lang="ts">
import { formatFileSize, getFileIcon } from '@/common/file';
import HeaderBreadcrumbs, { BreadcrumbNode } from '@/components/header/HeaderBreadcrumbs.vue';
import { closeFile, entryStat, EntryStatFile, FileDescriptor, openFile, Path, readFile, WorkspaceHandle } from '@/parsec';
import { FileViewerWrapper } from '@/views/files/handler/viewer';
import { FileContentInfo } from '@/views/files/handler/viewer/utils';
import { IonIcon } from '@ionic/vue';
import * as zip from '@zip.js/zip.js';
import { lockClosed } from 'ionicons/icons';
import { DateTime } from 'luxon';
import { Folder, I18n, MsImage, MsReportText, MsReportTheme, MsSpinner } from 'megashark-lib';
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
  const nodes: Array<BreadcrumbNode<string>> = [];
  const parts = Path.quickParse(currentPath.value);

  nodes.push({
    title: I18n.valueAsTranslatable('Root'),
    data: '/',
  });
  for (const [index, part] of parts.entries()) {
    nodes.push({
      title: I18n.valueAsTranslatable(part),
      data: `/${parts.slice(0, index + 1).join('/')}`,
    });
  }

  return nodes;
});

const currentEntries = computed(() => {
  return allEntries.value
    .filter((e) => e.path === currentPath.value)
    .sort((a, b) => {
      return Number(b.isFolder) - Number(a.isFolder) || a.name.localeCompare(b.name);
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

async function onBreadcrumbClicked(node: BreadcrumbNode<string>): Promise<void> {
  console.log(node.data);
  currentPath.value = node.data;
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

<style scoped lang="scss">
.zip-viewer {
  display: flex;
  flex-direction: column;
  width: 100%;
  height: 100%;
  background-color: ms.color('surface-base-default');
}

// Stays in place while the list below scrolls
.zip-viewer-breadcrumbs {
  flex-shrink: 0;
  padding: ms.spacing('padding-lg') ms.spacing('padding-3xl');
  border-bottom: ms.border('thin') solid ms.color('border-base-default');
}

.zip-viewer-content {
  flex: 1 1 0;
  min-height: 0;
  overflow-y: auto;
}

.zip-viewer-spinner {
  margin: ms.spacing('padding-4xl') auto;
}

.zip-list {
  list-style: none;
  margin: 0;
  padding: ms.spacing('padding-sm') ms.spacing('padding-lg');
}

.zip-item {
  display: grid;
  // icon | name | size | date | lock
  grid-template-columns: 2rem minmax(0, 1fr) 7rem 9rem 1.5rem;
  align-items: center;
  gap: ms.spacing('gap-lg');
  padding: ms.spacing('padding-sm') ms.spacing('padding-lg');
  border-radius: ms.radius('md');
  color: ms.color('text-base-body');

  &:hover {
    background-color: ms.color('surface-neutral-default-subtle-hover');
  }

  &--folder {
    cursor: pointer;
  }

  &__icon {
    width: 2rem;
    height: 2rem;
  }

  &__name {
    @include ms.font('label-md-medium');
    color: ms.color('text-base-heading');
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  &__size,
  &__date {
    @include ms.font('body-sm-regular');
    color: ms.color('text-base-description');
    white-space: nowrap;
  }

  &__size {
    text-align: right;
  }

  &__lock {
    font-size: 1rem;
    color: ms.color('icon-neutral-default');
  }
}
</style>
