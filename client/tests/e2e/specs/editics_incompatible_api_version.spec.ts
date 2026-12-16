// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import { TestInfo } from '@playwright/test';
import {
  checkEntryContextMenu,
  expect,
  expectParagraphTexts,
  importDefaultFiles,
  ImportDocuments,
  mockIncompatibleEditicsApiVersion,
  msTest,
  trackEditicsSessionRequests,
  typeInDocument,
  waitForDocumentLoaded,
} from '@tests/e2e/helpers';

msTest.describe(() => {
  msTest.use({
    documentsOptions: {
      empty: true,
    },
  });

  msTest('Offline edition is proposed when the editics protocol version is incompatible', async ({ documents }, testInfo: TestInfo) => {
    msTest.setTimeout(240_000);
    await importDefaultFiles(documents, testInfo, ImportDocuments.Docx, false);
    // Let it process everything, avoid the refresh
    await documents.waitForTimeout(500);

    // Answer the editics session requests with the refusal the server sends
    // when the client speaks a version of the editics protocol it does not
    // support (see `mockIncompatibleEditicsApiVersion`)
    const getSessionRequestCount = trackEditicsSessionRequests(documents);
    await mockIncompatibleEditicsApiVersion(documents.context());

    // Open the document in the collaborative editor
    const entry = documents.locator('.folder-container').locator('.file-list-item').nth(0);
    await entry.click({ button: 'right' });
    await checkEntryContextMenu(documents, 'file-full', 'Edit', { canEdit: true });

    // Sanity check: the client did try to open a collaborative session
    await expect(async () => {
      expect(getSessionRequestCount()).toBeGreaterThan(0);
    }).toPass({ timeout: 30_000 });

    // The incompatibility is fatal (only a client/server update can fix it):
    // the user is asked to go back or reopen the document in offline mode
    const modal = documents.locator('.editor-issue-modal');
    await expect(modal).toBeVisible({ timeout: 30_000 });
    await expect(modal.locator('.ms-modal-header__title')).toHaveText('Collaborative editing is not available');
    await expect(modal.locator('#next-button')).toHaveText('Open in offline mode');
    await expect(modal.locator('#cancel-button')).toHaveText('Back to files');

    // Using the offline mode reopens the document, which can then be edited
    // in isolation
    await modal.locator('#next-button').click();
    await expect(modal).toBeHidden();
    await waitForDocumentLoaded(documents);
    await typeInDocument(documents, 'Offline edit!');
    await expectParagraphTexts(documents, ['Offline edit!Title\r\n']);
  });

  msTest('Going back when asked about the offline mode after a version incompatibility', async ({ documents }, testInfo: TestInfo) => {
    msTest.setTimeout(240_000);
    await importDefaultFiles(documents, testInfo, ImportDocuments.Docx, false);
    // Let it process everything, avoid the refresh
    await documents.waitForTimeout(500);

    await mockIncompatibleEditicsApiVersion(documents.context());

    // Open the document in the collaborative editor
    const entry = documents.locator('.folder-container').locator('.file-list-item').nth(0);
    await entry.click({ button: 'right' });
    await checkEntryContextMenu(documents, 'file-full', 'Edit', { canEdit: true });

    // Going back leaves the document unopened
    const modal = documents.locator('.editor-issue-modal');
    await expect(modal).toBeVisible({ timeout: 30_000 });
    await modal.locator('#cancel-button').click();
    await expect(modal).toBeHidden();
    await expect(documents).toBeDocumentPage();
    await expect(documents.locator('.file-editor')).toBeHidden();
  });
});
