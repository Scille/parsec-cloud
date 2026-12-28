// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import { Page } from '@playwright/test';
import { answerQuestion, DisplaySize, expect, msTest } from '@tests/e2e/helpers';

async function isInGridMode(page: Page): Promise<boolean> {
  return (await page.locator('#folders-ms-action-bar').locator('#grid-view').getAttribute('disabled')) !== null;
}

async function toggleViewMode(page: Page): Promise<void> {
  if (await isInGridMode(page)) {
    await page.locator('#folders-ms-action-bar').locator('#list-view').click();
  } else {
    await page.locator('#folders-ms-action-bar').locator('#grid-view').click();
  }
}

msTest('Files options tab menu display', async ({ documents }) => {
  await toggleViewMode(documents);
  await documents.setDisplaySize(DisplaySize.Small);
  const optionsTab = documents.locator('#tab-bar-options');
  const optionsTabModal = documents.locator('#tab-bar-options-modal');
  await expect(optionsTab).not.toBeVisible();
  await expect(optionsTabModal).not.toBeVisible();
  const entryFolder = documents.locator('.folder-container').locator('.folder-grid-item').nth(0);
  const entryFile = documents.locator('.folder-container').locator('.folder-grid-item').nth(1);

  // With 1 folder selected
  await entryFolder.hover();
  await entryFolder.locator('.ms-checkbox').check();
  await expect(entryFolder.locator('.ms-checkbox')).toBeChecked();
  await expect(optionsTab).toBeVisible();
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveCount(4);
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveText(['Rename', 'Move to', 'Make a copy', 'More']);
  await optionsTab.locator('.tab-bar-menu-button').nth(3).click();
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveText(['Rename', 'Move to', 'Make a copy', 'Less']);
  await expect(optionsTabModal).toBeVisible();
  await expect(optionsTabModal.locator('.tab-bar-menu-button')).toHaveCount(6);
  await expect(optionsTabModal.locator('.tab-bar-menu-button')).toHaveText([
    'Delete',
    'Download',
    'History',
    'Copy link',
    'Activity',
    'Details',
  ]);
  await optionsTab.locator('.tab-bar-menu-button').nth(3).click();
  await expect(optionsTabModal).not.toBeVisible();

  // With file + folder selected
  await entryFile.locator('.ms-checkbox').check();
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveCount(4);
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveText(['Move to', 'Make a copy', 'Delete', 'Download']);

  // With 1 file selected
  await entryFolder.locator('.ms-checkbox').uncheck();
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveCount(4);
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveText(['Preview', 'Rename', 'Move to', 'More']);
  await optionsTab.locator('.tab-bar-menu-button').nth(3).click();
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveText(['Preview', 'Rename', 'Move to', 'Less']);
  await expect(optionsTabModal).toBeVisible();
  await expect(optionsTabModal.locator('.tab-bar-menu-button')).toHaveCount(7);
  await expect(optionsTabModal.locator('.tab-bar-menu-button')).toHaveText([
    'Make a copy',
    'Delete',
    'Download',
    'History',
    'Copy link',
    'Activity',
    'Details',
  ]);

  // Nothing selected, menu goes away
  await optionsTab.locator('.tab-bar-menu-button').nth(3).click();
  await expect(optionsTabModal).not.toBeVisible();
});

