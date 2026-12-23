<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS -->

<template>
  <ion-page>
    <ion-header
      v-if="showHeader"
      id="connected-header"
    >
      <!-- Offline banner (small display)-->
      <template v-if="isSmallDisplay">
        <ion-text
          v-if="connectionRestored"
          class="offline-restored offline-banner"
        >
          <ms-image
            class="offline-icon button-icon-left"
            :image="WifiIcon"
          />
          {{ $msTranslate('HeaderPage.offline.restored') }}
        </ion-text>
        <ion-button
          v-else-if="!isOnline"
          class="offline-button offline-banner color-secondary"
          fill="solid"
          expand="full"
          @click="openOfflineModal()"
        >
          <ms-image
            class="offline-icon button-icon-left"
            :image="WifiOffIcon"
          />
          {{ $msTranslate('HeaderPage.offline.title') }}
        </ion-button>
      </template>

      <!-- Archived / trashed workspace banner in small display -->
      <ion-text
        v-if="isSmallDisplay && workspaceIsArchivedOrTrashed"
        class="header-archived"
      >
        <ion-icon
          :icon="currentWorkspace?.isArchived ? archive : trash"
          class="header-archived__icon"
        />
        {{
          currentWorkspace?.isArchived
            ? $msTranslate('WorkspacesPage.archiveWorkspace.isArchived')
            : $msTranslate('WorkspacesPage.archiveWorkspace.isTrashed')
        }}
      </ion-text>

      <ion-toolbar
        class="topbar"
        :class="currentRouteIs(Routes.History) ? 'topbar-history' : ''"
      >
        <!-- Sidebar toggle icon -->
        <ms-image
          v-if="isLargeDisplay"
          slot="start"
          id="trigger-toggle-menu-button"
          class="topbar-button__item"
          @click="isSidebarMenuVisible ? hideSidebarMenu() : resetSidebarMenu()"
          :image="SidebarToggle"
        />

        <div
          class="topbar-left"
          ref="topbarLeft"
        >
          <!-- Back button -->
          <div
            class="topbar-left-content"
            ref="backBlock"
            v-if="hasHistory() && !currentRouteIsWorkspaceManagementRoute()"
          >
            <header-back-button
              :short="currentRouteIsFileRoute()"
              class="topbar-left__back-button"
            />
          </div>

          <!-- Route title -->
          <div
            v-if="showRouteTitle"
            class="topbar-left-text"
          >
            <ion-label
              class="topbar-left-text__title"
              :class="hasHistory() || isLargeDisplay ? 'align-center' : 'align-left'"
            >
              {{ $msTranslate(routeTitle) }}
            </ion-label>
          </div>

          <!-- Breadcrumbs -->
          <div
            class="topbar-left__breadcrumb"
            v-if="currentRouteIs(Routes.Documents) || (currentRouteIs(Routes.Workspaces) && isLargeDisplay)"
          >
            <header-breadcrumbs
              :root-name="I18n.valueAsTranslatable(currentWorkspace?.name ?? '')"
              :nodes="breadcrumbNodes"
              @change="onNodeSelected"
              :on-copy="onCopyPath"
              :from-header-page="true"
              :available-width="breadcrumbsWidth"
            />
          </div>

          <!-- Workspace small display switch modal button (all/archived/bin) -->
          <div
            v-if="isSmallDisplay && currentRouteIsWorkspaceManagementRoute() && userInfo"
            class="topbar-left-workspaces-mobile"
          >
            <ion-text class="topbar-left-workspaces-mobile__orga">{{ userInfo.organizationId }}</ion-text>
            <div
              class="topbar-left-workspaces-mobile-dropdown"
              @click="openWorkspacesSwitchModal"
            >
              <ion-icon
                v-if="currentRouteIsOneOf([Routes.Archived, Routes.Trash])"
                :icon="currentRouteIs(Routes.Archived) ? archive : trash"
                class="contextual-icon"
              />
              <ion-text class="topbar-left-workspaces-mobile-dropdown__title">
                {{ $msTranslate(workspaceSwitchModalTitle) }}
              </ion-text>
              <ion-icon
                :icon="chevronDown"
                class="topbar-left-workspaces-mobile-dropdown__icon"
              />
            </div>
          </div>
        </div>

        <!-- Top-right buttons -->
        <ion-buttons
          slot="primary"
          class="topbar-right"
        >
          <global-search-input />

          <template v-if="!currentRouteIsOneOf([Routes.History, Routes.MyProfile, Routes.Invitations])">
            <div
              v-if="showInvitationsButton || (isSmallDisplay && !currentRouteIsWorkspaceManagementRoute())"
              class="topbar-right-buttons"
            >
              <!-- Invitations button -->
              <invitations-button v-if="showInvitationsButton" />

              <!-- Small display options button -->
              <ion-button
                v-if="isSmallDisplay && !currentRouteIsWorkspaceManagementRoute()"
                slot="icon-only"
                fill="outline"
                class="topbar-right-buttons__item color-secondary"
                id="trigger-contextual-menu-button"
                @click="openContextualMenu($event)"
                ref="contextualMenuButton"
              >
                <ion-icon :icon="ellipsisHorizontal" />
              </ion-button>
            </div>
          </template>

          <!-- Shamir status -->
          <div
            v-if="shamirAlert"
            class="shamir-alert"
            :class="{
              'shamir-alert--danger': shamirStatus === SelfShamirRecoveryInfoTag.SetupButUnusable,
              'shamir-alert--warning': shamirStatus === SelfShamirRecoveryInfoTag.SetupWithRevokedRecipients,
            }"
            role="button"
            @click="goToShamir"
          >
            <div class="shamir-alert__icon">
              <ion-icon :icon="shamirAlert.icon" />
            </div>
            <div class="shamir-alert__text">
              <ion-text class="shamir-alert__title">
                {{ $msTranslate(shamirAlert.title) }}
              </ion-text>
              <ion-text class="shamir-alert__action">
                {{ $msTranslate(shamirAlert.action) }}
                <ion-icon :icon="chevronForward" />
              </ion-text>
            </div>
          </div>

          <!-- Offline button -->
          <template v-if="!isSmallDisplay">
            <ion-text
              v-if="connectionRestored"
              class="offline-restored"
            >
              <ms-image
                class="offline-icon button-icon-left"
                :image="WifiIcon"
              />
              {{ $msTranslate('HeaderPage.offline.restored') }}
            </ion-text>
            <ion-button
              v-else-if="!isOnline"
              class="offline-button color-secondary"
              fill="solid"
              @click="openOfflineModal()"
            >
              <ms-image
                class="offline-icon button-icon-left"
                :image="WifiOffIcon"
              />
              {{ $msTranslate('HeaderPage.offline.title') }}
            </ion-button>
          </template>
          <!-- Profile button -->
          <profile-header-organization
            v-if="isLargeDisplay"
            id="profile-button"
            :name="userInfo ? userInfo.humanHandle.label : ''"
            :email="userInfo ? userInfo.humanHandle.email : ''"
            :profile="userInfo ? userInfo.currentProfile : UserProfile.Outsider"
            class="profile-header"
          />
        </ion-buttons>
      </ion-toolbar>

      <small-display-security-recommendations
        v-if="showSmallDisplaySecurityRecommendations"
        @click="openSecurityWarningsModal()"
        :user-profile="userInfo ? userInfo.currentProfile : UserProfile.Outsider"
        :security-warnings="securityWarnings!"
      />
    </ion-header>

    <ion-content>
      <ion-router-outlet />
    </ion-content>
  </ion-page>
