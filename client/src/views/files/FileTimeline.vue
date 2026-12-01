<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS -->

<template>
  <div class="file-activity">
    <div class="file-activity-header">
      <div class="file-activity-header__top">
        <div class="file-activity-header__text">
          <ion-text class="file-activity-header__title">
            {{ $msTranslate('FileActivity.title') }}
          </ion-text>
          <ion-text class="file-activity-header__subtitle">
            {{ entry.name }}
          </ion-text>
        </div>
        <ion-button
          class="file-activity-header__close"
          fill="clear"
          slot="icon-only"
          @click="sidePopoverMenu.close()"
        >
          <ion-icon :icon="close" />
        </ion-button>
      </div>
      <ms-report-text
        class="file-activity-header__experimental"
        :theme="MsReportTheme.Warning"
      >
        {{ $msTranslate('FileActivity.experimental') }}
      </ms-report-text>
    </div>

    <div class="file-activity-body">
      <ms-spinner
        v-if="loading"
        class="file-activity-spinner"
      />
      <div
        v-else-if="error"
        class="file-activity-empty"
      >
        <ms-report-text :theme="MsReportTheme.Error">
          {{ $msTranslate('FileActivity.loadError') }}
        </ms-report-text>
      </div>
      <!-- Manage empty state -->
      <div
        v-else-if="groupedEvents.size === 0"
        class="file-activity-empty"
      >
        <ion-text class="file-activity-empty__text">
          {{ $msTranslate('FileActivity.noActivity') }}
        </ion-text>
      </div>
      <template v-else>
        <div
          v-for="[day, events] in groupedEvents"
          :key="day.toISO() || ''"
          class="activity-group"
        >
          <ion-text class="activity-group__title">
            {{ $msTranslate(I18n.formatDate(day, 'short')) }}
          </ion-text>
          <div class="activity-group__events">
            <div
              v-for="event in events"
              :key="event.occurredAt.toISO() || ''"
              class="activity-event"
            >
              <file-timeline-created
                v-if="event.tag === FileTimelineEventTag.Created"
                :event="event"
              />
              <file-timeline-updated
                v-else-if="event.tag === FileTimelineEventTag.Updated"
                :event="event"
              />
              <file-timeline-moved
                v-else-if="event.tag === FileTimelineEventTag.Moved"
                :event="event"
              />
            </div>
          </div>
        </div>
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
import { FileTimelineCreated, FileTimelineMoved, FileTimelineUpdated } from '@/components/files';
import { EntryStat, FileTimelineEvent, FileTimelineEventTag, getFileTimeline, WorkspaceInfo } from '@/parsec';
import { useSidePopoverMenu } from '@/services/sidePopoverMenu';
import { IonButton, IonIcon, IonText } from '@ionic/vue';
import { close } from 'ionicons/icons';
import { DateTime } from 'luxon';
import { I18n, MsReportText, MsReportTheme, MsSpinner } from 'megashark-lib';
import { computed, onMounted, ref } from 'vue';

const props = defineProps<{
  workspace: WorkspaceInfo;
  entry: EntryStat;
}>();

const sidePopoverMenu = useSidePopoverMenu();
const loading = ref(true);
const rawEvents = ref<Array<FileTimelineEvent>>([]);
const error = ref(false);

const groupedEvents = computed(() => {
  const grouped: Map<DateTime, Array<FileTimelineEvent>> = new Map();
  if (rawEvents.value.length === 0) {
    return grouped;
  }
  let group = { day: rawEvents.value[0].occurredAt, events: new Array<FileTimelineEvent>() };
  for (const event of rawEvents.value) {
    if (!event.occurredAt.hasSame(group.day, 'day')) {
      if (group.events.length > 0) {
        grouped.set(group.day, group.events);
      }
      group = { day: event.occurredAt, events: new Array<FileTimelineEvent>() };
    }
    group.events.push(event);
  }
  if (group.events.length > 0) {
    grouped.set(group.day, group.events);
  }
  return grouped;
});

onMounted(async () => {
  try {
    loading.value = true;
    const result = await getFileTimeline(props.workspace, props.entry.id);
    if (!result.ok) {
      error.value = true;
    } else {
      rawEvents.value = result.value;
    }
  } finally {
    loading.value = false;
  }
});
</script>

<style scoped lang="scss">
.file-activity {
  display: flex;
  flex-direction: column;
  height: 100%;
  position: relative;
  background: ms.color('surface-base-default');

  &::after {
    content: '';
    position: absolute;
    bottom: 0;
    left: 0;
    right: 0;
    height: 5rem;
    background: linear-gradient(to bottom, transparent, ms.color('surface-base-default'));
    pointer-events: none;
  }
}

.file-activity-header {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: ms.spacing('gap-lg');
  flex-shrink: 0;
  padding: ms.spacing('padding-5xl') ms.spacing('padding-4xl') ms.spacing('padding-4xl') ms.spacing('padding-5xl');
  border-bottom: ms.border('thin') solid ms.color('border-neutral-default-subtle');

  &__top {
    display: flex;
    align-items: flex-start;
    gap: ms.spacing('gap-3xl');
    width: 100%;
  }

  &__text {
    display: flex;
    flex-direction: column;
    gap: ms.spacing('gap-sm');
    flex: 1;
    min-width: 0;
    overflow-wrap: break-word;
  }

  &__title {
    @include ms.font('heading-h3');
    color: ms.color('text-base-heading');
  }

  &__subtitle {
    @include ms.font('body-sm-regular');
    color: ms.color('text-base-description');
  }

  &__experimental {
    width: 100%;
  }

  &__close {
    --color: #{ms.color('icon-neutral-default')};
    --color-hover: #{ms.color('icon-neutral-default-hover')};
    --background: transparent;
    --background-hover: #{ms.color('surface-neutral-default-subtle-hover')};
    width: ms.size('xl');
    min-width: ms.size('xl');
    height: ms.size('xl');
    min-height: ms.size('xl');
    position: relative;
    right: -0.5rem;
    top: -1rem;

    &::part(native) {
      padding: ms.spacing('padding-xs');
    }

    ion-icon {
      font-size: ms.size('md');
      max-width: none;
    }
  }
}

.file-activity-body {
  display: flex;
  flex-direction: column;
  gap: ms.spacing('gap-4xl');
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: ms.spacing('padding-4xl') ms.spacing('padding-5xl') ms.spacing('padding-9xl');
}

.file-activity-spinner {
  align-self: center;
}

.file-activity-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: ms.spacing('gap-3xl');
  flex: 1;

  &__text {
    @include ms.font('body-md-medium');
    color: ms.color('text-base-description');
    text-align: center;
  }
}

.activity-group {
  display: flex;
  flex-direction: column;
  gap: ms.spacing('gap-2xl');

  &__title {
    @include ms.font('label-sm-medium');
    color: ms.color('text-base-description');
  }

  &__events {
    display: flex;
    flex-direction: column;
  }
}

.activity-event {
  // Event content is styled in the FileTimeline* components, only the last event's
  // trailing line and bottom padding are handled here.
  &:last-child {
    :deep(.activity-event-timeline__line) {
      display: none;
    }

    :deep(.activity-event-content) {
      padding-bottom: 0;
    }
  }
}
</style>