msTest('Files options tab menu display with editics', async ({ documents }) => {
  await toggleViewMode(documents);
  await documents.setDisplaySize(DisplaySize.Small);
  const optionsTab = documents.locator('#tab-bar-options');
  const optionsTabModal = documents.locator('#tab-bar-options-modal');
  await expect(optionsTab).not.toBeVisible();
  await expect(optionsTabModal).not.toBeVisible();
  const entryFolder = documents.locator('.folder-container').locator('.folder-grid-item').nth(0);
  const entryFile = documents.locator('.folder-container').locator('.folder-grid-item').nth(2);

  // With 1 folder selected
  await entryFolder.hover();
  await entryFolder.locator('.ms-checkbox').check();
  await expect(optionsTab).toBeVisible();
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveCount(4);
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveText(['Rename', 'Move to', 'Make a copy', 'More']);
  await optionsTab.locator('.tab-bar-menu-button').nth(3).click();
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveText(['Rename', 'Move to', 'Make a copy', 'Less']);
  await expect(optionsTabModal).toBeVisible();
  await expect(optionsTabModal.locator('.tab-bar-menu-button')).toHaveCount(6);
  await expect(optionsTabModal.locator('.tab-bar-menu-button')).toHaveText([
    'Delete',
    'Download',
    'History',
    'Copy link',
    'Activity',
    'Details',
  ]);
  await optionsTab.locator('.tab-bar-menu-button').nth(3).click();
  await expect(optionsTabModal).not.toBeVisible();

  // With file + folder selected
  await entryFile.locator('.ms-checkbox').check();
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveCount(4);
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveText(['Move to', 'Make a copy', 'Delete', 'Download']);

  // With 1 file selected
  await entryFolder.locator('.ms-checkbox').uncheck();
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveCount(4);
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveText(['Preview', 'Edit', 'Rename', 'More']);
  await optionsTab.locator('.tab-bar-menu-button').nth(3).click();
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveText(['Preview', 'Edit', 'Rename', 'Less']);
  await expect(optionsTabModal).toBeVisible();
  await expect(optionsTabModal.locator('.tab-bar-menu-button')).toHaveCount(8);
  await expect(optionsTabModal.locator('.tab-bar-menu-button')).toHaveText([
    'Move to',
    'Make a copy',
    'Delete',
    'Download',
    'History',
    'Copy link',
    'Activity',
    'Details',
  ]);

  // Nothing selected, menu goes away
  await optionsTab.locator('.tab-bar-menu-button').nth(3).click();
  await expect(optionsTabModal).not.toBeVisible();
});

msTest('Files options tab menu display with editics on non-editable file', async ({ documents }) => {
  await toggleViewMode(documents);
  await documents.setDisplaySize(DisplaySize.Small);
  const optionsTab = documents.locator('#tab-bar-options');
  const optionsTabModal = documents.locator('#tab-bar-options-modal');
  await expect(optionsTab).not.toBeVisible();
  await expect(optionsTabModal).not.toBeVisible();
  const entryFolder = documents.locator('.folder-container').locator('.folder-grid-item').nth(0);
  const entryFile = documents.locator('.folder-container').locator('.folder-grid-item').nth(1);

  // With 1 folder selected
  await entryFolder.hover();
  await entryFolder.locator('.ms-checkbox').check();
  await expect(optionsTab).toBeVisible();
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveCount(4);
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveText(['Rename', 'Move to', 'Make a copy', 'More']);
  await optionsTab.locator('.tab-bar-menu-button').nth(3).click();
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveText(['Rename', 'Move to', 'Make a copy', 'Less']);
  await expect(optionsTabModal).toBeVisible();
  await expect(optionsTabModal.locator('.tab-bar-menu-button')).toHaveCount(6);
  await expect(optionsTabModal.locator('.tab-bar-menu-button')).toHaveText([
    'Delete',
    'Download',
    'History',
    'Copy link',
    'Activity',
    'Details',
  ]);
  await optionsTab.locator('.tab-bar-menu-button').nth(3).click();
  await expect(optionsTabModal).not.toBeVisible();

  // With file + folder selected
  await entryFile.locator('.ms-checkbox').check();
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveCount(4);
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveText(['Move to', 'Make a copy', 'Delete', 'Download']);

  // With 1 file selected
  await entryFolder.locator('.ms-checkbox').uncheck();
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveCount(4);
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveText(['Preview', 'Rename', 'Move to', 'More']);
  await optionsTab.locator('.tab-bar-menu-button').nth(3).click();
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveText(['Preview', 'Rename', 'Move to', 'Less']);
  await expect(optionsTabModal).toBeVisible();
  await expect(optionsTabModal.locator('.tab-bar-menu-button')).toHaveCount(7);
  await expect(optionsTabModal.locator('.tab-bar-menu-button')).toHaveText([
    'Make a copy',
    'Delete',
    'Download',
    'History',
    'Copy link',
    'Activity',
    'Details',
  ]);

  // Nothing selected, menu goes away
  await optionsTab.locator('.tab-bar-menu-button').nth(3).click();
  await expect(optionsTabModal).not.toBeVisible();
});