</template>

<script setup lang="ts">
import WifiIcon from '@/assets/images/wifi-icon.svg?raw';
import WifiOffIcon from '@/assets/images/wifi-off-icon.svg?raw';
import { pxToRem } from '@/common/utils';
import HeaderBackButton from '@/components/header/HeaderBackButton.vue';
import HeaderBreadcrumbs, { BreadcrumbNode } from '@/components/header/HeaderBreadcrumbs.vue';
import InvitationsButton from '@/components/header/InvitationsButton.vue';
import SmallDisplaySecurityRecommendations from '@/components/header/SmallDisplaySecurityRecommendations.vue';
import { RecommendationAction, SecurityWarnings, getSecurityWarnings } from '@/components/misc';
import RecommendationChecklistPopoverModal from '@/components/misc/RecommendationChecklistPopoverModal.vue';
import {
  ClientInfo,
  Path,
  SelfShamirRecoveryInfoTag,
  UserProfile,
  WorkspaceInfo,
  WorkspaceRole,
  getClientInfo,
  getShamirRecoveryStatus,
  getWorkspaceInfo,
} from '@/parsec';
import {
  ProfilePages,
  Query,
  Routes,
  currentRouteIs,
  currentRouteIsFileRoute,
  currentRouteIsLoggedRoute,
  currentRouteIsOneOf,
  currentRouteIsUserRoute,
  currentRouteIsWorkspaceManagementRoute,
  getCurrentRouteName,
  getCurrentRouteParams,
  getDocumentPath,
  getWorkspaceHandle,
  hasHistory,
  navigateTo,
  routerGoBack,
  watchRoute,
} from '@/router';
import {
  EventData,
  EventDistributor,
  EventDistributorKey,
  Events,
  OpenContextualMenuData,
  WorkspaceRoleUpdateData,
} from '@/services/eventDistributor';
import useHeaderControl from '@/services/headerControl';
import { HotkeyGroup, HotkeyManager, HotkeyManagerKey, Modifiers, Platforms } from '@/services/hotkeyManager';
import { Information, InformationLevel, InformationManager, InformationManagerKey, PresentationMode } from '@/services/informationManager';
import useSidebarMenu from '@/services/sidebarMenu';
import ProfileHeaderOrganization from '@/views/header/ProfileHeaderOrganization.vue';
import WorkspaceSwitchModal from '@/views/header/WorkspaceSwitchModal.vue';
import GlobalSearchInput from '@/views/search/GlobalSearchInput.vue';
import { openSettingsModal } from '@/views/settings';
import {
  IonButton,
  IonButtons,
  IonContent,
  IonHeader,
  IonIcon,
  IonLabel,
  IonPage,
  IonRouterOutlet,
  IonText,
  IonToolbar,
  modalController,
} from '@ionic/vue';
import { alertCircle, archive, chevronDown, chevronForward, ellipsisHorizontal, home, trash, warning } from 'ionicons/icons';
import { Clipboard, I18n, MsImage, MsModalResult, SidebarToggle, Translatable, useWindowSize } from 'megashark-lib';
import { Ref, computed, inject, onMounted, onUnmounted, ref, useTemplateRef, watch } from 'vue';

