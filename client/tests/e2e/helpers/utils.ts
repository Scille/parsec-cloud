// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import { BrowserContext, Download, Locator, Page, request, TestInfo } from '@playwright/test';
import { expect } from '@tests/e2e/helpers/assertions';
import { DisplaySize, ImportAllDocuments, ImportDocuments, MsPage } from '@tests/e2e/helpers/types';
import { readFileSync } from 'fs';
import { generate as otplibGenerate } from 'otplib';
import path from 'path';

interface QuestionOptions {
  expectedTitleText?: string | RegExp;
  expectedQuestionText?: string | RegExp;
  expectedPositiveText?: string | RegExp;
  expectedNegativeText?: string | RegExp;
}

export async function answerQuestion(page: MsPage, positiveAnswer: boolean, options?: QuestionOptions): Promise<void> {
  const smallDisplay = (await page.getDisplaySize()) === DisplaySize.Small;
  const modal = page.locator('.question-modal');
  const positiveButton = modal.locator(smallDisplay ? '#confirm-button' : '#next-button');
  const negativeButton = modal.locator('#cancel-button');

  await expect(modal).toBeVisible();

  if (options) {
    if (options.expectedTitleText) {
      if (smallDisplay) {
        await expect(modal.locator('.ms-small-display-modal-header__title')).toHaveText(options.expectedTitleText);
      } else {
        await expect(modal.locator('.ms-modal-header__title')).toHaveText(options.expectedTitleText);
      }
    }
    if (options.expectedQuestionText) {
      if (smallDisplay) {
        await expect(modal.locator('.ms-small-display-modal-header__text')).toHaveText(options.expectedQuestionText);
      } else {
        await expect(modal.locator('.ms-modal-header__subtitle')).toHaveText(options.expectedQuestionText);
      }
    }
    if (options.expectedPositiveText) {
      await expect(positiveButton).toHaveText(options.expectedPositiveText);
    }
    if (options.expectedNegativeText) {
      await expect(negativeButton).toHaveText(options.expectedNegativeText);
    }
  }
  if (positiveAnswer) {
    await positiveButton.click();
  } else {
    await negativeButton.click();
  }
  await expect(modal).toBeHidden();
}

export async function fillIonInput(ionInput: Locator, text: string): Promise<void> {
  const input = ionInput.locator('input');
  await input.fill(text);
  await input.blur();
  await expect(ionInput).not.toBeFocused();
}

export async function fillIonTextArea(ionTextArea: Locator, text: string): Promise<void> {
  const textArea = ionTextArea.locator('textarea');
  await textArea.fill(text);
  await textArea.blur();
  await expect(textArea).toHaveValue(text);
  await expect(ionTextArea).not.toBeFocused();
}

export async function openCreateOrganization(homePage: Page): Promise<void> {
  await homePage.locator('#other-actions-create-button, #create-organization-button').click();
}

export async function joinWithLink(homePage: Page, link: string): Promise<void> {
  await fillIonInput(homePage.locator('.other-actions-link-form__input, .invitation-link__input').locator('ion-input'), link);
  const joinButton = homePage.locator('#other-actions-join-button, #join-organization-button');
  await expect(joinButton).toBeTrulyEnabled();
  await joinButton.click();
}

export async function fillInputModal(root: Locator | Page, text: string, clear?: boolean): Promise<void> {
  const modal = root.locator('.text-input-modal');
  await expect(modal).toBeVisible();
  if (clear) {
    await fillIonInput(modal.locator('ion-input'), '');
  }
  const okButton = modal.locator('.ms-modal-footer-buttons').locator('#next-button');
  await fillIonInput(modal.locator('ion-input'), text);
  await okButton.click();
  await expect(modal).toBeHidden();
}

export async function inviteUsers(page: MsPage, emails: Array<string> | string): Promise<void> {
  const modal = page.locator('.invite-modal');
  await expect(modal).toBeVisible();
  const okButton = modal.locator('#next-button');
  await expect(okButton).toBeTrulyDisabled();
  await fillIonInput(modal.locator('ion-input'), Array.isArray(emails) ? emails.join(';') : emails);
  await expect(okButton).toBeTrulyEnabled();
  await okButton.click();
  await expect(modal).toBeHidden();
}

export async function getClipboardText(page: Page): Promise<string> {
  return await page.evaluate(() => navigator.clipboard.readText());
}

export async function setWriteClipboardPermission(context: BrowserContext, allow: boolean): Promise<void> {
  if (allow) {
    await context.grantPermissions(['clipboard-write']);
  } else {
    // There doesn't seem to be a function to remove specific permissions, so we clear
    // them all and re-add clipboard-read.
    await context.clearPermissions();
    await context.grantPermissions(['clipboard-read']);
  }
}