msTest('Test files options tab menu', async ({ documents, context }) => {
  msTest.setTimeout(45_000);

  await toggleViewMode(documents);
  await documents.setDisplaySize(DisplaySize.Small);
  await context.grantPermissions(['clipboard-write']);

  const optionsTab = documents.locator('#tab-bar-options');
  const optionsTabModal = documents.locator('#tab-bar-options-modal');
  const entryFile = documents.locator('.folder-container').locator('.folder-grid-item').nth(1);

  async function selectFile(): Promise<void> {
    await entryFile.hover();
    await entryFile.locator('.ms-checkbox').check();
    await expect(optionsTab).toBeVisible();
  }

  await selectFile();
  const tabItem = optionsTab.locator('.tab-bar-menu-button');
  await expect(tabItem).toHaveCount(4);
  await expect(tabItem).toHaveText(['Preview', 'Rename', 'Move to', 'More']);

  // `Preview` button
  await tabItem.nth(0).click();
  await documents.waitForTimeout(1000);
  await expect(documents).toBeViewerPage();
  await expect(documents.locator('.file-handler-topbar')).toBeVisible();
  await expect(documents.locator('.file-handler-topbar').locator('.file-handler-topbar__title')).toHaveText('audio.mp3');
  await documents.locator('.file-handler-topbar').locator('.topbar-left-content').locator('.back-button').click();
  await expect(documents).toBeDocumentPage();

  // `Rename` button
  await selectFile();
  await tabItem.nth(1).click();
  await expect(documents.locator('.text-input-modal')).toBeVisible();
  await expect(documents.locator('.text-input-modal').locator('ion-text')).toHaveText('Rename a file');
  await documents.locator('.text-input-modal').locator('.closeBtn').click();
  await expect(documents.locator('.text-input-modal')).toBeHidden();
  await expect(documents).toBeDocumentPage();

  // `Move` button
  await selectFile();
  await tabItem.nth(2).click();
  await expect(documents.locator('.folder-selection-modal')).toBeVisible();
  await expect(documents.locator('.folder-selection-modal').locator('.ms-modal-header__title')).toHaveText('Move one item');
  await documents.locator('.folder-selection-modal').locator('.closeBtn').click();
  await expect(documents.locator('.folder-selection-modal')).toBeHidden();

  // `More` button
  await selectFile();
  await tabItem.nth(3).click();
  await expect(optionsTabModal).toBeVisible();
  const tabModalItem = optionsTabModal.locator('.tab-bar-menu-button');
  await expect(tabModalItem).toHaveCount(7);
  await expect(tabModalItem).toHaveText(['Make a copy', 'Delete', 'Download', 'History', 'Copy link', 'Activity', 'Details']);

  // `Copy` button
  await tabModalItem.nth(0).click();
  await expect(optionsTabModal).toBeHidden();
  await expect(documents.locator('.folder-selection-modal')).toBeVisible();
  await expect(documents.locator('.folder-selection-modal').locator('.ms-modal-header__title')).toHaveText('Copy one item');
  await documents.locator('.folder-selection-modal').locator('.closeBtn').click();
  await expect(documents.locator('.folder-selection-modal')).toBeHidden();

  // `Delete` button
  await selectFile();
  await tabItem.nth(3).click();
  await expect(optionsTabModal).toBeVisible();
  await tabModalItem.nth(1).click();
  await answerQuestion(documents, false, { expectedTitleText: 'Delete one file' });

  // `History` button
  await selectFile();
  await tabItem.nth(3).click();
  await expect(optionsTabModal).toBeVisible();
  await tabModalItem.nth(3).click();
  await expect(optionsTabModal).toBeVisible();
  await expect(documents).toBeWorkspaceHistoryPage();
  await expect(documents.locator('.history-container')).toBeVisible();
  await expect(documents.locator('.history-container').locator('.breadcrumb-file-mobile__title')).toHaveText('wksp1');
  await documents.locator('#connected-header').locator('.topbar-left').locator('.back-button-container').click();
  await expect(documents).toBeDocumentPage();

  // `Copy link` button
  await selectFile();
  await tabItem.nth(3).click();
  await expect(optionsTabModal).toBeVisible();
  await tabModalItem.nth(4).click();
  await expect(optionsTabModal).toBeHidden();
  await expect(documents).toShowToast('Link has been copied to clipboard.', 'Info');
  const filePath = await documents.evaluate(() => navigator.clipboard.readText());
  expect(filePath).toMatch(/^https?:\/\/.+\/redirect\/.+a=path&p=.+$/);

  // `Activity` button
  await selectFile();
  const timeline = documents.locator('.file-activity');
  await expect(timeline).toBeHidden();
  await tabItem.nth(3).click();
  await expect(optionsTabModal).toBeVisible();
  await tabModalItem.nth(5).click();
  await expect(timeline).toBeVisible();
  await timeline.locator('.file-activity-header__close').click();

  // `Details` button
  await selectFile();
  await tabItem.nth(3).click();
  await expect(optionsTabModal).toBeVisible();
  await tabModalItem.nth(6).click();
  await expect(optionsTabModal).toBeHidden();
  await expect(documents.locator('.file-details-modal')).toBeVisible();
  await expect(documents.locator('.file-details-modal').locator('.ms-modal-header__title')).toHaveText('Details on the file');
  await documents.locator('.file-details-modal').locator('.closeBtn').click();
  await expect(documents.locator('.file-details-modal')).toBeHidden();
});

