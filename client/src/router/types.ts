// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

import {
  ConnectionHandle,
  EntryName,
  FsPath,
  getClientInfo,
  ParsecAccount,
  ParsecWorkspacePathAddr,
  WorkspaceHandle,
  WorkspaceName,
} from '@/parsec';
import { DeviceID, OrganizationID } from '@/plugins/libparsec';
import { Env } from '@/services/environment';
import { ServerType } from '@/services/parsecServers';
import { FileHandlerMode } from '@/views/files/handler';
import { InvitationView } from '@/views/invitations/types';
import { WorkspaceMenu } from '@/views/workspaces/types';
import { createRouter, createWebHistory } from '@ionic/vue-router';
import { Ref } from 'vue';
import { RouteLocationNormalizedLoaded, Router, RouteRecordRaw, RouterHistory } from 'vue-router';

export enum Routes {
  Home = 'home',
  Account = 'account',
  CreateAccount = 'createAccount',
  Workspaces = 'workspaces',
  Archived = 'archived',
  Trash = 'trash',
  Documents = 'documents',
  Users = 'users',
  Storage = 'storage',
  Organization = 'organization',
  MyProfile = 'myProfile',
  Loading = 'loading',
  ClientArea = 'clientArea',
  History = 'history',
  RecoverAccount = 'recoverAccount',
  FileHandler = 'fileHandler',
  Invitations = 'invitations',
  WebRedirect = 'webRedirect',
  Search = 'search',
}