export async function selectDropdown(button: Locator, select: string, currentlySelected?: string): Promise<void> {
  const page = button.page();
  await expect(page.locator('.dropdown-popover')).toBeHidden();
  await button.click();
  const dropdown = page.locator('.dropdown-popover');
  await expect(dropdown).toBeVisible();

  const options = dropdown.getByRole('listitem');
  if (currentlySelected) {
    await expect(options.filter({ hasText: currentlySelected })).toHaveTheClass('selected');
  }
  await options.filter({ hasText: select }).click();
  await expect(page.locator('.dropdown-popover')).toBeHidden();
}

export async function sortBy(sortButton: Locator, clickOnLabel: string): Promise<void> {
  await sortButton.click();
  const popover = sortButton.page().locator('.sorter-popover');
  await popover.locator('ion-item').filter({ hasText: clickOnLabel }).click();
  await expect(popover).toBeHidden();
}

export async function dragAndDropFile(
  page: Page,
  element: Locator,
  filePaths: Array<string>,
  fileContents?: Array<{ content: string; name: string }>,
): Promise<void> {
  const files: Array<{ content: string; name: string }> = fileContents ?? [];

  for (const filePath of filePaths) {
    files.push({ content: readFileSync(filePath).toString('base64'), name: path.basename(filePath) });
  }
  const dataTransfer = await page.evaluateHandle(async (filesInfo: Array<{ content: string; name: string }>) => {
    const dt = new DataTransfer();

    for (const fileInfo of filesInfo) {
      const blobData = await fetch(`data:application/octet-stream;base64,${fileInfo.content}`).then((res) => res.blob());
      const upload = new File([blobData], fileInfo.name, { type: 'application/octet-stream' });
      dt.items.add(upload);
    }
    return dt;
  }, files);

  await element.dispatchEvent('dragenter');
  await element.dispatchEvent('drop', { dataTransfer });
}

export const Media = {
  async getDuration(media: Locator): Promise<number> {
    return await media.evaluate((el) => {
      return (el as HTMLVideoElement).duration;
    });
  },
  async getCurrentTime(media: Locator): Promise<number> {
    return await media.evaluate((el) => {
      return (el as HTMLVideoElement).currentTime;
    });
  },
  async getPausedState(media: Locator): Promise<boolean> {
    return await media.evaluate((el) => {
      return (el as HTMLVideoElement).paused;
    });
  },
  async getVolume(media: Locator): Promise<number> {
    return await media.evaluate((el) => {
      return (el as HTMLVideoElement).volume;
    });
  },
};

export async function openFileType(
  documentsPage: MsPage,
  type: 'xlsx' | 'docx' | 'png' | 'pdf' | 'mp3' | 'mp4' | 'txt' | 'py',
): Promise<void> {
  const entries = documentsPage.locator('.folder-container').locator('.file-list-item');

  for (const entry of await entries.all()) {
    const entryName = (await entry.locator('.file-name').locator('.label-name').textContent()) ?? '';
    if (entryName.endsWith(`.${type}`)) {
      await entry.locator('.label-name').click();
      await expect(documentsPage).toBeFileHandlerPage();
      return;
    }
  }
}

export async function testFileViewerZoomLevel(fileWrapper: Locator, zoom: string): Promise<void> {
  const value = await fileWrapper.evaluate((el) => {
    return (el.attributes.getNamedItem('style') as Attr).value;
  });
  expect(value).toMatch(new RegExp(`^--[a-f0-9]+-zoomLevel: ${zoom};$`));
}

// Runs `trigger`, which must make the browser start a download, and returns that download.
export async function waitForDownload(page: Page, trigger: () => Promise<void>): Promise<Download> {
  const [download] = await Promise.all([page.waitForEvent('download'), trigger()]);
  return download;
}

// Content of a download, once the browser is done with it. Fails if the download failed.
export async function readDownload(download: Download): Promise<Buffer> {
  expect(await download.failure()).toBeNull();
  return readFileSync(await download.path());
}

// Content of one of the files that the tests import (`tests/e2e/data/imports`)
export function readImportedFile(testInfo: TestInfo, name: string): Buffer {
  return readFileSync(path.join(testInfo.config.rootDir, 'data', 'imports', name));
}

// Same content, without printing everything if it differs
export function expectSameContent(actual: Uint8Array, expected: Uint8Array): void {
  expect(actual.length).toEqual(expected.length);
  expect(Buffer.compare(Buffer.from(actual), Buffer.from(expected))).toEqual(0);
}