msTest('Users options tab menu display', async ({ usersPage }) => {
  await usersPage.setDisplaySize(DisplaySize.Small);
  const optionsTab = usersPage.locator('#tab-bar-options');
  await expect(optionsTab).not.toBeVisible();
  const user1 = usersPage.locator('#users-page-user-list').getByRole('listitem').nth(1);
  const user2 = usersPage.locator('#users-page-user-list').getByRole('listitem').nth(2);

  // With 1 External selected
  await user2.hover();
  await user2.locator('.ms-checkbox').check();
  await expect(optionsTab).toBeVisible();
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveCount(3);
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveText(['Details', 'Roles', 'Revoke']);

  // With External + Standard selected
  await user1.locator('.ms-checkbox').check();
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveCount(1);
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveText(['Profile']);

  // With 1 Standard selected
  await user2.locator('.ms-checkbox').uncheck();
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveCount(4);
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveText(['Details', 'Roles', 'Profile', 'Revoke']);

  // Nothing selected, menu goes away
  await user1.locator('.ms-checkbox').uncheck();
  await expect(optionsTab).not.toBeVisible();
});

msTest('Test user options tab menu', async ({ usersPage }) => {
  await usersPage.setDisplaySize(DisplaySize.Small);
  const optionsTab = usersPage.locator('#tab-bar-options');
  const user1 = usersPage.locator('#users-page-user-list').getByRole('listitem').nth(1);
  await user1.hover();
  await user1.locator('.ms-checkbox').check();
  await expect(optionsTab).toBeVisible();
  await expect(optionsTab.locator('.tab-bar-menu-button')).toHaveCount(4);
  const tabItem = optionsTab.locator('.tab-bar-menu-button');
  await expect(tabItem).toHaveText(['Details', 'Roles', 'Profile', 'Revoke']);

  // `Details` button
  await tabItem.nth(0).click();
  await expect(usersPage.locator('.user-details-modal')).toBeVisible();
  await usersPage.locator('.user-details-modal').locator('.closeBtn').click();

  // `Role assign` button
  await tabItem.nth(1).click();
  await expect(usersPage.locator('.role-assignment-modal')).toBeVisible();
  await usersPage.locator('.role-assignment-modal').locator('.closeBtn').nth(1).click();

  // `Profile` button
  await user1.hover();
  await user1.locator('.ms-checkbox').check();
  await tabItem.nth(2).click();
  await expect(usersPage.locator('.update-profile-modal')).toBeVisible();
  await usersPage.locator('.update-profile-modal').locator('.closeBtn').click();

  // `Revoke` button
  await user1.hover();
  await user1.locator('.ms-checkbox').check();
  await tabItem.nth(3).click();
  await expect(usersPage.locator('.text-input-modal')).toBeVisible();
  await expect(usersPage.locator('.text-input-modal').locator('.ms-modal-header__title')).toHaveText('Revoke this user');
});