interface RouteData {
  route: Routes;
  params?: object;
  query?: Query;
}

const { windowWidth, isLargeDisplay, isSmallDisplay } = useWindowSize();
const hotkeyManager: HotkeyManager = inject(HotkeyManagerKey)!;
const informationManager: Ref<InformationManager> = inject(InformationManagerKey)!;

let hotkeys: HotkeyGroup | null = null;
let eventDistributorCbId: string | null = null;
const { isVisible: isSidebarMenuVisible, reset: resetSidebarMenu, hide: hideSidebarMenu } = useSidebarMenu();
const { isHeaderVisible } = useHeaderControl();
const userInfo: Ref<ClientInfo | null> = ref(null);
const breadcrumbNodes: Ref<BreadcrumbNode<RouteData>[]> = ref([]);
const eventDistributor: Ref<EventDistributor> = inject(EventDistributorKey)!;
const securityWarnings = ref<SecurityWarnings | undefined>();
const isOnline = ref(false);
const connectionRestored = ref(false);
const workspaceIsArchivedOrTrashed = computed(
  () => currentWorkspace.value && (currentWorkspace.value.isArchived || currentWorkspace.value.isTrashed),
);
const shamirStatus = ref<SelfShamirRecoveryInfoTag>(SelfShamirRecoveryInfoTag.NeverSetup);
const shamirAlert = computed(() => {
  switch (shamirStatus.value) {
    case SelfShamirRecoveryInfoTag.SetupButUnusable:
      return {
        icon: alertCircle,
        title: 'HeaderPage.shamir.unusable.title',
        action: 'HeaderPage.shamir.unusable.action',
      };
    case SelfShamirRecoveryInfoTag.SetupWithRevokedRecipients:
      return {
        icon: warning,
        title: 'HeaderPage.shamir.revokedRecipients.title',
        action: 'HeaderPage.shamir.revokedRecipients.action',
      };
    default:
      return undefined;
  }
});

