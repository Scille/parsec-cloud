// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import { Locator } from '@playwright/test';
import {
  checkEntryContextMenu,
  createFolder,
  DocumentsPage,
  dragAndDropFile,
  expect,
  FileOperationMenu,
  fillIonInput,
  MsPage,
  msTest,
} from '@tests/e2e/helpers';

// Opens the file in the text editor, appends some text and waits for it to be saved
async function addContentToFile(page: MsPage, entry: Locator, text: string): Promise<void> {
  await entry.locator('.label-name').click();
  await expect(page).toBeViewerPage();
  const editor = page.locator('.text-container').locator('.monaco-editor');
  await expect(editor).toBeVisible();
  await editor.locator('.view-lines').click();
  await page.keyboard.press('ControlOrMeta+End');
  await page.keyboard.type(text);
  // The text editor saves automatically after a few seconds
  await expect(page.locator('#saved-changes')).toBeVisible({ timeout: 10_000 });
  await page.locator('.file-handler-topbar').locator('.back-button').click();
  await expect(page).toBeDocumentPage();
}

// The timeline only contains the versions synced with the server, so each step
// has to be synced before the next one, otherwise they are merged in the same version.
async function waitForSync(entry: Locator): Promise<void> {
  await expect(entry.locator('.cloud-overlay')).toHaveClass(/cloud-overlay-ok/, { timeout: 15_000 });
}

msTest.describe(() => {
  msTest.use({
    documentsOptions: {
      empty: true,
    },
  });

  msTest('File timeline', async ({ documents }) => {
    msTest.setTimeout(60_000);

    const entries = documents.locator('.folder-container').locator('.file-list-item');
    await expect(entries).toHaveCount(0);

    // Create a new text file
    const popover = documents.locator('.new-file-popover');
    await documents.locator('.action-bar').locator('.ms-action-bar-button:visible').nth(1).click();
    await expect(popover).toBeVisible();
    await popover.locator('ion-item').filter({ hasText: 'Text' }).click();
    const nameModal = documents.locator('.text-input-modal');
    await expect(nameModal).toBeVisible();
    await fillIonInput(nameModal.locator('ion-input'), 'file.txt');
    await nameModal.locator('#next-button').click();
    await expect(nameModal).toBeHidden();
    await expect(entries).toHaveCount(1);
    await expect(entries.nth(0).locator('.label-name')).toHaveText('file.txt');
    await waitForSync(entries.nth(0));

    // Create a new folder
    await createFolder(documents, 'Folder');
    await expect(entries).toHaveCount(2);
    await expect(entries.locator('.label-name')).toHaveText(['Folder', 'file.txt']);
    await waitForSync(entries.nth(0));

    // Open the file and add some content
    await addContentToFile(documents, entries.nth(1), 'Hello');
    await expect(entries.nth(1).locator('.label-size')).toHaveText('5 B');
    await waitForSync(entries.nth(1));

    // Move the file to the folder
    await DocumentsPage.openActionPopover(documents, 1);
    await checkEntryContextMenu(documents, 'file-full', 'Move to', { canEdit: true });
    const moveModal = documents.locator('.folder-selection-modal');
    await expect(moveModal).toBeVisible();
    await moveModal.locator('.folder-container').getByRole('listitem').nth(0).click();
    await expect(moveModal.locator('.current-folder__text')).toHaveText('Folder');
    await moveModal.locator('#next-button').click();
    await expect(moveModal).toBeHidden();
    const menu = new FileOperationMenu(documents);
    await menu.expectVisible();
    await menu.expectOperationsDone();
    await menu.close();
    await expect(entries).toHaveCount(1);
    await expect(entries.nth(0).locator('.label-name')).toHaveText('Folder');

    // Edit the file again, from its new location
    await entries.nth(0).dblclick();
    await expect(documents).toHaveHeader(['wksp1', 'Folder'], true, true);
    await expect(entries).toHaveCount(1);
    await expect(entries.nth(0).locator('.label-name')).toHaveText('file.txt');
    await waitForSync(entries.nth(0));
    await addContentToFile(documents, entries.nth(0), ' World');
    await expect(entries.nth(0).locator('.label-size')).toHaveText('11 B');
    await waitForSync(entries.nth(0));

    // Overwrite the file by importing a file with the same name
    const dupModal = documents.locator('.file-operation-conflicts-modal');
    await dragAndDropFile(
      documents,
      documents.locator('.folder-container').locator('.drop-zone').nth(0),
      [],
      [{ name: 'file.txt', content: btoa('Overwritten content') }],
    );
    await expect(dupModal).toBeVisible();
    const dupButtons = dupModal.locator('.modal-footer-buttons__item');
    await expect(dupButtons).toHaveText(['Ignore', 'Replace', 'Keep both']);
    await dupButtons.nth(1).click();
    await expect(dupModal).toBeHidden();
    await menu.expectVisible();
    await menu.expectOperationsDone();
    await menu.close();
    await expect(entries).toHaveCount(1);
    await expect(entries.nth(0).locator('.label-name')).toHaveText('file.txt');
    await expect(entries.nth(0).locator('.label-size')).toHaveText('19 B');
    await waitForSync(entries.nth(0));

    // Open the file's activity
    const timeline = documents.locator('.file-activity');
    await expect(timeline).toBeHidden();
    await DocumentsPage.openActionPopover(documents, 0);
    await checkEntryContextMenu(documents, 'file-full', 'Activity', { canEdit: true });
    await expect(timeline).toBeVisible();
    await expect(timeline.locator('.file-activity-header__subtitle')).toHaveText('file.txt');

    // Check the events, oldest first
    const events = timeline.locator('.file-timeline-event');
    await expect(events).toHaveCount(5);
    await expect(events.locator('.activity-event-content__text')).toHaveText([
      'Created by Alicey McAliceFace',
      'Updated by Alicey McAliceFace',
      'Moved by Alicey McAliceFace',
      'Updated by Alicey McAliceFace',
      'Updated by Alicey McAliceFace',
    ]);
    // Move from the workspace root to the folder
    await expect(events.nth(2).locator('.file-timeline-moved__folder-name')).toHaveText(['wksp1', 'Folder']);
  });
});
