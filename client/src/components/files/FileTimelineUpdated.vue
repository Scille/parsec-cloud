<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS -->

<template>
  <file-timeline-event :event="event" />
</template>

<script setup lang="ts">
import FileTimelineEvent from '@/components/files/FileTimelineEvent.vue';
import { FileTimelineEventUpdated } from '@/parsec';

defineProps<{
  event: FileTimelineEventUpdated;
}>();
</script>
