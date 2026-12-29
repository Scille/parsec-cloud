<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS -->

<template>
  <div class="header-breadcrumbs">
    <ion-breadcrumbs
      v-if="isLargeDisplay"
      class="breadcrumb"
      @ion-collapsed-click="openPopover($event)"
      :max-items="maxShown"
      :items-before-collapse="itemsBeforeCollapse"
      :items-after-collapse="itemsAfterCollapse"
    >
      <ion-breadcrumb
        v-for="(node, index) in nodes"
        :path="node"
        class="breadcrumb-element"
        :key="index"
        ref="breadcrumb"
      >
        <div
          @click="$emit('change', node)"
          class="breadcrumb-item-content"
        >
          <ion-icon
            class="main-icon"
            v-if="node.icon && isIonIcon(node.icon)"
            :icon="node.icon"
          />
          <ms-image
            class="main-image"
            v-else-if="node.icon"
            :image="node.icon"
          />
          <div
            class="breadcrumb-text"
            v-if="node.title"
          >
            {{ $msTranslate(node.title) }}
          </div>
        </div>
      </ion-breadcrumb>
    </ion-breadcrumbs>
    <div
      v-if="isSmallDisplay && props.nodes.length > 0"
      class="breadcrumb-file-mobile"
      :class="{ is_browsing: props.nodes.length > (fromHeaderPage ? 2 : 1) }"
      @click="props.nodes.length > (fromHeaderPage ? 2 : 1) ? openPopover($event) : null"
    >
      <ion-text class="breadcrumb-file-mobile__title">{{ $msTranslate(currentFolderName) }}</ion-text>
      <ion-icon
        v-if="props.nodes.length > (fromHeaderPage ? 2 : 1)"
        class="breadcrumb-file-mobile__icon"
        :icon="chevronDown"
      />
    </div>
    <ms-feedback-button
      fill="clear"
      size="small"
      class="copy-path-button color-secondary"
      v-if="nodes.length > 1 && props.onCopy"
      :callback="onCopyClicked"
      :normal-state="{ text: '', icon: copy }"
      :success-state="{ text: '', icon: checkmark }"
      :failure-state="{ text: '', icon: closeCircle }"
    />
  </div>
</template>

<script lang="ts">
export interface BreadcrumbNode<T = unknown> {
  title: Translatable;
  icon?: string;
  popoverIcon?: string;
  data: T;
}
</script>

<script setup lang="ts" generic="T">
import HeaderBreadcrumbPopover from '@/components/header/HeaderBreadcrumbPopover.vue';
import { IonBreadcrumb, IonBreadcrumbs, IonIcon, IonText, popoverController } from '@ionic/vue';
import { checkmark, chevronDown, closeCircle, copy } from 'ionicons/icons';
import { MsFeedbackButton, MsImage, Translatable, useWindowSize } from 'megashark-lib';
import { computed, ComputedRef, onMounted, onUnmounted, ref, useTemplateRef, watch } from 'vue';

const props = withDefaults(
  defineProps<{
    rootName: Translatable;
    nodes: Array<BreadcrumbNode<T>>;
    itemsBeforeCollapse?: number;
    itemsAfterCollapse?: number;
    maxShown?: number;
    fromHeaderPage?: boolean;
    availableWidth?: number;
    onCopy?: (node: BreadcrumbNode<T>) => Promise<boolean>;
  }>(),
  {
    itemsBeforeCollapse: 2,
    itemsAfterCollapse: 1,
    maxShown: 3,
    fromHeaderPage: false,
    availableWidth: 0,
    onCopy: undefined,
  },
);

const { windowWidth, isLargeDisplay, isSmallDisplay } = useWindowSize();
const breadcrumbRef = useTemplateRef<HTMLIonBreadcrumbElement>('breadcrumb');
const breadcrumbWidthProperty = ref('');

const watchWindowWidthCancel = watch(windowWidth, () => {
  setBreadcrumbWidth();
});

const watchNodeSizeCancel = watch(
  () => props.nodes.length,
  () => {
    setBreadcrumbWidth();
  },
);

const emits = defineEmits<{
  (e: 'change', node: BreadcrumbNode<T>): void;
}>();

onMounted(() => {
  setBreadcrumbWidth();
});

onUnmounted(() => {
  watchWindowWidthCancel();
  watchNodeSizeCancel();
});

const currentFolderName: ComputedRef<Translatable> = computed(() => {
  if (props.nodes.length === 0) {
    return '';
  }

  if (props.nodes.length === 1) {
    return props.rootName;
  }

  const lastNode = props.nodes[props.nodes.length - 1];
  return lastNode.title;
});

async function onCopyClicked(): Promise<boolean | undefined> {
  const lastNode = props.nodes.at(-1);
  if (!lastNode || !props.onCopy) {
    return false;
  }
  return await props.onCopy(lastNode);
}

function isIonIcon(content: string): boolean {
  return content.startsWith('data:image/svg+xml;utf-8,');
}

