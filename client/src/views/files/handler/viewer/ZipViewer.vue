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
        <!-- No navigation buttons, UX not fully optimised -->
        <header-breadcrumbs
          v-if="isLargeDisplay || breadcrumbs.length > 1"
          class="zip-viewer__breadcrumbs"
          :root-name="I18n.valueAsTranslatable(contentInfo.fileName)"
          :nodes="breadcrumbs"
          @change="onBreadcrumbClicked"
          :from-header-page="false"
        />
        <div class="zip-viewer__body">
          <ms-report-text
            class="zip-viewer__info"
            :theme="MsReportTheme.Info"
          >
            {{ $msTranslate('fileViewers.zip.previewInfo') }}
          </ms-report-text>
          <div class="zip-viewer__content">
            <ms-spinner
              v-show="loading"
              class="zip-viewer__spinner"
            />
            <div class="zip-list-header">
              <span class="zip-list-header__label zip-list-header__label--name">
                {{ $msTranslate('FoldersPage.listDisplayTitles.name') }}
              </span>
              <span class="zip-list-header__label zip-list-header__label--date">
                {{ $msTranslate('FoldersPage.listDisplayTitles.lastUpdate') }}
              </span>
              <span class="zip-list-header__label zip-list-header__label--size">
                {{ $msTranslate('FoldersPage.listDisplayTitles.size') }}
              </span>
              <span class="zip-list-header__label zip-list-header__label--space" />
            </div>
            <ul class="zip-list">
              <li
                v-for="entry in currentEntries"
                :key="`${entry.path}/${entry.name}`"
                class="zip-item"
                :class="{ 'zip-item--folder': entry.isFolder }"
                @click="entry.isFolder && navigateTo(entry)"
              >
                <div class="zip-item__name">
                  <ms-image
                    :image="entry.isFolder ? Folder : getFileIcon(entry.name)"
                    class="zip-item__icon"
                  />
                  <span
                    class="zip-item__label"
                    :title="entry.name"
                  >
                    {{ entry.name }}
                  </span>
                </div>
                <span class="zip-item__date">
                  {{ entry.date ? $msTranslate(I18n.formatDate(entry.date, 'short')) : '' }}
                </span>
                <span class="zip-item__size">
                  {{ entry.isFolder ? '' : $msTranslate(formatFileSize(entry.size)) }}
                </span>
                <div class="zip-item__space">
                  <ion-icon
                    v-if="entry.encrypted"
                    class="zip-item__lock"
                    :icon="lockClosed"
                  />
                </div>
              </li>
            </ul>
          </div>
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
import { File, Folder, I18n, MsImage, MsReportText, MsReportTheme, MsSpinner, useWindowSize } from 'megashark-lib';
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

const { isLargeDisplay } = useWindowSize();
const loading = ref(true);
const error = ref('');
const currentPath = ref('/');
const allEntries = shallowRef<Array<ZipEntry>>([]);

const breadcrumbs = computed(() => {
  const nodes: Array<BreadcrumbNode<string>> = [];
  const parts = Path.quickParse(currentPath.value);

  nodes.push({
    title: I18n.valueAsTranslatable(props.contentInfo.fileName),
    icon: File.Zip,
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

  &__body {
    display: flex;
    flex-direction: column;
    flex: 1 1 0;
    min-height: 0;
    width: 100%;
    max-width: 50rem;
    margin: 0 auto;
    padding: ms.spacing('padding-4xl') ms.spacing('padding-lg') 0;
    gap: ms.spacing('gap-2xl');

    @include ms.responsive-breakpoint('sm') {
      padding: ms.spacing('padding-2xl') ms.spacing('padding-lg') 0;
      gap: ms.spacing('gap-lg');
    }
  }

  &__info {
    flex-shrink: 0;
  }

  // Stays in place while the list below scrolls
  &__breadcrumbs {
    flex-shrink: 0;
    padding: ms.spacing('padding-lg') ms.spacing('padding-3xl');
    border-bottom: ms.border('thin') solid ms.color('border-base-default');
  }

  &__content {
    flex: 1 1 0;
    min-height: 0;
    overflow-y: auto;
    background-color: ms.color('surface-base-page');
    border: ms.border('thin') solid ms.color('border-base-default');
    border-bottom: none;
    border-radius: ms.radius('lg') ms.radius('lg') 0 0;
    box-shadow: ms.shadow('elevation-lg');
  }

  &__spinner {
    margin: ms.spacing('padding-4xl') auto;
  }
}

.zip-list-header {
  display: flex;
  position: sticky;
  top: 0;
  z-index: 1;
  background-color: ms.color('surface-base-page');
  border-bottom: ms.border('thin') solid ms.color('border-base-default');
  color: ms.color('text-base-description');

  &__label {
    display: flex;
    align-items: center;
    overflow: hidden;
    white-space: nowrap;
    text-overflow: ellipsis;
    padding: ms.spacing('padding-lg') ms.spacing('padding-3xl');

    @include ms.responsive-breakpoint('sm') {
      padding-inline: ms.spacing('padding-lg');
    }
    @include ms.font('label-xs-emphasis');

    &--name {
      flex: 1 1 0;
      min-width: 0;
    }

    &--date {
      flex: 0 0 25%;

      @include ms.responsive-breakpoint('sm') {
        display: none;
      }
    }

    &--size {
      flex: 0 0 15%;

      @include ms.responsive-breakpoint('sm') {
        display: none;
      }
    }

    &--space {
      flex: 0 0 4rem;
    }
  }
}

.zip-list {
  list-style: none;
  margin: 0;
  padding: 0;
}

.zip-item {
  display: flex;
  min-height: 3rem;
  border-bottom: ms.border('thin') solid ms.color('border-base-default');

  &--folder {
    cursor: pointer;

    &:hover {
      background-color: ms.color('surface-neutral-default-subtle-hover');
    }
  }

  &__name,
  &__date,
  &__size,
  &__space {
    display: flex;
    align-items: center;
    overflow: hidden;
    white-space: nowrap;
    text-overflow: ellipsis;
    padding: ms.spacing('padding-none') ms.spacing('padding-3xl');

    @include ms.responsive-breakpoint('sm') {
      padding: ms.spacing('padding-none') ms.spacing('padding-lg');
    }
  }

  &__name {
    flex: 1 1 0;
    min-width: 0;
    gap: ms.spacing('gap-3xl');
  }

  &__date {
    flex: 0 0 25%;

    @include ms.responsive-breakpoint('sm') {
      display: none;
    }
  }

  &__size {
    flex: 0 0 15%;

    @include ms.responsive-breakpoint('sm') {
      display: none;
    }
  }

  &__space {
    flex: 0 0 4rem;
  }

  &__icon {
    width: 2rem;
    height: 2rem;
    flex-shrink: 0;
  }

  &__label {
    @include ms.font('label-md-medium');
    color: ms.color('text-base-body');
    overflow: hidden;
    text-overflow: ellipsis;
  }

  &__date,
  &__size {
    @include ms.font('label-md-medium');
    color: ms.color('text-base-description');
    opacity: ms.opacity('8');
  }

  &__lock {
    font-size: 1rem;
    color: ms.color('icon-neutral-default');
  }
}
</style>