export async function sliderClick(_page: Page, slider: Locator, progressPercent: number): Promise<void> {
  await expect(slider).toBeVisible();
  const box = await slider.boundingBox();
  if (!box) {
    throw new Error('sliderClick: slider has no bounding box');
  }
  const x = Math.min(Math.max((box.width * progressPercent) / 100, 1), box.width - 1);
  await slider.click({ position: { x, y: box.height / 2 } });
}

export async function expandSheetModal(page: Page, modal: Locator): Promise<void> {
  await page.waitForTimeout(500);
  const box = await modal.boundingBox();
  if (box) {
    await page.mouse.move(box.x + box.width / 2, box.y + box.height * 0.95);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width / 2, box.y);
    await page.mouse.up();
    await page.waitForTimeout(500);
  }
}

export async function clientAreaSwitchOrganization(page: Page, organization: string | 'all'): Promise<void> {
  const selector = page.locator('.sidebar-header').locator('.organization-card-header');
  await selector.click();
  const popover = page.locator('#organization-switch-popover');
  await expect(popover).toBeVisible();
  const items = popover.locator('.organization-list__item').locator('.organization-name');
  for (const item of await items.all()) {
    const text = await item.textContent();
    if (text === organization || (text === 'All organizations' && organization === 'all')) {
      await item.click();
      break;
    }
  }
  await expect(popover).toBeHidden();
}

export async function clientAreaNavigateTo(page: Page, label: string): Promise<void> {
  const button = page.locator('.menu-client').locator('.menu-client-list').getByRole('listitem').filter({ hasText: label });
  await expect(button).toBeVisible();
  await expect(button).toBeTrulyEnabled();

  await button.click();
  await expect(page.locator('.topbar').locator('.topbar-left-text__title')).toHaveText(label);
}

export async function workspacesInGridMode(workspacesPage: Page): Promise<boolean> {
  return (await workspacesPage.locator('#workspaces-ms-action-bar').locator('#grid-view').getAttribute('disabled')) !== null;
}

export async function documentsInGridMode(documentsPage: MsPage): Promise<boolean> {
  const smallDisplay = (await documentsPage.getDisplaySize()) === DisplaySize.Small;
  return (
    (await documentsPage
      .locator(smallDisplay ? '.mobile-filters' : '#folders-ms-action-bar')
      .locator('#grid-view')
      .getAttribute('disabled')) !== null
  );
}

export async function documentsToggleViewMode(documentsPage: MsPage): Promise<void> {
  const smallDisplay = (await documentsPage.getDisplaySize()) === DisplaySize.Small;
  const locator = smallDisplay ? '.mobile-filters' : '#folders-ms-action-bar';
  if (await documentsInGridMode(documentsPage)) {
    await documentsPage.locator(locator).locator('#list-view').click();
  } else {
    await documentsPage.locator(locator).locator('#grid-view').click();
  }
}

export async function createWorkspace(workspacesPage: MsPage, name: string): Promise<void> {
  const displaySize = await workspacesPage.getDisplaySize();
  let workspacesCount = 0;
  await expect(workspacesPage.locator('.no-workspaces-loading')).toBeHidden();

  if (displaySize === DisplaySize.Small) {
    const addButton = workspacesPage.locator('#add-menu-fab-button');
    await expect(addButton).toBeVisible();
    await addButton.click();
    const modal = workspacesPage.locator('.tab-menu-modal');
    await expect(modal).toBeVisible();
    await modal.locator('.list-group-item').filter({ hasText: 'New workspace' }).click();
    await fillInputModal(workspacesPage, name);
  } else {
    if (await workspacesInGridMode(workspacesPage)) {
      workspacesCount = await workspacesPage.locator('.workspaces-container').locator('.workspace-card-item').count();
    } else {
      workspacesCount = await workspacesPage.locator('.workspaces-container').locator('.workspace-list-item').count();
    }
    const actionBar = workspacesPage.locator('#workspaces-ms-action-bar');
    await actionBar.getByText('New workspace').click();
    await fillInputModal(workspacesPage, name);

    if (await workspacesInGridMode(workspacesPage)) {
      await expect(workspacesPage.locator('.workspaces-container').locator('.workspace-card-item')).toHaveCount(workspacesCount + 1);
    } else {
      await expect(workspacesPage.locator('.workspaces-container').locator('.workspace-list-item')).toHaveCount(workspacesCount + 1);
    }

    await expect(workspacesPage.locator('#sidebar-all-workspaces')).toContainClass('active');
  }
  await dismissToast(workspacesPage);
}