const showHeader = computed(() => {
  // Override visibility for specific routes
  if (currentRouteIs(Routes.FileHandler) || currentRouteIsUserRoute() || currentRouteIsFileRoute()) {
    return isHeaderVisible();
  }
  // Hide header on small displays for specific routes
  if (isSmallDisplay.value && (currentRouteIs(Routes.Organization) || currentRouteIs(Routes.MyProfile))) {
    return false;
  }
  return true;
});
const breadcrumbsWidth = ref(0);
const backBlockRef = useTemplateRef('backBlock');
const topbarLeftRef = useTemplateRef('topbarLeft');
const showRouteTitle = computed(
  () => !currentRouteIsFileRoute() && !(isSmallDisplay.value && currentRouteIsOneOf([Routes.Archived, Routes.Trash])),
);
const showInvitationsButton = computed(() => currentRouteIsOneOf([Routes.Workspaces, Routes.Archived, Routes.Trash, Routes.Users]));
const showSmallDisplaySecurityRecommendations = computed(() => {
  return (
    !currentRouteIsOneOf([Routes.Invitations, Routes.History, Routes.Archived, Routes.Trash]) &&
    isSmallDisplay.value &&
    securityWarnings.value &&
    (!securityWarnings.value.hasMultipleDevices ||
      !securityWarnings.value.hasRecoveryDevice ||
      securityWarnings.value.soloOwnerWorkspaces.length > 0) &&
    !currentWorkspace.value?.isArchived &&
    !currentWorkspace.value?.isTrashed
  );
});
const workspaceSwitchModalTitle = computed(() => {
  if (currentRouteIs(Routes.Archived)) {
    return 'HeaderPage.titles.archived';
  } else if (currentRouteIs(Routes.Trash)) {
    return 'HeaderPage.titles.trashed';
  }
  return 'HeaderPage.titles.workspaces';
});

const currentWorkspace: Ref<WorkspaceInfo | undefined> = ref(undefined);

const routeTitle = computed((): Translatable => {
  switch (getCurrentRouteName()) {
    case Routes.Users:
      return 'HeaderPage.titles.users';
    case Routes.Invitations:
      return 'HeaderPage.titles.invitationsRequests';
    case Routes.Storage:
      return 'HeaderPage.titles.organization.storage';
    case Routes.Organization:
      return 'HeaderPage.titles.organization.information';
    case Routes.MyProfile:
      return 'HeaderPage.titles.myProfile';
    case Routes.History:
      return 'HeaderPage.titles.history';
    case Routes.Archived:
      return 'HeaderPage.titles.archived';
    case Routes.Trash:
      return 'HeaderPage.titles.trashed';
    case null:
      return '';
  }
  return '';
});

const topbarWidthWatchCancel = watch([windowWidth, breadcrumbNodes], () => {
  if (topbarLeftRef.value?.offsetWidth && backBlockRef.value?.offsetWidth) {
    breadcrumbsWidth.value = pxToRem(topbarLeftRef.value.offsetWidth - backBlockRef.value.offsetWidth);
  }
});

const routeWatchCancel = watchRoute(async () => {
  if (!currentRouteIsLoggedRoute()) {
    return;
  }
  const result = await getClientInfo();
  if (result.ok) {
    userInfo.value = result.value;
  } else {
    window.nativeAPI.log('error', `Failed to retrieve user info ${JSON.stringify(result.error)}`);
  }
  await updateRoute();
});

async function goToShamir(): Promise<void> {
  await navigateTo(Routes.MyProfile, { query: { profilePage: ProfilePages.Recovery } });
}

async function onNodeSelected(node: BreadcrumbNode<RouteData>): Promise<void> {
  await navigateTo(node.data.route, { params: node.data.params, query: node.data.query });
}