function setBreadcrumbWidth(): void {
  if (props.availableWidth > 0 && breadcrumbRef.value) {
    let visibleNodes = Math.min(props.nodes.length, props.maxShown);
    let breadcrumbWidth = props.availableWidth - 1;

    if (props.nodes.length > props.maxShown || (isSmallDisplay.value && props.nodes.length !== 1)) {
      // Deduce collapsed element or popover button width if present
      breadcrumbWidth -= props.fromHeaderPage && isLargeDisplay.value ? 4.125 : 5.375;
    }

    if (isLargeDisplay.value) {
      if (props.nodes.length <= props.maxShown) {
        // Deduce separator(s) width if present, 1.25 rem / separator
        breadcrumbWidth -= props.fromHeaderPage || props.nodes.length === 2 ? 1.25 : 2.5;
      }
      if (props.fromHeaderPage) {
        // First element is static in headerpage, we deduce its 2.4rem width
        visibleNodes -= 1;
        breadcrumbWidth -= 2.4;
      }
      // Small display only has one element so this division is done only on large display
      breadcrumbWidth /= visibleNodes;
    }
    breadcrumbWidthProperty.value = `${breadcrumbWidth}rem`;
  }
}

function getCollapsedItems(): Array<BreadcrumbNode<T>> {
  if (isLargeDisplay.value) {
    return props.nodes.slice(props.itemsBeforeCollapse, props.itemsBeforeCollapse + props.nodes.length - props.maxShown);
  }
  return props.nodes.slice(0, props.nodes.length - 1);
}

async function openPopover(event: Event): Promise<void> {
  const popover = await popoverController.create({
    component: HeaderBreadcrumbPopover,
    cssClass: 'breadcrumbs-popover',
    alignment: 'center',
    event: event,
    showBackdrop: false,
    componentProps: {
      breadcrumbs: getCollapsedItems(),
    },
  });
  await popover.present();
  const result = await popover.onDidDismiss();
  await popover.dismiss();
  if (result.data && result.data.breadcrumb) {
    emits('change', result.data.breadcrumb);
  }
}
</script>

<style scoped lang="scss">
.header-breadcrumbs {
  display: flex;
  align-items: center;
  width: 100%;

  @include ms.responsive-breakpoint('sm') {
    white-space: nowrap;
    text-overflow: ellipsis;
    overflow: hidden;
  }
}

.breadcrumb {
  padding: ms.spacing('padding-none');
  opacity: ms.opacity('7');
  display: flex;
  flex-wrap: nowrap;
  user-select: none;

  &-item-content {
    display: flex;
    align-items: center;
    gap: ms.spacing('gap-lg');
    width: 100%;
    padding: ms.spacing('padding-sm') ms.spacing('padding-lg');
    position: relative;
    cursor: pointer;

    &::after {
      content: '';
      position: absolute;
      width: 100%;
      height: 100%;
      opacity: ms.opacity('6');
      z-index: -10;
      left: 0;
      border-radius: ms.radius('lg');
    }

    &:hover:not(.breadcrumb-collapsed) {
      color: ms.color('text-neutral-default-hover');
      position: relative;

      .main-icon {
        color: ms.color('text-neutral-default-hover');
      }

      &::after {
        background: ms.color('surface-neutral-default-subtle-hover');
      }
    }
  }

  &-element {
    --color: #{ms.color('text-base-label')};
    @include ms.font('label-md-medium');

    .main-icon {
      font-size: 1.125rem;
    }

    .main-image {
      width: 1.125rem;
      height: 1.125rem;
    }

    &::part(native) {
      cursor: default;
      padding: ms.spacing('padding-none');
      max-width: calc(v-bind(breadcrumbWidthProperty));
    }

    &:nth-child(1) {
      &::part(native) {
        display: flex;
        gap: ms.spacing('gap-lg');
      }
    }

    &::part(separator) {
      margin-inline: 0;
      color: ms.color('text-neutral-default');
    }

    &::part(collapsed-indicator) {
      border-radius: ms.radius('lg');
      background: ms.color('surface-neutral-default-subtle');
      color: ms.color('text-neutral-default');
      margin-inline: 0.5rem;
    }
  }

  // Defined by ionic
  // eslint-disable-next-line vue-scoped-css/no-unused-selector
  &-active {
    @include ms.font('label-md-emphasis');
    pointer-events: none;

    &::part(native) {
      cursor: default;
    }
  }

  &-text {
    overflow-x: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
}

.breadcrumb-file-mobile {
  display: flex;
  align-items: center;
  gap: ms.spacing('gap-md');
  padding: ms.spacing('padding-lg') ms.spacing('padding-2xl');
  border-radius: ms.radius('lg');
  overflow: hidden;
  width: fit-content;
  white-space: nowrap;
  text-overflow: ellipsis;

  * {
    transition: all 0.15s ease-in-out;
  }

  &__title {
    @include ms.font('heading-h4');
    color: ms.color('text-brand-default');
    white-space: nowrap;
    text-overflow: ellipsis;
    overflow: hidden;
  }

  &__icon {
    color: ms.color('text-base-body');
    font-size: 0.75rem;
    padding: ms.spacing('padding-xs');
    flex-shrink: 0;
    border-radius: ms.radius('full');
    background: ms.color('surface-neutral-default-subtle');
  }

  &.is_browsing {
    cursor: pointer;
    transition: all 0.15s ease-in-out;

    &:hover {
      background: ms.color('surface-neutral-default-subtle-hover');

      .breadcrumb-file-mobile__icon {
        background: ms.color('surface-neutral-default-subtle-pressed');
        color: ms.color('icon-neutral-default');
      }
    }
  }
}

.copy-path-button {
  opacity: 0;
  transform: scale(0.9);
  transition: opacity 0.15s ease-in-out;
}

.header-breadcrumbs:hover {
  .copy-path-button {
    opacity: ms.opacity('10');
  }
}
</style>
