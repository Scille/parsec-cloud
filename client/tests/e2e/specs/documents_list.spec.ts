// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import { TestInfo } from '@playwright/test';
import {
  clearLibParsecMocks,
  createFolder,
  DisplaySize,
  documentsToggleViewMode,
  expect,
  getClipboardText,
  importDefaultFiles,
  ImportDocuments,
  mockLibParsec,
  msTest,
  resizePage,
  selectFile,
  setWriteClipboardPermission,
  unselectFile,
} from '@tests/e2e/helpers';

msTest.describe(() => {
  msTest.use({
    documentsOptions: {
      empty: true,
    },
  });

  for (const displaySize of ['small', 'large']) {
    msTest(`Documents page default state on ${displaySize} display`, { tag: '@important' }, async ({ documents }, testInfo: TestInfo) => {
      await importDefaultFiles(documents, testInfo, ImportDocuments.Mp3 | ImportDocuments.Pdf, true);

      const entries = documents.locator('.folder-container').locator('.file-list-item');
      if (displaySize === DisplaySize.Small) {
        await documents.setDisplaySize(DisplaySize.Small);
        await expect(entries.locator('.file-name').locator('.label-name')).toHaveText(['Dir_Folder', 'audio.mp3', 'pdfDocument.pdf']);
        await expect(entries.locator('.data-date')).toHaveText(['now', 'now', 'now']);
        await expect(entries.locator('.data-size')).toHaveText(['40.9 KB', '76.9 KB']);
        await expect(entries.nth(0).locator('.options-button')).toBeVisible();
        await expect(entries.nth(1).locator('.options-button')).toBeVisible();
        await expect(entries.nth(2).locator('.options-button')).toBeVisible();
      } else {
        const actionBar = documents.locator('#folders-ms-action-bar');
        await expect(actionBar.locator('.ms-action-bar-button:visible')).toHaveText(['New folder', 'New file', 'Import']);
        await expect(actionBar.locator('.counter')).toHaveText('3 items', { useInnerText: true });
        await expect(actionBar.locator('#select-popover-button')).toHaveText('Name');
        await expect(actionBar.locator('#grid-view')).toNotHaveDisabledAttribute();
        await expect(actionBar.locator('#list-view')).toHaveDisabledAttribute();
        await expect(entries).toHaveCount(3);
        await expect(entries.locator('.file-name').locator('.label-name')).toHaveText(['Dir_Folder', 'audio.mp3', 'pdfDocument.pdf']);
        await expect(entries.locator('.file-last-update')).toHaveText(['now', 'now', 'now']);
        await expect(entries.locator('.file-creation-date')).toHaveText(['now', 'now', 'now']);
        await expect(entries.locator('.file-size')).toHaveText(['', '40.9 KB', '76.9 KB']);
      }
    });
  }

  msTest('Check documents in grid mode', async ({ documents }, testInfo: TestInfo) => {
    await importDefaultFiles(documents, testInfo, ImportDocuments.Mp3 | ImportDocuments.Pdf, true);
    await documentsToggleViewMode(documents);
    const entries = documents.locator('.folder-container').locator('.file-card-item');
    await expect(entries).toHaveCount(3);
    await expect(entries.locator('.file-card__title')).toHaveText(['Dir_Folder', 'audio.mp3', 'pdfDocument.pdf']);
    await expect(entries.locator('.file-card-last-update')).toHaveText(['now', 'now', 'now']);
  });

  msTest('Sort document by creation date', async ({ documents }, testInfo: TestInfo) => {
    await importDefaultFiles(documents, testInfo, ImportDocuments.Mp3 | ImportDocuments.Pdf | ImportDocuments.Png, true);
    const actionBar = documents.locator('#folders-ms-action-bar');
    await expect(actionBar.locator('.counter')).toHaveText('4 items', { useInnerText: true });
    const entries = documents.locator('.folder-container').locator('.file-list-item');

    await expect(entries.locator('.file-name').locator('.label-name')).toHaveText([
      'Dir_Folder',
      'audio.mp3',
      'image.png',
      'pdfDocument.pdf',
    ]);

    const sorterPopoverButton = actionBar.locator('#select-popover-button');
    await expect(sorterPopoverButton).toHaveText('Name');
    await sorterPopoverButton.click();
    const sorterPopover = documents.locator('.sorter-popover');
    await expect(sorterPopover).toBeVisible();
    await expect(sorterPopover.locator('ion-item').nth(3)).toHaveText('Creation date');
    await sorterPopover.locator('ion-item').nth(3).click();
    await expect(sorterPopover).toBeHidden();

    await expect(entries.locator('.file-name').locator('.label-name')).toHaveText([
      'Dir_Folder',
      'audio.mp3',
      'pdfDocument.pdf',
      'image.png',
    ]);

    await sorterPopoverButton.click();
    await expect(sorterPopover).toBeVisible();
    await sorterPopover.locator('.order-button').click();
    await expect(sorterPopover).toBeHidden();

    await expect(entries.locator('.file-name').locator('.label-name')).toHaveText([
      'Dir_Folder',
      'image.png',
      'pdfDocument.pdf',
      'audio.mp3',
    ]);
  });

  msTest('Sort document with header title', async ({ documents }, testInfo: TestInfo) => {
    await importDefaultFiles(documents, testInfo, ImportDocuments.Mp3 | ImportDocuments.Pdf | ImportDocuments.Png, true);
    const actionBar = documents.locator('#folders-ms-action-bar');
    const entries = documents.locator('.folder-container').locator('.file-list-item');
    const sorterPopoverButton = actionBar.locator('#select-popover-button');
    await expect(entries).toHaveCount(4);

    const headerNameLabel = documents.locator('.list-header-label').nth(1);
    await expect(headerNameLabel).toBeVisible();
    await expect(headerNameLabel).toHaveText('Name');
    await expect(sorterPopoverButton).toHaveText('Name');
    await expect(sorterPopoverButton).toHaveAttribute('sort-ascending', 'true');

    // Folder should stay at the top
    await expect(entries.locator('.label-name')).toHaveText(['Dir_Folder', 'audio.mp3', 'image.png', 'pdfDocument.pdf']);

    // Revert the order
    await headerNameLabel.click();
    await expect(sorterPopoverButton).toHaveAttribute('sort-ascending', 'false');
    // Folder should stay at the top
    await expect(entries.locator('.label-name')).toHaveText(['Dir_Folder', 'pdfDocument.pdf', 'image.png', 'audio.mp3']);
    await expect(entries.locator('.file-size')).toHaveText(['', '76.9 KB', '6.18 KB', '40.9 KB']);

    const headerSizeLabel = documents.locator('.list-header-label').nth(5);
    await expect(headerSizeLabel).toBeVisible();
    await expect(headerSizeLabel).toHaveText('Size');
    await headerSizeLabel.click();
    await expect(sorterPopoverButton).toHaveText('Size');
    await expect(sorterPopoverButton).toHaveAttribute('sort-ascending', 'false');

    await expect(entries.locator('.label-name')).toHaveText(['Dir_Folder', 'pdfDocument.pdf', 'audio.mp3', 'image.png']);
    await expect(entries.locator('.file-size')).toHaveText(['', '76.9 KB', '40.9 KB', '6.18 KB']);

    // Revert the order
    await headerSizeLabel.click();
    await expect(sorterPopoverButton).toHaveAttribute('sort-ascending', 'true');
    // Folder should stay at the top
    await expect(entries.locator('.label-name')).toHaveText(['Dir_Folder', 'image.png', 'audio.mp3', 'pdfDocument.pdf']);
    await expect(entries.locator('.file-size')).toHaveText(['', '6.18 KB', '40.9 KB', '76.9 KB']);
  });

  msTest('Select all documents', async ({ documents }, testInfo: TestInfo) => {
    await importDefaultFiles(documents, testInfo, ImportDocuments.Mp3 | ImportDocuments.Pdf | ImportDocuments.Png, true);
    await documents.waitForTimeout(500);
    const globalCheckbox = documents.locator('.folder-container').locator('.files-list-header').locator('.ms-checkbox');
    await expect(globalCheckbox).not.toBeChecked();
    await globalCheckbox.check();
    await expect(globalCheckbox).toBeChecked();
    const actionBar = documents.locator('#folders-ms-action-bar');
    await expect(actionBar.locator('.counter')).toHaveText('4 selected items');

    const entries = documents.locator('.folder-container').locator('.file-list-item');
    await expect(entries.nth(0).locator('.ms-checkbox')).toBeChecked();
    await expect(entries.nth(1).locator('.ms-checkbox')).toBeChecked();
    await expect(entries.nth(2).locator('.ms-checkbox')).toBeChecked();
    await expect(entries.nth(3).locator('.ms-checkbox')).toBeChecked();

    await expect(actionBar.locator('.ms-action-bar-button:visible')).toHaveCount(4);
    await expect(actionBar.locator('.ms-action-bar-button:visible')).toHaveText(['Move to', 'Make a copy', 'Delete', 'Download']);
    await expect(actionBar.locator('.counter')).toHaveText('4 selected items');

    await unselectFile(entries.nth(1));

    await expect(globalCheckbox).not.toBeChecked();
    await expect(globalCheckbox).toHaveAttribute('ms-indeterminate', 'true');
    await expect(actionBar.locator('.counter')).toHaveText('3 selected items');

    await globalCheckbox.check();
    await expect(globalCheckbox).toBeChecked();
    await expect(entries.nth(1).locator('.ms-checkbox')).toBeChecked();

    await globalCheckbox.uncheck();
    await expect(globalCheckbox).not.toBeChecked();
    await expect(entries.nth(0).locator('.ms-checkbox')).not.toBeChecked();
    await expect(entries.nth(1).locator('.ms-checkbox')).not.toBeChecked();
    await expect(entries.nth(2).locator('.ms-checkbox')).not.toBeChecked();
    await expect(entries.nth(3).locator('.ms-checkbox')).not.toBeChecked();

    await expect(actionBar.locator('.counter')).toHaveText('4 items');
  });

  for (const displaySize of [DisplaySize.Small, DisplaySize.Large]) {
    msTest(`Header breadcrumbs ${displaySize} display`, async ({ documents }, testInfo: TestInfo) => {
      async function navigateDown(): Promise<void> {
        await documents.locator('.folder-container').getByRole('listitem').nth(0).locator('.label-name').click();
      }

      async function clickOnBreadcrumb(i: number): Promise<void> {
        await documents.locator('#connected-header').locator('.topbar-left__breadcrumb').locator('ion-breadcrumb').nth(i).click();
      }

      await importDefaultFiles(documents, testInfo, ImportDocuments.Png, true);

      await setWriteClipboardPermission(documents.context(), true);

      if (displaySize === DisplaySize.Small) {
        await documents.setDisplaySize(DisplaySize.Small);
        const smallBreadcrumbsPopover = documents.locator('.breadcrumbs-popover');
        const currentFolder = documents.locator('.breadcrumb-file-mobile__title');

        await expect(documents.locator('#connected-header').locator('.topbar-left').locator('ion-breadcrumbs')).toBeHidden();
        await expect(smallBreadcrumbsPopover).toBeHidden();
        await navigateDown();
        await expect(currentFolder).toHaveText('Dir_Folder');
        await documents.locator('.topbar').locator('.breadcrumb-file-mobile').click();
        await expect(smallBreadcrumbsPopover).toBeVisible();
        await expect(smallBreadcrumbsPopover.locator('ion-text')).toHaveCount(1);
        await expect(smallBreadcrumbsPopover.locator('ion-text').nth(0)).toHaveText('wksp1');
        // Go back up to workspace root
        await smallBreadcrumbsPopover.locator('.breadcrumb-item').nth(0).click();
        await navigateDown();
        await expect(currentFolder).toHaveText('Dir_Folder');
        await expect(smallBreadcrumbsPopover).toBeHidden();
        await createFolder(documents, 'Subdir');
        await navigateDown();
        await expect(currentFolder).toHaveText('Subdir');

        await documents.locator('.topbar').locator('.copy-path-button').click();
        expect(await getClipboardText(documents)).toContain('wksp1:/Dir_Folder/Subdir');
        await documents.locator('.topbar').locator('.breadcrumb-file-mobile').click();
        await expect(smallBreadcrumbsPopover.locator('ion-text')).toHaveCount(2);
        await expect(smallBreadcrumbsPopover.locator('ion-text').nth(0)).toHaveText('wksp1');
        await expect(smallBreadcrumbsPopover.locator('ion-text').nth(1)).toHaveText('Dir_Folder');
        await smallBreadcrumbsPopover.locator('.breadcrumb-item').nth(1).click();
        await expect(smallBreadcrumbsPopover).toBeHidden();
      } else {
        await expect(documents).toHaveHeader(['wksp1'], true, true);
        await navigateDown();
        await expect(documents).toHaveHeader(['wksp1', 'Dir_Folder'], true, true);
        await createFolder(documents, 'Subdir');
        await navigateDown();
        await expect(documents).toHaveHeader(['wksp1', '', 'Subdir'], true, true);
        await createFolder(documents, 'Subdir 2');
        await navigateDown();
        await expect(documents).toHaveHeader(['wksp1', '', '', 'Subdir 2'], true, true);
        await createFolder(documents, 'Subdir 3');
        await navigateDown();
        await expect(documents).toHaveHeader(['wksp1', '', '', '', 'Subdir 3'], true, true);
        await documents.locator('.topbar').locator('.copy-path-button').click();
        expect(await getClipboardText(documents)).toContain('wksp1:/Dir_Folder/Subdir/Subdir 2/Subdir 3');
        await clickOnBreadcrumb(2);
        const popoverItems = documents.locator('ion-popover').locator('.breadcrumb-item');
        await expect(popoverItems).toHaveCount(3);
        await popoverItems.nth(2).click();
        await expect(documents).toHaveHeader(['wksp1', '', '', 'Subdir 2'], true, true);
        await clickOnBreadcrumb(2);
        await expect(popoverItems).toHaveCount(2);
        await popoverItems.nth(1).click();
        await expect(documents).toHaveHeader(['wksp1', '', 'Subdir'], true, true);
        await clickOnBreadcrumb(1);
        await documents.locator('.topbar').locator('.copy-path-button').click();
        expect(await getClipboardText(documents)).toContain('wksp1:/');
        await expect(documents).toHaveHeader(['wksp1'], true, true);
        await clickOnBreadcrumb(0);
        await expect(documents).toBeWorkspacePage();
      }
    });
  }

  msTest('Import context menu', async ({ documents }) => {
    await expect(documents.locator('.import-popover')).toBeHidden();
    const actionBar = documents.locator('#folders-ms-action-bar');
    await actionBar.locator('.ms-action-bar-button:visible').nth(2).click();

    const popover = documents.locator('.import-popover');
    await expect(popover).toBeVisible();

    await expect(popover.getByRole('listitem')).toHaveText(['Import files', 'Import a folder']);
  });

  msTest('Selection in grid mode by clicking on the checkbox', async ({ documents }, testInfo: TestInfo) => {
    await importDefaultFiles(documents, testInfo, ImportDocuments.Png | ImportDocuments.Pdf, true);

    await documents.waitForTimeout(500);
    const actionBar = documents.locator('#folders-ms-action-bar');

    await expect(actionBar.locator('.counter')).toHaveText('3 items');
    const globalCheckbox = documents.locator('.folder-container').locator('.files-list-header').locator('.ms-checkbox');
    await expect(globalCheckbox).not.toBeChecked();
    await globalCheckbox.check();
    await expect(globalCheckbox).toBeChecked();
    await expect(actionBar.locator('.counter')).toHaveText('3 selected items');

    const listEntries = documents.locator('.folder-container').locator('.file-list-item');

    await expect(listEntries.nth(0).locator('.ms-checkbox')).toBeChecked();
    await expect(listEntries.nth(1).locator('.ms-checkbox')).toBeChecked();
    await expect(listEntries.nth(2).locator('.ms-checkbox')).toBeChecked();

    await expect(actionBar.locator('.counter')).toHaveText('3 selected items');

    await documentsToggleViewMode(documents);
    await expect(actionBar.locator('.counter')).toHaveText('3 selected items');
    const entries = documents.locator('.folder-container').locator('.file-card-item');

    await expect(entries.nth(0).locator('.ms-checkbox')).toBeChecked();
    await expect(entries.nth(1).locator('.ms-checkbox')).toBeChecked();
    await expect(entries.nth(2).locator('.ms-checkbox')).toBeChecked();

    await unselectFile(entries.nth(1));
    await expect(actionBar.locator('.counter')).toHaveText('2 selected items');
    await unselectFile(entries.nth(2));
    await expect(actionBar.locator('.counter')).toHaveText('1 selected item');

    await expect(entries.nth(0).locator('.ms-checkbox')).toBeChecked();
    await expect(entries.nth(1).locator('.ms-checkbox')).not.toBeChecked();
    await expect(entries.nth(2).locator('.ms-checkbox')).not.toBeChecked();
  });

  msTest('Selection in grid mode by clicking on the file item', async ({ documents }, testInfo: TestInfo) => {
    await importDefaultFiles(documents, testInfo, ImportDocuments.Png | ImportDocuments.Pdf, true);

    const actionBar = documents.locator('#folders-ms-action-bar');

    await expect(actionBar.locator('.counter')).toHaveText('3 items');

    await documents.waitForTimeout(500);

    const listEntries = documents.locator('.folder-container').locator('.file-list-item');

    await selectFile(listEntries.nth(0));
    await selectFile(listEntries.nth(1));

    await expect(actionBar.locator('.counter')).toHaveText('2 selected items');

    await documentsToggleViewMode(documents);
    await expect(actionBar.locator('.counter')).toHaveText('2 selected items');
    const entries = documents.locator('.folder-container').locator('.file-card-item');

    await expect(entries.nth(0).locator('.ms-checkbox')).toBeChecked();
    await expect(entries.nth(1).locator('.ms-checkbox')).toBeChecked();

    await unselectFile(entries.nth(0));
    await unselectFile(entries.nth(1));
    await expect(actionBar.locator('.counter')).toHaveText('3 items');
    await entries.nth(1).locator('.file-card__title').click();
    await expect(documents).toBeViewerPage();
  });

  msTest('Check in FoldersPage if action bar updates after resized', async ({ documents }, testInfo: TestInfo) => {
    await importDefaultFiles(documents, testInfo, ImportDocuments.Png, true);

    const actionBar = documents.locator('#folders-ms-action-bar');
    const actionsBarButtons = actionBar.locator('.ms-action-bar-button--visible');
    const actionBarMoreButton = actionBar.locator('#action-bar-more-button');
    const popover = documents.locator('.action-bar-more-popover');

    await resizePage(documents, 1600);
    await expect(actionBar).toBeVisible();
    await expect(actionsBarButtons).toHaveCount(3);
    await expect(actionsBarButtons).toHaveText(['New folder', 'New file', 'Import']);
    await expect(actionBarMoreButton).toBeHidden();

    await resizePage(documents, 820);
    await expect(actionsBarButtons).toContainText([]);
    await expect(actionBarMoreButton).toBeVisible();
    await actionBarMoreButton.click();
    await expect(documents.locator('.popover-viewport').getByRole('listitem').nth(0)).toHaveText('New folder');
    await expect(documents.locator('.popover-viewport').getByRole('listitem').nth(1)).toHaveText('New file');
    await expect(documents.locator('.popover-viewport').getByRole('listitem').nth(2)).toHaveText('Import');
    await documents.keyboard.press('Escape');
    await expect(documents.locator('.popover-viewport')).toBeHidden();

    await resizePage(documents, 2000);
    const firstFileEntry = documents.locator('.folder-container').locator('.file-list-item').nth(1);
    await firstFileEntry.hover();
    await firstFileEntry.locator('.ms-checkbox').check();
    await expect(actionsBarButtons).toHaveText([
      'Preview',
      'Rename',
      'Move to',
      'Make a copy',
      'Delete',
      'Download',
      'History',
      'Copy link',
    ]);
    await expect(actionBarMoreButton).toBeVisible();

    // Resize to 1500px
    await resizePage(documents, 1500);
    await expect(actionsBarButtons).toHaveText(['Preview', 'Rename', 'Move to', 'Make a copy']);
    await expect(actionBarMoreButton).toBeVisible();
    await actionBarMoreButton.click();
    await expect(documents.locator('.popover-viewport').getByRole('listitem')).toHaveText([
      'Delete',
      'Download',
      'History',
      'Copy link',
      'Activity',
      'Details',
    ]);
    await documents.keyboard.press('Escape');

    // Resize to 1200px (to be sure the "more" button works)
    await resizePage(documents, 1200);
    await expect(actionsBarButtons).toHaveText(['Preview']);
    await expect(actionBarMoreButton).toBeVisible();
    await actionBarMoreButton.click();
    await expect(popover.getByRole('listitem')).toHaveText([
      'Rename',
      'Move to',
      'Make a copy',
      'Delete',
      'Download',
      'History',
      'Copy link',
      'Activity',
      'Details',
    ]);
    await documents.keyboard.press('Escape');

    // Finally, check if action bar is checkable after toggling the sidebar menu
    const topbarButton = documents.locator('#connected-header').locator('#trigger-toggle-menu-button');
    await expect(topbarButton).toBeVisible();
    await topbarButton.click();
    await expect(actionsBarButtons).toHaveText(['Preview', 'Rename', 'Move to', 'Make a copy']);
    await expect(actionBarMoreButton).toBeVisible();
    await actionBarMoreButton.click();
    await expect(popover.getByRole('listitem')).toHaveText(['Delete', 'Download', 'History', 'Copy link', 'Activity', 'Details']);
  });

  for (const gridMode of [false, true]) {
    msTest(`Selection in ${gridMode ? 'grid' : 'list'} mode by clicking on the item`, async ({ documents }, testInfo: TestInfo) => {
      await importDefaultFiles(documents, testInfo, ImportDocuments.Png | ImportDocuments.Pdf | ImportDocuments.Txt, true);
      await documents.waitForTimeout(500);

      if (gridMode) {
        await documentsToggleViewMode(documents);
      }
      const entries = documents.locator('.folder-container').locator(gridMode ? '.file-card-item' : '.file-list-item');
      const actionBar = documents.locator('#folders-ms-action-bar');

      await expect(actionBar.locator('.counter')).toHaveText('4 items');

      await expect(entries).toHaveCount(4);
      if (gridMode) {
        await entries.nth(1).click();
        await expect(actionBar.locator('.counter')).toHaveText('1 selected item');
        await expect(entries.nth(1).locator('.ms-checkbox')).toBeChecked();
        await entries.nth(3).click();
        await expect(entries.nth(3).locator('.ms-checkbox')).toBeChecked();
      } else {
        await entries.nth(1).click();
        await expect(actionBar.locator('.counter')).toHaveText('1 selected item');
        await expect(entries.nth(1).locator('.ms-checkbox')).toBeChecked();
        await entries.nth(3).click();
        await expect(entries.nth(3).locator('.ms-checkbox')).toBeChecked();
      }

      await expect(actionBar.locator('.counter')).toHaveText('2 selected items');
    });

    msTest(`Navigation back and forth in ${gridMode ? 'grid' : 'list'} mode`, async ({ documents }, testInfo: TestInfo) => {
      async function navigateDown(): Promise<void> {
        if (gridMode) {
          await documents.locator('.folder-container').locator('.file-card-item').nth(0).dblclick();
        } else {
          await documents.locator('.folder-container').getByRole('listitem').nth(0).dblclick();
        }
      }

      async function navigateUp(): Promise<void> {
        await documents
          .locator('#connected-header')
          .locator('.topbar-left')
          .locator('.back-button-container')
          .locator('ion-button')
          .click();
      }

      await importDefaultFiles(documents, testInfo, ImportDocuments.Png, true);

      if (gridMode) {
        await documentsToggleViewMode(documents);
      }

      await expect(documents).toHaveHeader(['wksp1'], true, true);
      await navigateDown();
      await expect(documents).toHaveHeader(['wksp1', 'Dir_Folder'], true, true);
      await createFolder(documents, 'Subdir');
      await navigateDown();
      await expect(documents).toHaveHeader(['wksp1', '', 'Subdir'], true, true);
      await navigateUp();
      await expect(documents).toHaveHeader(['wksp1', 'Dir_Folder'], true, true);
      await navigateUp();
      await expect(documents).toHaveHeader(['wksp1'], true, true);
      await navigateUp();
      await expect(documents).toBeWorkspacePage();
    });
  }

  msTest('List folder with offline mode', async ({ documents }, testInfo: TestInfo) => {
    await importDefaultFiles(documents, testInfo, ImportDocuments.Png, true);

    const errorListFolder = documents.locator('.error-list-folder');
    const noFilesContent = documents.locator('.no-files-content');

    await expect(errorListFolder).toBeHidden();
    await expect(noFilesContent).toBeHidden();

    await mockLibParsec(documents, [
      {
        name: 'workspaceStatFolderChildren',
        result: { ok: false, error: { tag: 'WorkspaceStatEntryErrorEntryNotFound', error: "Path doesn't exist" } },
      },
      {
        name: 'workspaceStatFolderChildrenById',
        result: { ok: false, error: { tag: 'WorkspaceStatEntryErrorEntryNotFound', error: "Path doesn't exist" } },
      },
    ]);

    await documents.locator('.folder-container').locator('.file-list-item').nth(0).dblclick();

    await expect(errorListFolder.locator('.container-textinfo__text')).toHaveText('Failed to list the content of this folder.');
    await expect(noFilesContent).toBeHidden();
    await expect(documents).toHaveHeader(['wksp1', 'Dir_Folder'], true, true);

    await clearLibParsecMocks(documents);
    await documents.locator('.topbar-left').locator('.back-button').click();
    await expect(documents).toHaveHeader(['wksp1'], true, true);
    const entries = documents.locator('.folder-container').locator('.file-list-item');
    await expect(entries).toHaveCount(2);
    await expect(noFilesContent).toBeHidden();
    await expect(errorListFolder).toBeHidden();
  });
});