export async function shareWorkspace(
  workspacesPage: MsPage,
  workspaceName: string,
  withUser: string,
  role: 'Reader' | 'Contributor' | 'Manager' | 'Owner' | 'Not shared',
): Promise<void> {
  const modal = workspacesPage.locator('.workspace-sharing-modal');
  await expect(modal).toBeHidden();
  await workspacesPage.locator('.workspace-card-item', { hasText: workspaceName }).locator('.icon-share-container').click();
  await expect(modal).toBeVisible();
  const user = modal.locator('.workspace-user-role', { hasText: withUser });
  await user.locator('.dropdown-button').click();
  const roleDropdown = workspacesPage.locator('.dropdown-popover');
  const roles = roleDropdown.getByRole('listitem');
  await roles.locator('.option-text__label', { hasText: role }).click();
  await expect(workspacesPage).toShowToast(`${withUser}'s role has been updated to ${role}.`, 'Success');
  await modal.locator('.closeBtn').click();
  await expect(modal).toBeHidden();
}

export async function revokeUser(usersPage: MsPage, user: string, email: string): Promise<void> {
  const item = usersPage.locator('#users-page-user-list').locator('.user-list-item', { hasText: user });
  await item.hover();
  const menu = usersPage.locator('#user-context-menu');
  await expect(menu).toBeHidden();
  await item.locator('.options-button').click();
  await expect(menu).toBeVisible();
  await menu.locator('.list-group-item', { hasText: 'Revoke this user' }).click();
  await fillInputModal(usersPage, email);
  await expect(usersPage).toShowToast(`${user} has been revoked. They can no longer access this organization.`, 'Success');
}

export async function createFolder(documentsPage: MsPage, name: string): Promise<void> {
  const displaySize = await documentsPage.getDisplaySize();
  if (displaySize === DisplaySize.Small) {
    await documentsPage.locator('#add-menu-fab-button').click();
    await documentsPage.locator('.tab-menu-modal').locator('.list-group-item').nth(0).click();
  } else {
    const actionBar = documentsPage.locator('#folders-ms-action-bar');
    const createFolderButton = actionBar.locator('.ms-action-bar-button:visible').nth(0);
    await expect(createFolderButton).toHaveText('New folder');
    await createFolderButton.click();
  }
  await fillInputModal(documentsPage, name);
}

export async function dismissToast(page: Page): Promise<void> {
  await page.locator('.notification-toast').locator('.toast-button-confirm').click();
  await expect(page.locator('.notification-toast')).toHaveCount(0);
}

export function getTestbedBootstrapAddr(orgName: string): string {
  const url = new URL(process.env.TESTBED_SERVER ?? '');
  let search = '?a=bootstrap_organization&p=wA';

  for (const [key, val] of url.searchParams.entries()) {
    search = `${search}&${key}=${val}`;
  }
  return `${url.protocol}//${url.host}/${orgName}${search}`;
}

export function generateOrganizationLink(
  orgName: string,
  linkType: 'async_enrollment' | 'claim_user' | 'claim_device' | 'path' | 'bootstrap_organization',
): string {
  const url = new URL(process.env.TESTBED_SERVER ?? '');

  let search = '';
  switch (linkType) {
    case 'async_enrollment':
      search = '?a=async_enrollment';
      break;
    case 'claim_device':
      // cspell:disable-next-line
      search = '?a=claim_device&p=xBDgAAAAAAAAAAAAAAAAAAAC';
      break;
    case 'claim_user':
      // cspell:disable-next-line
      search = '?a=claim_user&p=xBDgAAAAAAAAAAAAAAAAAAAB';
      break;
    case 'path':
      search =
        // cspell:disable-next-line
        '?a=path&p=k9gC8AAAAAAAAAAAAAAAAAAABAHcADlNK2rMiczKZcz6QCdzTip7YmH' +
        // cspell:disable-next-line
        'M4XrMrszBBBnM-SfMm3QJzO0NzMkDIXDMzGvMg0jM2szwW8z1zLPM81R4zITMiGnMgTnMiBd2BsyDzPR0Ew';
      break;
    case 'bootstrap_organization':
      search = '?a=bootstrap_organization&p=wA';
      break;
    default:
      break;
  }
  for (const [key, val] of url.searchParams.entries()) {
    search = `${search}&${key}=${val}`;
  }
  return `${url.protocol}//${url.host}/${orgName}${search}`;
}

