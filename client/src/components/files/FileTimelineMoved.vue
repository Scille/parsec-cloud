<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS -->

<template>
  <file-timeline-event :event="event">
    <div class="file-timeline-moved">
      <div class="file-timeline-moved__row">
        <ion-text class="file-timeline-moved__label">
          {{ $msTranslate('FileActivity.movedFrom') }}
        </ion-text>
        <div class="file-timeline-moved__folder">
          <ms-image
            :image="Folder"
            class="file-timeline-moved__folder-icon"
          />
          <ion-text class="file-timeline-moved__folder-name">
            {{ event.previousParentName ?? $msTranslate('FileActivity.folderUnknown') }}
          </ion-text>
        </div>
      </div>
      <div class="file-timeline-moved__row">
        <ion-text class="file-timeline-moved__label">
          {{ $msTranslate('FileActivity.movedTo') }}
        </ion-text>
        <div class="file-timeline-moved__folder">
          <ms-image
            :image="Folder"
            class="file-timeline-moved__folder-icon"
          />
          <ion-text class="file-timeline-moved__folder-name">
            {{ event.parentName ?? $msTranslate('FileActivity.folderUnknown') }}
          </ion-text>
        </div>
      </div>
    </div>
  </file-timeline-event>
</template>

<script setup lang="ts">
import FileTimelineEvent from '@/components/files/FileTimelineEvent.vue';
import { FileTimelineEventMoved } from '@/parsec';
import { IonText } from '@ionic/vue';
import { Folder, MsImage } from 'megashark-lib';

defineProps<{
  event: FileTimelineEventMoved;
}>();
</script>

<style scoped lang="scss">
.file-timeline-moved {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: ms.spacing('gap-sm');
  margin: ms.spacing('padding-xs') 0 ms.spacing('padding-md');

  &__row {
    display: flex;
    align-items: center;
    gap: ms.spacing('gap-xs');
    min-width: 0;
    max-width: 100%;

    &:first-child .file-timeline-moved__folder {
      filter: grayscale(1);
      opacity: ms.opacity('8');
    }
  }

  &__folder {
    display: flex;
    align-items: center;
    gap: ms.spacing('gap-xs');
    min-width: 0;
    max-width: 100%;
    padding: ms.spacing('padding-xs') ms.spacing('padding-sm');
    background: ms.color('surface-base-default-secondary');
    border-radius: ms.radius('md');
  }

  &__label {
    flex-shrink: 0;
    @include ms.font('label-sm-medium');
    color: ms.color('text-base-description');
  }

  &__folder-icon {
    flex-shrink: 0;
    width: 1rem;
    height: 1rem;
  }

  &__folder-name {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    @include ms.font('label-sm-medium');
    color: ms.color('text-base-label');
  }
}
</style>
