<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS -->

<template>
  <div class="file-timeline-event">
    <div class="activity-event-timeline">
      <div
        class="activity-event-timeline__icon"
        :class="{
          'activity-event-timeline__icon--success': event.tag === FileTimelineEventTag.Created,
          'activity-event-timeline__icon--brand-subtle': event.tag === FileTimelineEventTag.Updated,
          'activity-event-timeline__icon--neutral-subtle': event.tag === FileTimelineEventTag.Moved,
        }"
      >
        <ion-icon :icon="eventDetails[event.tag].icon" />
      </div>
      <div class="activity-event-timeline__line" />
    </div>
    <div class="activity-event-content">
      <ms-rich-text
        class="activity-event-content__text"
        :text="{
          key: eventDetails[event.tag].titleKey,
          data: {
            author: event.author?.label ?? I18n.translate('FileActivity.authorUnknown'),
          },
        }"
      />
      <slot />
      <ion-text class="activity-event-content__date">
        {{ $msTranslate(I18n.formatDate(event.occurredAt, 'full')) }}
      </ion-text>
    </div>
  </div>
</template>

<script setup lang="ts">
import { FileTimelineEvent, FileTimelineEventTag } from '@/parsec';
import { IonIcon, IonText } from '@ionic/vue';
import { create, document as documentIcon, returnDownForward } from 'ionicons/icons';
import { I18n, MsRichText } from 'megashark-lib';

const eventDetails: Record<
  FileTimelineEventTag,
  {
    icon: string;
    titleKey: string;
  }
> = {
  [FileTimelineEventTag.Created]: {
    icon: documentIcon,
    titleKey: 'FileActivity.created',
  },
  [FileTimelineEventTag.Updated]: {
    icon: create,
    titleKey: 'FileActivity.updated',
  },
  [FileTimelineEventTag.Moved]: {
    icon: returnDownForward,
    titleKey: 'FileActivity.moved',
  },
};

defineProps<{
  event: FileTimelineEvent;
}>();
</script>

<style scoped lang="scss">
.file-timeline-event {
  display: flex;
  align-items: stretch;
  gap: ms.spacing('gap-2xl');
  height: 100%;
}

.activity-event-timeline {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: ms.spacing('gap-sm');
  flex-shrink: 0;
  width: ms.size('lg');

  &__icon {
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
    width: ms.size('lg');
    height: ms.size('lg');
    border-radius: ms.radius('full');
    border: ms.border('thin') solid transparent;

    ion-icon {
      font-size: 1rem;
    }

    &--success {
      background: ms.color('surface-success-default');
      border-color: ms.color('border-success-default');
      color: ms.color('icon-on-color-label');
    }

    &--brand-subtle {
      background: ms.color('surface-brand-default-subtle');
      border-color: ms.color('border-brand-default-subtle');
      color: ms.color('icon-brand-default');
    }

    &--neutral-subtle {
      background: ms.color('surface-neutral-default-subtle');
      border-color: ms.color('border-neutral-default-subtle');
      color: ms.color('icon-neutral-default');
    }
  }

  &__line {
    flex: 1;
    width: ms.border('thin');
    background: ms.color('border-base-default');
  }
}

.activity-event-content {
  display: flex;
  flex-direction: column;
  gap: ms.spacing('gap-xs');
  flex: 1;
  min-width: 0;
  padding: ms.spacing('padding-md') 0 ms.spacing('padding-3xl');
  overflow-wrap: break-word;
  @include ms.font('body-md-regular');
  color: ms.color('text-base-body');

  &__date {
    @include ms.font('body-sm-regular');
    color: ms.color('text-base-description');
  }
}
</style>