const routes: Array<RouteRecordRaw> = [
  {
    path: '/',
    redirect: (to): any => {
      if (ParsecAccount.isSkipped() || ParsecAccount.isLoggedIn()) {
        return { name: Routes.Home, query: to.query, params: to.params };
      }
      return { name: Routes.Account, query: to.query, params: to.params };
    },
  },
  {
    path: `/${Routes.Home}`,
    name: Routes.Home,
    component: () => import('@/views/home/HomePage.vue'),
  },
  {
    path: `/${Routes.Account}`,
    name: Routes.Account,
    component: () => import('@/views/home/AccountHomePage.vue'),
    beforeEnter: (_to, _from) => {
      if (!Env.isAccountEnabled()) {
        return { name: Routes.Home };
      }
    },
  },
  {
    path: `/${Routes.CreateAccount}`,
    name: Routes.CreateAccount,
    component: () => import('@/views/account/CreateAccountPage.vue'),
    beforeEnter: (_to, _from) => {
      if (!Env.isAccountEnabled()) {
        return { name: Routes.Home };
      }
    },
  },
  {
    path: `/${Routes.RecoverAccount}`,
    name: Routes.RecoverAccount,
    component: () => import('@/views/account/RecoverAccountPage.vue'),
    beforeEnter: (_to, _from) => {
      if (!Env.isAccountEnabled()) {
        return { name: Routes.Home };
      }
    },
  },
  {
    path: '/oidc/callback',
    component: () => import('@/views/oidc/RedirectCallback.vue'),
  },
  {
    path: '/:unknown(.*)*',
    redirect: (): any => {
      return { path: '/', query: {} };
    },
  },
  {
    path: `/${Routes.Loading}`,
    name: Routes.Loading,
    component: () => import('@/views/layouts/LoadingLayout.vue'),
  },
  {
    path: `/${Routes.ClientArea}`,
    name: Routes.ClientArea,
    component: () => import('@/views/client-area/ClientAreaLayout.vue'),
  },
  {
    path: `/${Routes.WebRedirect}`,
    name: Routes.WebRedirect,
    component: () => import('@/views/home/WebRedirectPage.vue'),
  },
  {
    // DevLayout is used to login a default device in case the page was
    // just refreshed and we're using the testbed.
    // We have to do it this way because Vue doesn't let us make async calls
    // in ConnectedLayout before calling provide().
    path: '/dev',
    component: () => import('@/views/layouts/DevLayout.vue'),
    children: [
      {
        // ConnectedLayout ensure that every children components are provided
        // with a fileOperationManager, informationManager and eventDistributor
        // that correspond with the current ConnectionHandle.
        path: '/connected',
        component: () => import('@/views/layouts/ConnectedLayout.vue'),
        children: [
          {
            path: '/sidebar',
            component: () => import('@/views/menu/MenuPage.vue'),
            children: [
              {
                path: '/header',
                component: () => import('@/views/header/HeaderPage.vue'),
                children: [
                  {
                    path: '/fileOp',
                    component: () => import('@/views/layouts/FileOperationLayout.vue'),
                    children: [
                      {
                        path: `/:handle(\\d+)/${Routes.Workspaces}`,
                        name: Routes.Workspaces,
                        component: () => import('@/views/workspaces/WorkspacesPage.vue'),
                      },
                      {
                        path: `/:handle(\\d+)/${Routes.Archived}`,
                        name: Routes.Archived,
                        component: () => import('@/views/workspaces/WorkspaceArchivePage.vue'),
                      },
                      {
                        path: `/:handle(\\d+)/${Routes.Trash}`,
                        name: Routes.Trash,
                        component: () => import('@/views/workspaces/WorkspaceTrashPage.vue'),
                      },
                      {
                        path: `/:handle(\\d+)/${Routes.Documents}`,
                        name: Routes.Documents,
                        component: () => import('@/views/files/FoldersPage.vue'),
                      },
                      {
                        path: `/:handle(\\d+)/${Routes.History}`,
                        name: Routes.History,
                        component: () => import('@/views/workspaces/WorkspaceHistoryPage.vue'),
                      },
                    ],
                  },
                  {
                    path: `/:handle(\\d+)/${Routes.Search}`,
                    name: Routes.Search,
                    component: () => import('@/views/search/SearchPage.vue'),
                  },
                  {
                    path: `/:handle(\\d+)/${Routes.FileHandler}/:mode(${FileHandlerMode.View}|${FileHandlerMode.Edit})?`,
                    name: Routes.FileHandler,
                    component: () => import('@/views/files/handler/FileHandler.vue'),
                    beforeEnter: (_to, from) => {
                      if (!_to.params.mode || (_to.params.mode === FileHandlerMode.Edit && !Env.isEditicsEnabled())) {
                        return from;
                      }
                    },
                  },
                  {
                    path: '/:handle(\\d+)',
                    redirect: { name: Routes.Workspaces },
                  },
                  {
                    path: '/:handle(\\d+)/:unknown(.*)*',
                    redirect: (to): any => {
                      return { path: `/${to.params.handle}/${Routes.Workspaces}`, query: {} };
                    },
                  },
                  {
                    path: `/:handle(\\d+)/${Routes.Users}`,
                    name: Routes.Users,
                    component: () => import('@/views/users/UsersPage.vue'),
                  },
                  {
                    path: `/:handle(\\d+)/${Routes.Invitations}`,
                    name: Routes.Invitations,
                    component: () => import('@/views/invitations/InvitationsPage.vue'),
                  },
                  {
                    path: `/:handle(\\d+)/${Routes.Storage}`,
                    name: Routes.Storage,
                    component: () => import('@/views/organizations/StoragePage.vue'),
                  },
                  {
                    path: `/:handle(\\d+)/${Routes.Organization}`,
                    name: Routes.Organization,
                    component: () => import('@/views/organizations/OrganizationInformationPage.vue'),
                  },
                  {
                    path: `/:handle(\\d+)/${Routes.MyProfile}`,
                    name: Routes.MyProfile,
                    component: () => import('@/views/users/MyProfilePage.vue'),
                  },
                ],
              },
            ],
          },
        ],
      },
    ],
  },
];

if (import.meta.env.PARSEC_APP_TEST_MODE?.toLowerCase() === 'true') {
  routes.push({
    path: '/test',
    name: 'Test',
    component: () => import('@/views/testing/TestPage.vue'),
  });
}

if (!import.meta.env.BASE_URL.startsWith('/')) {
  console.warn(`BASE_URL is not an absolute path, this will cause issue with vue-router (BASE_URL=${import.meta.env.BASE_URL})`);
}

const routerHistory: RouterHistory = createWebHistory(import.meta.env.BASE_URL);

const router: Router = createRouter({
  history: routerHistory,
  routes,
});

const visitedLastHistory = new Map<Routes, RouteBackup>();
let routeBeforeFileHandler: RouteBackup | undefined = undefined;