export function getOrganizationAddr(orgName: string): string {
  const url = new URL(process.env.TESTBED_SERVER ?? '');

  return `${url.protocol}//${url.host}/${orgName}${url.search}`;
}

export function getServerAddr(): string {
  return process.env.TESTBED_SERVER ?? '';
}

export function getServerHttpAddr(): string {
  const server = getServerAddr();
  if (!server) {
    return server;
  }
  const url = new URL(server);
  if (server.includes('no_ssl')) {
    return `http://${url.host}`;
  } else {
    return `https://${url.host}`;
  }
}

export async function login(homePage: Page, name: string, email: string): Promise<void> {
  await homePage.locator('.organization-item', { hasText: email }).click();
  await expect(homePage.locator('#password-input')).toBeVisible();

  await expect(homePage.locator('.login-button')).toHaveDisabledAttribute();

  await homePage.locator('#password-input').locator('input').fill('P@ssw0rd.');
  await expect(homePage.locator('.login-button')).toBeEnabled();
  await homePage.locator('.login-button').click();
  await expect(homePage.locator('#connected-header')).toContainText('My workspaces');
  await expect(homePage).toBeWorkspacePage();
  await expect(homePage.locator('.topbar-right').locator('.text-content-name')).toHaveText(name);
}

export async function logout(page: MsPage): Promise<void> {
  await page.locator('#connected-header').locator('#profile-button').click();
  const buttons = page.locator('.profile-header-organization-popover').locator('.main-list').getByRole('listitem');
  await buttons.nth(4).click();
  await answerQuestion(page, true);
  await expect(page).toBeHomePage();
}

export class FileOperationMenu {
  menu: Locator;

  constructor(page: Page) {
    this.menu = page.locator('.upload-menu');
  }

  async close(): Promise<void> {
    await this.menu.locator('.menu-header-icons').click();
  }

  async expectVisible(): Promise<void> {
    await expect(this.menu).toBeVisible();
  }

  async expectHidden(): Promise<void> {
    await expect(this.menu).toBeHidden();
  }

  async expectOperationsCount(count: number): Promise<void> {
    await expect(this.menu.locator('.upload-menu-list').locator('.file-operation-item')).toHaveCount(count);
  }

  async expectOperationsDone(): Promise<void> {
    const items = this.menu.locator('.upload-menu-list').locator('.file-operation-item');
    await expect(items.first()).toBeVisible();
    await expect(this.menu.locator('.file-operation-item:not(.done):not(.cancelled):not(.failed)')).toHaveCount(0);
  }

  getLocator(): Locator {
    return this.menu;
  }
}

export async function importDefaultFiles(
  documentsPage: MsPage,
  testInfo: TestInfo,
  imports: number = ImportAllDocuments,
  mkdir: boolean = true,
): Promise<void> {
  await expect(documentsPage).toBeDocumentPage();
  if (mkdir) {
    await createFolder(documentsPage, 'Dir_Folder');
  }
  const dropZone = documentsPage.locator('.folder-container').locator('.drop-zone').nth(0);
  let imported = 0;
  if (imports === ImportAllDocuments) {
    // Speed up a bit by importing everything
    await dragAndDropFile(documentsPage, dropZone, [
      path.join(testInfo.config.rootDir, 'data', 'imports', 'image.png'),
      path.join(testInfo.config.rootDir, 'data', 'imports', 'document.docx'),
      path.join(testInfo.config.rootDir, 'data', 'imports', 'pdfDocument.pdf'),
      path.join(testInfo.config.rootDir, 'data', 'imports', 'video.mp4'),
      path.join(testInfo.config.rootDir, 'data', 'imports', 'audio.mp3'),
      path.join(testInfo.config.rootDir, 'data', 'imports', 'spreadsheet.xlsx'),
      path.join(testInfo.config.rootDir, 'data', 'imports', 'text.txt'),
      path.join(testInfo.config.rootDir, 'data', 'imports', 'code.py'),
    ]);
    imported = 8;
  } else {
    const FILES = new Map([
      [ImportDocuments.Png, 'image.png'],
      [ImportDocuments.Docx, 'document.docx'],
      [ImportDocuments.Pdf, 'pdfDocument.pdf'],
      [ImportDocuments.Mp4, 'video.mp4'],
      [ImportDocuments.Mp3, 'audio.mp3'],
      [ImportDocuments.Xlsx, 'spreadsheet.xlsx'],
      [ImportDocuments.Txt, 'text.txt'],
      [ImportDocuments.Py, 'code.py'],
    ]);

    const paths: Array<string> = [];
    for (const [flag, document] of FILES.entries()) {
      if (imports & flag) {
        paths.push(path.join(testInfo.config.rootDir, 'data', 'imports', document));
      }
    }
    if (paths.length === 0) {
      return;
    }

    await dragAndDropFile(documentsPage, dropZone, paths);
    imported = paths.length;
  }
  // Minimize the import menu
  if (imported > 0) {
    const uploadMenu = new FileOperationMenu(documentsPage);
    await uploadMenu.expectVisible();
    await uploadMenu.expectOperationsDone();
    await uploadMenu.close();
  }
  await expect(documentsPage.locator('.folder-container').locator('.no-files-content')).toBeHidden();
}