msTest('Documents page default state in a read only workspace', async ({ documentsReadOnly }) => {
  const NAME_MATCHER_ARRAY = new Array(1).fill(/^Dir_[A-Za-z_]+$/).concat(new Array(8).fill(/^[A-Za-z0-9_.]+$/));
  const TIME_MATCHER_ARRAY = new Array(9).fill(/^(now|< 1 minute|(\d{1,2}|one) minutes? ago)$/);
  const SIZE_MATCHER_ARRAY = new Array(1).fill('').concat(new Array(8).fill(/^[0-9.]+ (K|M|G)?B$/));

  const actionBar = documentsReadOnly.locator('#folders-ms-action-bar');
  await expect(actionBar.locator('.ms-action-bar-button:visible')).toHaveCount(0);
  await expect(actionBar.locator('.right-side').locator('.label-role')).toHaveText('Reader');
  await expect(actionBar.locator('.counter')).toHaveText('9 items');
  await expect(actionBar.locator('#select-popover-button')).toHaveText('Name');
  await expect(actionBar.locator('#grid-view')).toNotHaveDisabledAttribute();
  await expect(actionBar.locator('#list-view')).toHaveDisabledAttribute();
  const entries = documentsReadOnly.locator('.folder-container').locator('.file-list-item');
  await expect(entries).toHaveCount(9);
  await expect(entries.locator('.file-name').locator('.label-name')).toHaveText(NAME_MATCHER_ARRAY);
  await expect(entries.locator('.file-last-update')).toHaveText(TIME_MATCHER_ARRAY);
  await expect(entries.locator('.file-creation-date')).toHaveText(TIME_MATCHER_ARRAY);
  await expect(entries.locator('.file-size')).toHaveText(SIZE_MATCHER_ARRAY);
  // Useless click just to move the mouse
  await documentsReadOnly.locator('.list-header-label').nth(1).click();
  for (const checkbox of await entries.locator('.checkbox').all()) {
    await expect(checkbox).toBeHidden();
  }
});