async function onCopyPath(node: BreadcrumbNode<RouteData>): Promise<boolean> {
  if (!currentWorkspace.value || !node.data.query) {
    return false;
  }
  const path = `${currentWorkspace.value.name}:${node.data.query.documentPath}`;
  return await Clipboard.writeText(path);
}

async function updateRoute(): Promise<void> {
  currentWorkspace.value = undefined;

  if (!currentRouteIsFileRoute()) {
    breadcrumbNodes.value = [];
    return;
  }

  if (currentRouteIs(Routes.Workspaces)) {
    breadcrumbNodes.value = [
      {
        title: 'HeaderPage.titles.workspaces',
        icon: home,
        data: {
          route: Routes.Workspaces,
          params: {},
        },
      },
    ];
  } else if (currentRouteIs(Routes.Documents)) {
    const workspaceHandle = getWorkspaceHandle();
    if (workspaceHandle) {
      const wInfo = await getWorkspaceInfo(workspaceHandle);
      if (wInfo.ok) {
        currentWorkspace.value = wInfo.value;
      }
    }

    const finalNodes: BreadcrumbNode<RouteData>[] = [];

    let firstItem: BreadcrumbNode<RouteData> = { icon: home, title: '', data: { route: Routes.Workspaces, params: {} } };
    if (currentWorkspace.value?.isArchived) {
      firstItem = { icon: archive, title: 'HeaderPage.breadcrumbs.archived', data: { route: Routes.Archived, params: {} } };
    } else if (currentWorkspace.value?.isTrashed) {
      firstItem = { icon: trash, title: 'HeaderPage.breadcrumbs.trashed', data: { route: Routes.Trash, params: {} } };
    }
    finalNodes.push(firstItem);

    const rebuildPath: string[] = [];
    const workspacePath = await Path.parse(getDocumentPath());
    finalNodes.push({
      title: I18n.valueAsTranslatable(currentWorkspace.value?.name ?? ''),
      popoverIcon: home,
      data: {
        route: Routes.Documents,
        query: { documentPath: '/', workspaceHandle: workspaceHandle },
        params: getCurrentRouteParams(),
      },
    });
    for (let i = 0; i < workspacePath.length; i++) {
      rebuildPath.push(workspacePath[i]);
      finalNodes.push({
        title: I18n.valueAsTranslatable(workspacePath[i]),
        data: {
          route: Routes.Documents,
          query: { documentPath: `/${rebuildPath.join('/')}`, workspaceHandle: workspaceHandle },
          params: getCurrentRouteParams(),
        },
      });
    }

    breadcrumbNodes.value = finalNodes;
  }
}

onMounted(async () => {
  hotkeys = hotkeyManager.newHotkeys();
  hotkeys.add({ key: ',', modifiers: Modifiers.Ctrl, platforms: Platforms.Desktop, disableIfModal: true }, openSettingsModal);
  hotkeys.add(
    { key: 'arrowup', modifiers: Modifiers.Ctrl, platforms: Platforms.Desktop, disableIfModal: true },
    async () => await routerGoBack(),
  );
  hotkeys.add(
    { key: 'arrowleft', modifiers: Modifiers.Ctrl, platforms: Platforms.Desktop, disableIfModal: true },
    async () => await routerGoBack(),
  );

  refreshShamirStatus();
  const clientInfoResult = await getClientInfo();
  if (clientInfoResult.ok) {
    userInfo.value = clientInfoResult.value;
    isOnline.value = clientInfoResult.value.isServerOnline;
  } else {
    window.nativeAPI.log('error', `Failed to retrieve user info ${JSON.stringify(clientInfoResult.error)}`);
  }

  await updateRoute();

  eventDistributorCbId = await eventDistributor.value.registerCallback(
    [
      Events.WorkspaceCreated,
      Events.MenuAction,
      Events.WorkspaceRoleUpdate,
      Events.DeviceCreated,
      Events.WorkspaceUpdated,
      Events.Online,
      Events.Offline,
      Events.UserRevoked,
    ],
    async (event: Events, data?: EventData) => {
      if (event === Events.WorkspaceCreated) {
        securityWarnings.value = await getSecurityWarnings();
      } else if (event === Events.DeviceCreated) {
        if (!securityWarnings.value || !securityWarnings.value.hasMultipleDevices || !securityWarnings.value.hasRecoveryDevice) {
          securityWarnings.value = await getSecurityWarnings();
        }
      } else if (event === Events.WorkspaceRoleUpdate) {
        const updateData = data as WorkspaceRoleUpdateData;

        if (updateData.newRole === null || updateData.newRole === WorkspaceRole.Owner) {
          securityWarnings.value = await getSecurityWarnings();
        }
      } else if (event === Events.Online) {
        securityWarnings.value = await getSecurityWarnings();
        if (!isOnline.value) {
          connectionRestored.value = true;
          setTimeout(() => (connectionRestored.value = false), 5000);
        }
        isOnline.value = true;
      } else if (event === Events.WorkspaceUpdated) {
        securityWarnings.value = await getSecurityWarnings();
        await updateRoute();
      } else if (event === Events.Offline) {
        isOnline.value = false;
      } else if (event === Events.UserRevoked) {
        refreshShamirStatus();
      }
    },
  );
  securityWarnings.value = await getSecurityWarnings();
});