export async function renameDocument(documentsPage: MsPage, entry: Locator, newName: string, gridMode = false): Promise<void> {
  if (gridMode) {
    await entry.locator('.card-option').click();
  } else {
    await entry.hover();
    await entry.locator('.options-button').click();
  }

  const smallDisplay = (await documentsPage.getDisplaySize()) === DisplaySize.Small;
  let popover!: Locator;
  if (smallDisplay) {
    await expandSheetModal(documentsPage, documentsPage.locator('.file-context-sheet-modal'));
    popover = documentsPage.locator('.file-context-sheet-modal');
  } else {
    popover = documentsPage.locator('.file-context-menu');
  }

  await popover.getByRole('listitem').filter({ hasText: 'Rename' }).click();
  await fillInputModal(documentsPage, newName, true);
  // Can't check if the entry's been renamed, since the renaming may change the sort order and therefore,
  // what element the entry points to.
}

export async function resizePage(page: Page, width: number, height?: number): Promise<void> {
  await page.setViewportSize({ width, height: height ?? 900 });
  await page.waitForTimeout(100);
}

export async function sendUpdateEvent(page: MsPage): Promise<void> {
  await page.evaluate(() => {
    window.nativeAPI.getUpdateAvailability(true);
  });
}

type Events =
  | 'ClientEventMustAcceptTos'
  | 'ClientEventIncompatibleServer'
  | 'ClientEventRevokedSelfUser'
  | 'ClientEventExpiredOrganization'
  | 'ClientEventWebClientNotAllowedByOrganization'
  | 'ClientEventTooMuchDriftWithServerClock'
  | 'ClientEventOffline'
  | 'ClientEventOnline';

export async function sendEvent(page: MsPage, event: Events): Promise<void> {
  const url = new URL(page.url());
  const segments = url.pathname.split('/').filter((s) => s !== '');
  const handle = Number(segments[0]);
  expect(Number.isNaN(handle)).toBe(false);
  await page.evaluate(
    ([handle, event]) => {
      (window as any).testingEventCallback(handle, { tag: event });
    },
    [handle, event],
  );
}

export async function generateTotpCode(secret: string): Promise<string> {
  return await otplibGenerate({ secret });
}

export async function resetTotp(server: string, orgName: string, email: string): Promise<string> {
  const apiContext = await request.newContext();
  const response = await apiContext.post(`${server}/administration/organizations/${orgName}/users/reset_totp`, {
    headers: {
      Authorization: 'Bearer s3cr3t',
    },
    data: {
      // eslint-disable-next-line camelcase
      user_email: email,
    },
  });
  const body = await response.json();
  await apiContext.dispose();
  return body.totp_reset_url;
}

export async function selectFile(entry: Locator): Promise<void> {
  await entry.hover();
  await entry.locator('.ms-checkbox').check();
  await entry.page().waitForTimeout(200);
  await expect(entry.locator('.ms-checkbox')).toBeChecked();
}

export async function unselectFile(entry: Locator): Promise<void> {
  await entry.locator('.ms-checkbox').uncheck();
  await entry.page().waitForTimeout(200);
  await expect(entry.locator('.ms-checkbox')).not.toBeChecked();
}

type EntryContextMenuMode =
  'folder-full' | 'folder-readonly' | 'file-full' | 'file-readonly' | 'multiple-entries-full' | 'multiple-entries-readonly';

interface EntryContextMenuOptions {
  canEdit?: boolean;
  fromSearch?: boolean;
  onDesktop?: true;
}