export function getRouteBeforeFileHandler(): RouteBackup | undefined {
  return routeBeforeFileHandler;
}

router.beforeEach(async (to, from) => {
  // Clearing history if we come from a page that has no handle.
  // Not taking any risk.
  if (!to.params.handle || !from.params.handle) {
    visitedLastHistory.clear();
  }
  if (!to.name || !to.params.handle) {
    routeBeforeFileHandler = undefined;
    return;
  }
  // Switching handles, either after logout/login or multi-org shenanigans
  if (from.params.handle && from.params.handle !== to.params.handle) {
    // `return false` brings a few errors and navigation glitches, returning
    // the `from` route seems much more stable
    return from;
  } else if (!from.params.handle && !import.meta.env.PARSEC_APP_TESTBED_SERVER) {
    // From non-logged page
    // Check if the handle matches a logged org
    const result = await getClientInfo(Number(to.params.handle));
    if (!result.ok) {
      // `return false` brings a few errors and navigation glitches, returning
      // the `from` route seems much more stable
      return from;
    }
  }
  const routeName = to.name as Routes;
  if (visitedLastHistory.has(to.name as Routes)) {
    visitedLastHistory.delete(routeName);
  }
  visitedLastHistory.set(routeName, {
    handle: Number(to.params.handle),
    data: {
      route: routeName,
      params: to.params,
      query: to.query,
    },
  });
  if (routeName === Routes.FileHandler) {
    if ((from.name as Routes) !== Routes.FileHandler) {
      routeBeforeFileHandler = {
        handle: Number(from.params.handle),
        data: {
          route: from.name as Routes,
          params: from.params,
          query: from.query,
        },
      };
    }
  } else {
    routeBeforeFileHandler = undefined;
  }
});

export function getRouter(): Router {
  return router;
}

export function getRouterHistory(): RouterHistory {
  return routerHistory;
}

export function getVisitedLastHistory(): Map<Routes, RouteBackup> {
  return visitedLastHistory;
}

export function getCurrentRoute(): Ref<RouteLocationNormalizedLoaded> {
  return (router as Router).currentRoute;
}

export const InvalidConnectionHandle: ConnectionHandle = 0;

export interface RouteBackup {
  handle: ConnectionHandle;
  data: {
    route: Routes;
    params: object;
    query: Query;
  };
}

export enum ProfilePages {
  Devices = 'devices',
  Recovery = 'recovery',
  Authentication = 'authentication',
  Settings = 'settings',
  About = 'about',
}

export enum SearchResourceType {
  All = 'all',
  Files = 'files',
  Users = 'users',
}

export interface QuerySearchParams {
  pattern: string;
  resource: { type: SearchResourceType.Files, workspace?: WorkspaceHandle } | { type: SearchResourceType.All } | { type: SearchResourceType.Users };
}

export function toQuerySearchParams(search: string): QuerySearchParams | undefined {
  try {
    return JSON.parse(search) as QuerySearchParams;
  } catch {
    return undefined;
  }
}

export function fromQuerySearchParams(params: QuerySearchParams): string | undefined {
  try {
    return JSON.stringify(params);
  } catch {
    return undefined;
  }
}

export interface Query {
  documentPath?: FsPath;
  deviceId?: DeviceID;
  claimLink?: string;
  asyncEnrollmentLink?: string;
  bootstrapLink?: string;
  totpResetLink?: string;
  shamirRecoveryLink?: string;
  fileLink?: ParsecWorkspacePathAddr;
  openInvite?: true;
  workspaceName?: WorkspaceName;
  selectFile?: EntryName;
  loginInfo?: string;
  workspaceHandle?: WorkspaceHandle;
  invitationView?: InvitationView;
  bmsOrganizationId?: OrganizationID;
  createOrg?: ServerType;
  fileTypeInfo?: string;
  timestamp?: string;
  profilePage?: ProfilePages;
  bmsLogin?: true;
  readOnly?: boolean;
  webRedirectUrl?: string;
  workspaceMenu?: WorkspaceMenu;
  search?: string;
}

export interface ClientAreaQuery {
  page?: string;
  organization?: string;
}