onUnmounted(async () => {
  if (hotkeys) {
    hotkeyManager.unregister(hotkeys);
  }
  if (eventDistributorCbId) {
    eventDistributor.value.removeCallback(eventDistributorCbId);
  }
  routeWatchCancel();
  topbarWidthWatchCancel();
});

async function refreshShamirStatus(): Promise<void> {
  const result = await getShamirRecoveryStatus();
  shamirStatus.value = result.ok ? result.value : SelfShamirRecoveryInfoTag.NeverSetup;
}

async function openContextualMenu(event: Event): Promise<void> {
  event.stopPropagation();

  if (currentRouteIs(Routes.Documents) || currentRouteIs(Routes.Users)) {
    await eventDistributor.value.dispatchEvent(Events.OpenContextMenu, {
      event,
    } as OpenContextualMenuData);
  }
}

async function openSecurityWarningsModal(): Promise<void> {
  if (!securityWarnings.value) {
    return;
  }
  const modal = await modalController.create({
    component: RecommendationChecklistPopoverModal,
    cssClass: 'small-display-recommendation-checklist',
    showBackdrop: true,
    handle: true,
    backdropDismiss: true,
    expandToScroll: false,
    initialBreakpoint: isLargeDisplay.value ? undefined : 1,
    componentProps: {
      securityWarnings: securityWarnings.value,
      isModal: true,
    },
  });
  await modal.present();
  const { data, role } = await modal.onWillDismiss();
  await modal.dismiss();
  if (role === MsModalResult.Confirm && data.action) {
    if (data.action === RecommendationAction.AddDevice) {
      await navigateTo(Routes.MyProfile, { query: { profilePage: ProfilePages.Devices } });
    } else if (data.action === RecommendationAction.CreateRecoveryFiles) {
      await navigateTo(Routes.MyProfile, { query: { profilePage: ProfilePages.Recovery } });
    } else if (data.action === RecommendationAction.AddWorkspaceOwner) {
      await navigateTo(Routes.Workspaces);
    }
  }
}

async function openWorkspacesSwitchModal(): Promise<void> {
  const currentRoute = getCurrentRouteName();
  const modal = await modalController.create({
    component: WorkspaceSwitchModal,
    canDismiss: true,
    backdropDismiss: true,
    cssClass: 'workspace-switch-modal',
    showBackdrop: true,
    breakpoints: [1],
    expandToScroll: false,
    initialBreakpoint: isLargeDisplay.value ? undefined : 1,
    componentProps: {
      currentRoute: currentRoute && [Routes.Workspaces, Routes.Archived, Routes.Trash].includes(currentRoute) ? currentRoute : undefined,
    },
  });

  await modal.present();
  const { data, role } = await modal.onWillDismiss();
  await modal.dismiss();

  if (role !== MsModalResult.Confirm || currentRouteIs(data)) {
    return;
  }

  await navigateTo(data);
}