export async function checkEntryContextMenu(
  page: MsPage,
  mode: EntryContextMenuMode,
  action?: string | 'dismiss',
  options?: EntryContextMenuOptions,
): Promise<void> {
  const menu = page.locator(page.displaySize === DisplaySize.Large ? '.file-context-menu' : '.file-context-sheet-modal');
  await expect(menu).toBeVisible();
  const labels = menu
    .locator('.menu-list')
    .locator(page.displaySize === DisplaySize.Large ? '.list-group-item__label' : '.list-group-item__label-small');
  const titles = menu.locator('.menu-list').locator('.list-group-title');

  if (mode === 'file-full') {
    if (page.displaySize === DisplaySize.Large) {
      await expect(titles).toHaveText(['File management', 'Collaboration']);
    }
    await expect(labels).toHaveText([
      'Preview',
      ...(options?.canEdit ? ['Edit'] : []),
      'Rename',
      'Move to',
      'Make a copy',
      ...(options?.fromSearch ? ['Show enclosing folder'] : []),
      ...(options?.onDesktop ? ['Open with default app'] : []),
      ...(options?.onDesktop ? ['Show in explorer'] : []),
      'History',
      ...(options?.onDesktop ? [] : ['Download']),
      'Details',
      'Activity',
      'Delete',
      'Copy link',
    ]);
  } else if (mode === 'folder-full') {
    if (page.displaySize === DisplaySize.Large) {
      await expect(titles).toHaveText(['Folder management', 'Collaboration']);
    }
    await expect(labels).toHaveText([
      'Rename',
      'Move to',
      'Make a copy',
      ...(options?.fromSearch ? ['Show enclosing folder'] : []),
      ...(options?.onDesktop ? ['Show in explorer'] : []),
      'History',
      ...(options?.onDesktop ? [] : ['Download']),
      'Details',
      'Delete',
      'Copy link',
    ]);
  } else if (mode === 'file-readonly') {
    if (page.displaySize === DisplaySize.Large) {
      await expect(titles).toHaveText(['File management', 'Collaboration']);
    }
    await expect(labels).toHaveText([
      'Preview',
      ...(options?.fromSearch ? ['Show enclosing folder'] : []),
      ...(options?.onDesktop ? [] : ['Download']),
      ...(options?.onDesktop ? ['Open with default app'] : []),
      ...(options?.onDesktop ? ['Show in explorer'] : []),
      'Details',
      'Activity',
      'Copy link',
    ]);
  } else if (mode === 'folder-readonly') {
    if (page.displaySize === DisplaySize.Large) {
      await expect(titles).toHaveText(['Folder management', 'Collaboration']);
    }
    await expect(labels).toHaveText([
      ...(options?.fromSearch ? ['Show enclosing folder'] : []),
      ...(options?.onDesktop ? [] : ['Download']),
      ...(options?.onDesktop ? ['Show in explorer'] : []),
      'Details',
      'Copy link',
    ]);
  } else if (mode === 'multiple-entries-full') {
    if (page.displaySize === DisplaySize.Large) {
      await expect(titles).toHaveText(['Folder management']);
    }
    await expect(labels).toHaveText(['Move to', 'Make a copy', 'Download', 'Delete']);
  } else if (mode === 'multiple-entries-readonly') {
    if (page.displaySize === DisplaySize.Large) {
      await expect(titles).toHaveText(['Folder management']);
    }
    await expect(labels).toHaveText(['Download']);
  }
  if (action === 'dismiss') {
    await menu.locator('ion-backdrop').click();
    await expect(menu).toBeHidden();
  } else if (action) {
    await labels.filter({ hasText: new RegExp(`^${action}$`) }).click();
    await expect(menu).toBeHidden();
  }
}

export async function checkFolderGlobalContextMenu(page: MsPage, mode: 'full' | 'readonly', action?: string | 'dismiss'): Promise<void> {
  const menu = page.locator('.folder-global-context-menu');

  if (mode === 'full') {
    await expect(menu).toBeVisible();
    const actions = menu.locator('.menu-list').locator('.list-group-item');
    await expect(actions.locator('.list-group-item__label')).toHaveText([
      'New folder',
      'Import files',
      'Import a folder',
      'Document',
      'Spreadsheet',
      'Presentation',
      'Text',
    ]);
    if (action === 'dismiss') {
      await menu.locator('ion-backdrop').click();
      await expect(menu).toBeHidden();
    } else if (action) {
      await actions.locator('.list-group-item__label', { hasText: action }).click();
      await expect(menu).toBeHidden();
    }
  } else if (mode === 'readonly') {
    await expect(menu).toBeHidden();
  }
}

interface WorkspaceContextMenuOptions {
  isHidden?: boolean;
  isFavorite?: boolean;
  isDesktop?: boolean;
  canClaim?: boolean;
}