async function openOfflineModal(): Promise<void> {
  informationManager.value.present(
    new Information({
      title: 'HeaderPage.offline.title',
      message: 'HeaderPage.offline.message',
      level: InformationLevel.Info,
    }),
    PresentationMode.Modal,
  );
}
</script>

<style scoped lang="scss">
// remove toolbar border added by ionic on iOS
#connected-header {
  ion-toolbar:last-of-type {
    --border-width: #{ms.border('none')};
  }
}

.header-archived {
  @include ms.font('label-lg-medium');
  background: ms.color('surface-neutral-default');
  color: ms.color('text-neutral-on-color');
  display: flex;
  align-items: center;
  justify-content: center;
  gap: ms.spacing('gap-lg');
  padding: ms.spacing('padding-lg');

  &__icon {
    color: ms.color('icon-neutral-on-color');
    width: 1rem;
  }
}

.offline {
  &-icon {
    width: ms.size('sm');
    height: ms.size('sm');
  }

  &-button {
    min-height: auto !important;

    &::part(native) {
      padding: ms.spacing('padding-md') ms.spacing('padding-xl');
      color: ms.color('text-on-color-label');
    }

    &.offline-banner {
      width: 100%;
      margin: 0;

      &::part(native) {
        border-radius: 0;
      }
    }

    .offline-icon {
      --fill-color: #{ms.color('icon-on-color-label')};
    }
  }

  &-restored {
    display: flex;
    align-items: center;
    gap: ms.spacing('gap-lg');
    padding: ms.spacing('padding-md') ms.spacing('padding-2xl');
    color: ms.color('text-brand-default');
    @include ms.font('label-md-emphasis');

    &.offline-banner {
      justify-content: center;
    }

    .offline-icon {
      --fill-color: #{ms.color('text-brand-default')};
    }
  }
}

.shamir-alert {
  display: flex;
  align-items: center;
  gap: ms.spacing('gap-lg');
  flex-shrink: 0;
  padding: ms.spacing('padding-md') ms.spacing('padding-xl');
  border-radius: ms.radius('lg');
  cursor: pointer;

  @include ms.responsive-breakpoint('xl') {
    padding: ms.spacing('padding-sm');
    border-radius: ms.radius('full');

    .shamir-alert__text {
      display: none;
    }
  }

  &__icon {
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
    width: ms.size('md');
    height: ms.size('md');
    border-radius: ms.radius('full');

    ion-icon {
      color: ms.color('icon-on-color-label');
      font-size: ms.size('xs');
    }
  }

  &:hover .shamir-alert__action,
  &:focus-visible .shamir-alert__action {
    text-decoration: underline;
  }

  &--warning {
    background: ms.color('surface-warning-default-subtle');
    border: ms.border('thin') solid ms.color('border-warning-default-subtle');

    &:hover,
    &:focus-visible {
      background: ms.color('surface-warning-default-subtle-hover');
    }

    &:focus-visible {
      box-shadow: ms.shadow('focus-warning');
    }

    .shamir-alert__icon {
      background: ms.color('surface-warning-default');
    }

    .shamir-alert__action {
      color: ms.color('text-warning-default');
    }
  }

  &--danger {
    background: ms.color('surface-error-default-subtle');
    border: ms.border('thin') solid ms.color('border-error-default-subtle');

    &:hover,
    &:focus-visible {
      background: ms.color('surface-error-default-subtle-hover');
    }

    &:focus-visible {
      box-shadow: ms.shadow('focus-error');
    }

    .shamir-alert__icon {
      background: ms.color('surface-error-default');
    }

    .shamir-alert__action {
      color: ms.color('text-error-default');
    }
  }

  &__text {
    display: flex;
    flex-direction: column;
    gap: ms.spacing('gap-xs');
  }

  &__title {
    @include ms.font('label-md-emphasis');
    color: ms.color('text-neutral-default');
    white-space: nowrap;
  }

  &__action {
    @include ms.font('label-sm-medium');
    display: flex;
    align-items: center;
    gap: ms.spacing('gap-xs');
    white-space: nowrap;

    ion-icon {
      font-size: 0.75rem;
    }
  }
}