export async function checkWorkspaceContextMenu(
  page: MsPage,
  mode: 'owner' | 'archived' | 'deleted' | 'normal',
  action?: string | 'dismiss',
  options?: WorkspaceContextMenuOptions,
): Promise<void> {
  const menu = page.locator(page.displaySize === DisplaySize.Large ? '.workspace-context-menu' : '.workspace-context-sheet-modal');
  const actions = menu
    .locator('.menu-list')
    .locator(page.displaySize === DisplaySize.Large ? '.list-group-item__label' : '.list-group-item__label-small');
  const titles = menu.locator('.menu-list').locator('.list-group-title__label');

  await expect(menu).toBeVisible();
  if (mode === 'owner') {
    if (page.displaySize === DisplaySize.Large) {
      await expect(titles).toHaveText(['Workspace management', 'Collaboration', 'Miscellaneous']);
    }
    await expect(actions).toHaveText([
      ...(options?.canClaim ? ['Claim ownership'] : []),
      'Rename',
      ...(options?.isDesktop ? ['Open in explorer'] : []),
      'History',
      options?.isHidden ? 'Show this workspace' : 'Hide this workspace',
      'Archive this workspace',
      'Activity',
      'Details',
      'Delete this workspace',
      'Copy link',
      'Sharing and roles',
      options?.isFavorite ? 'Remove from Favorites' : 'Add to Favorites',
    ]);
  } else if (mode === 'archived') {
    if (page.displaySize === DisplaySize.Large) {
      await expect(titles).toHaveText(['Workspace management']);
    }
    await expect(actions).toHaveText(['History', 'Restore this workspace', 'Activity', 'Details', 'Delete this workspace']);
  } else if (mode === 'deleted') {
    if (page.displaySize === DisplaySize.Large) {
      await expect(titles).toHaveText(['Workspace management']);
    }
    await expect(actions).toHaveText(['History', 'Restore this workspace', 'Activity', 'Details']);
  } else if (mode === 'normal') {
    if (page.displaySize === DisplaySize.Large) {
      await expect(titles).toHaveText(['Workspace management', 'Collaboration', 'Miscellaneous']);
    }
    await expect(actions).toHaveText([
      ...(options?.canClaim ? ['Claim ownership'] : []),
      'History',
      options?.isHidden ? 'Show this workspace' : 'Hide this workspace',
      'Details',
      'Copy link',
      'Sharing and roles',
      options?.isFavorite ? 'Remove from Favorites' : 'Add to Favorites',
    ]);
  }

  if (action === 'dismiss') {
    await menu.locator('ion-backdrop').click({ position: { x: 5, y: 5 } });
    await expect(menu).toBeHidden();
  } else if (action) {
    await actions.filter({ hasText: action }).click();
    await expect(menu).toBeHidden();
  }
}

export async function checkUserContextMenu(
  page: MsPage,
  clientRole: 'Administrator' | 'Standard',
  userRole: 'Administrator' | 'External' | 'Standard' | 'multi-users',
  action?: string | 'dismiss',
  options?: { isRevoked?: boolean },
): Promise<void> {
  const menu = page.locator(page.displaySize === DisplaySize.Large ? '.user-context-menu' : '.user-context-sheet-modal');
  const labels = menu.locator(page.displaySize === DisplaySize.Large ? '.list-group-item__label' : '.list-group-item__label-small');

  const expectedTitles = [
    ...(clientRole === 'Administrator' && !options?.isRevoked && userRole !== 'multi-users' ? ['Deletion'] : []),
    ...(userRole !== 'multi-users' ? ['Copy roles'] : []),
    ...(userRole !== 'External' && !options?.isRevoked ? ['Profile'] : []),
    ...(userRole !== 'multi-users' ? ['User details'] : []),
  ];
  const expectedLabels = [
    ...(clientRole === 'Administrator' && !options?.isRevoked && userRole !== 'multi-users' ? ['Revoke this user'] : []),
    ...(userRole !== 'multi-users' ? ['Copy workspace roles'] : []),
    ...(userRole !== 'External' && !options?.isRevoked ? (userRole === 'multi-users' ? ['Change profiles'] : ['Change profile']) : []),
    ...(userRole !== 'multi-users' ? ['Details'] : []),
  ];

  await expect(menu).toBeVisible();
  if (page.displaySize === DisplaySize.Large) {
    await expect(menu.locator('.list-group-title')).toHaveText(expectedTitles);
  }
  await expect(labels).toHaveText(expectedLabels);
  if (action === 'dismiss') {
    await menu.locator('ion-backdrop').click();
    await expect(menu).toBeHidden();
  } else if (action) {
    expect(expectedLabels).toContain(action);
    await labels.filter({ hasText: action }).click();
    await expect(menu).toBeHidden();
  }
}