.topbar {
  --background: #{ms.color('surface-base-page')};
  display: flex;
  padding: ms.spacing('padding-4xl') ms.spacing('padding-3xl') ms.spacing('padding-3xl');

  &::part(container) {
    gap: ms.spacing('gap-3xl');

    @include ms.responsive-breakpoint('sm') {
      contain: none;
      overflow: visible;
      gap: ms.spacing('gap-lg');
    }
  }

  &::part(content) {
    overflow: hidden;
  }

  @include ms.responsive-breakpoint('sm') {
    padding: ms.spacing('padding-4xl') ms.spacing('padding-4xl') ms.spacing('padding-3xl');
  }

  #trigger-toggle-menu-button {
    --fill-color: #{ms.color('icon-neutral-default')};
    padding: ms.spacing('padding-lg');
    border-radius: ms.radius('2xl');
    cursor: pointer;

    &:hover {
      background: ms.color('surface-neutral-default-subtle-hover');
      --fill-color: #{ms.color('icon-neutral-default-hover')};
    }
  }
}

.topbar-left {
  display: flex;
  align-items: center;
  gap: ms.spacing('gap-3xl');
  margin-right: 0.5rem;
  overflow: hidden;

  @include ms.responsive-breakpoint('sm') {
    margin-right: 0 !important;
    gap: ms.spacing('gap-lg');
  }

  &-workspaces-mobile {
    display: flex;
    flex-direction: column;
    gap: ms.spacing('gap-sm');
    width: 100%;
    overflow: hidden;

    &__orga {
      @include ms.font('body-md-regular');
      color: ms.color('text-neutral-default');
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }

    &__title {
      @include ms.font('heading-h3');
      color: ms.color('text-brand-default');
    }

    &-dropdown {
      display: flex;
      align-items: center;
      gap: ms.spacing('gap-sm');
      cursor: pointer;

      .contextual-icon {
        font-size: 1.25rem;
        margin-right: 0.125rem;
      }

      &__icon {
        color: ms.color('text-neutral-default');
      }
    }
  }

  &-text {
    width: 100%;
    color: ms.color('text-brand-default');
    text-align: center;

    &__title {
      @include ms.font('heading-h3');
    }

    .align-left {
      display: flex;
      justify-content: start;
      align-items: center;
      margin-inline: 1.5rem;
    }

    .align-center {
      display: flex;
      justify-content: center;
      align-items: center;
      height: 100%;
    }
  }

  &__breadcrumb {
    display: flex;
    white-space: nowrap;
    text-overflow: ellipsis;
    overflow: hidden;
  }
}

.topbar-right {
  display: flex;
  gap: ms.spacing('gap-4xl');
  margin-inline-end: 0;

  &-buttons {
    display: flex;
    gap: ms.spacing('gap-3xl');
    align-items: center;

    &::part(native) {
      --background: transparent;
      --background-activated: transparent;
      --background-focused: transparent;
    }

    // eslint-disable-next-line vue-scoped-css/no-unused-selector
    &__item {
      ion-icon {
        font-size: 1.375rem;
      }

      &.button-clear {
        --padding-top: #{ms.spacing('padding-lg')};
        --padding-bottom: #{ms.spacing('padding-lg')};
        --padding-start: #{ms.spacing('padding-lg')};
        --padding-end: #{ms.spacing('padding-lg')};
        --border-radius: #{ms.radius('2xl')};
        height: auto;
        margin: 0;
      }
    }
  }
}

.topbar-history {
  --background: #{ms.color('surface-base-default-secondary')};

  @include ms.responsive-breakpoint('sm') {
    .topbar-left {
      justify-content: center;
      width: 100%;
      margin: 0;

      &-content {
        position: absolute;
        top: 0;
        left: 0;
      }

      &-text {
        display: flex;
        flex-direction: column;
        align-items: center;

        &__title {
          color: ms.color('text-brand-default');
        }

        &__workspace {
          color: ms.color('text-neutral-default');
        }
      }
    }
  }
}
</style>
