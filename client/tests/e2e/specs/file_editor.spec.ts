// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import { TestInfo } from '@playwright/test';
import {
  checkDocumentTitle,
  checkEntryContextMenu,
  expect,
  fillInputModal,
  getClipboardText,
  getEditorFrame,
  importDefaultFiles,
  ImportDocuments,
  mockEditicsRequest,
  msTest,
  saveDocument,
} from '@tests/e2e/helpers';

msTest.describe(() => {
  msTest.use({
    documentsOptions: {
      empty: true,
    },
  });

  for (const [mode, method] of [
    ['edit', 'context'],
    ['view', 'context'],
    ['edit', 'header'],
    ['view', 'header'],
  ]) {
    msTest(`Open editics in ${mode} mode with ${method}`, async ({ documents }, testInfo: TestInfo) => {
      await importDefaultFiles(documents, testInfo, ImportDocuments.Docx, false);
      const entry = documents.locator('.folder-container').locator('.file-list-item').nth(0);

      // Let it process everything, avoid the refresh
      await documents.waitForTimeout(500);

      if (method === 'header') {
        await entry.hover();
        await expect(entry.locator('.checkbox-container')).toBeVisible();
        await entry.locator('.checkbox-container').locator('input').check();
        const actionBar = documents.locator('#folders-ms-action-bar');
        await expect(actionBar.locator('.item-selected')).toHaveText('1 selected item');
        if (mode === 'edit') {
          await expect(actionBar.locator('ion-button').nth(1)).toHaveText('Edit');
          await actionBar.locator('ion-button').nth(1).click();
        } else {
          await expect(actionBar.locator('ion-button').nth(0)).toHaveText('Preview');
          await actionBar.locator('ion-button').nth(0).click();
        }
      } else {
        await entry.click({ button: 'right' });
        if (mode === 'edit') {
          await checkEntryContextMenu(documents, 'file-full', 'Edit', { canEdit: true });
        } else {
          await checkEntryContextMenu(documents, 'file-full', 'Preview', { canEdit: true });
        }
      }
      await expect(documents.locator('.file-editor')).toBeVisible({ timeout: 10_000 });
      const topbar = documents.locator('.file-handler-topbar');
      await expect(topbar.locator('.file-handler-topbar__title')).toHaveText('document.docx');
      await expect(topbar.locator('.back-button')).toBeVisible();
      const topbarButtons = topbar.locator('.file-handler-topbar-buttons').locator('.file-handler-topbar-buttons__item:visible');
      const viewerActionMenu = documents.locator('#viewer-action-menu');
      if (mode === 'edit') {
        await expect(topbar.locator('.save-info')).toBeHidden();
        await expect(topbarButtons).toHaveCount(2);
        await expect(topbarButtons).toHaveText(['Options', 'Show menu']);
        await topbarButtons.nth(0).click();
        await expect(viewerActionMenu).toBeVisible();
        await expect(viewerActionMenu.locator('ion-item')).toHaveCount(4);
        await expect(viewerActionMenu.locator('ion-item')).toHaveText(['Details', 'Copy link', 'Download', 'Convert to PDF']);
      } else {
        await expect(topbar.locator('.save-info')).toBeVisible();
        await expect(topbar.locator('.save-info')).toHaveText('Read only');
        await expect(topbarButtons).toHaveCount(2);
        await expect(topbarButtons).toHaveText(['Options', 'Show menu']);
        await topbarButtons.nth(0).click();
        await expect(viewerActionMenu).toBeVisible();
        await expect(viewerActionMenu.locator('ion-item')).toHaveCount(5);
        await expect(viewerActionMenu.locator('ion-item')).toHaveText(['Details', 'Copy link', 'Edit', 'Download', 'Convert to PDF']);
      }
      const editicsFrame = await getEditorFrame(documents);
      await expect(editicsFrame.locator('#editor-container')).toBeVisible();
      if (mode === 'edit') {
        await checkDocumentTitle(editicsFrame, 'document.docx');
      }
    });
  }

  for (const action of ['details', 'copy_link', 'edit', 'download', 'show_menu']) {
    msTest(`File editor header '${action}' action`, async ({ documents }, testInfo: TestInfo) => {
      await importDefaultFiles(documents, testInfo, ImportDocuments.Docx, false);
      const entry = documents.locator('.folder-container').locator('.file-list-item').nth(0);

      await entry.click({ button: 'right' });
      await checkEntryContextMenu(documents, 'file-full', 'Preview', { canEdit: true });

      await expect(documents.locator('.file-editor')).toBeVisible({ timeout: 10_000 });
      const editicsFrame = await getEditorFrame(documents);
      await expect(editicsFrame.locator('#editor-container')).toBeVisible();

      const topbar = documents.locator('.file-handler-topbar');
      await expect(topbar.locator('.file-handler-topbar__title')).toHaveText('document.docx');
      await expect(topbar.locator('.back-button')).toBeVisible();
      const topbarButtons = topbar.locator('.file-handler-topbar-buttons').locator('.file-handler-topbar-buttons__item:visible');
      await expect(topbarButtons).toHaveText(['Options', 'Show menu']);
      await expect(topbar.locator('.save-info')).toBeVisible();
      await expect(topbar.locator('.save-info')).toHaveText('Read only');
      const viewerActionMenu = documents.locator('#viewer-action-menu');
      const viewerActionButton = viewerActionMenu.locator('ion-item');

      if (action === 'details') {
        const modal = documents.locator('.file-details-modal');
        await expect(modal).toBeHidden();
        await topbarButtons.nth(0).click();
        await expect(viewerActionMenu).toBeVisible();
        await expect(viewerActionButton).toHaveText(['Details', 'Copy link', 'Edit', 'Download', 'Convert to PDF']);
        await viewerActionButton.nth(0).click();
        await expect(modal).toBeVisible();
      } else if (action === 'copy_link') {
        await topbarButtons.nth(0).click();
        await expect(viewerActionMenu).toBeVisible();
        await expect(viewerActionButton).toHaveText(['Details', 'Copy link', 'Edit', 'Download', 'Convert to PDF']);
        await documents.context().grantPermissions(['clipboard-write']);
        await viewerActionButton.nth(1).click();
        await expect(documents).toShowToast('Link has been copied to clipboard.', 'Info');
        expect(await getClipboardText(documents)).toMatch(/^https?:\/\/.+\/redirect\/.+a=path&p=.+$/);
      } else if (action === 'edit') {
        await topbarButtons.nth(0).click();
        await expect(viewerActionMenu).toBeVisible();
        await expect(viewerActionButton).toHaveText(['Details', 'Copy link', 'Edit', 'Download', 'Convert to PDF']);
        await viewerActionButton.nth(2).click();
        await expect(topbar.locator('.save-info')).toBeHidden();
        await topbarButtons.nth(0).click();
        await expect(viewerActionButton).toHaveText(['Details', 'Copy link', 'Download', 'Convert to PDF']);
      } else if (action === 'download') {
        const modal = documents.locator('.download-warning-modal');
        await expect(modal).toBeHidden();
        await topbarButtons.nth(0).click();
        await expect(viewerActionMenu).toBeVisible();
        await expect(viewerActionButton).toHaveText(['Details', 'Copy link', 'Edit', 'Download', 'Convert to PDF']);
        await viewerActionButton.nth(3).click();
        await expect(modal).toBeVisible();
      } else if (action === 'show_menu') {
        const header = documents.locator('#connected-header');
        await expect(header).toBeHidden();
        await topbarButtons.nth(1).click();
        await expect(header).toBeVisible();
      }
    });
  }

  for (const error of ['404', 'timeout']) {
    msTest(`File editor failing to get frame because of ${error}`, async ({ documents }, testInfo: TestInfo) => {
      await importDefaultFiles(documents, testInfo, ImportDocuments.Docx, false);
      const entry = documents.locator('.folder-container').locator('.file-list-item').nth(0);

      await mockEditicsRequest(documents.context(), error as any);

      await entry.click({ button: 'right' });
      const menu = documents.locator('#file-context-menu');
      await expect(menu).toBeVisible();
      await expect(menu.getByRole('listitem').nth(1)).toHaveText('Preview');
      await menu.getByRole('listitem').nth(1).click();

      await expect(documents.locator('.file-editor')).toBeHidden();
      const errorContainer = documents.locator('.file-editor-error');
      await expect(errorContainer).toBeVisible();
      await expect(errorContainer.locator('.error-content-text__title')).toHaveText('Cannot open file');
      await expect(errorContainer.locator('.error-content-text__message')).toHaveText(
        'Could not load the editor. Please check your network connection.',
      );
    });
  }

  msTest('File editor save status', async ({ documents }, testInfo: TestInfo) => {
    await importDefaultFiles(documents, testInfo, ImportDocuments.Docx, false);
    const entry = documents.locator('.folder-container').locator('.file-list-item').nth(0);

    await entry.click({ button: 'right' });
    const menu = documents.locator('#file-context-menu');
    await expect(menu).toBeVisible();
    await expect(menu.getByRole('listitem').nth(2)).toHaveText('Edit');
    await menu.getByRole('listitem').nth(2).click();
    const topbar = documents.locator('.file-handler-topbar');
    await expect(topbar).toBeVisible();
    await expect(documents.locator('.file-editor')).toBeVisible();
    await documents.waitForTimeout(3000);
    const frame = await getEditorFrame(documents);
    await expect(frame.locator('#editor-container')).toBeVisible();
    await expect(topbar.locator('.save-info-text')).toBeHidden();
    await frame.locator('#editor-container').focus();
    await documents.keyboard.insertText('TEST');
    await expect(topbar.locator('.save-info-text')).toBeVisible();
    await expect(topbar.locator('.save-info-text')).toHaveText('Unsaved changes');
    await saveDocument(frame);
    // The OnlyOffice save button asks the editics server for a persist round
    // (see `hookEditorSaveButton` in `editics/common.ts`): the document gets
    // persisted into the workspace file and the save state settles back to
    // saved once the round completes.
    await expect(topbar.locator('#saved-changes')).toBeVisible({ timeout: 30_000 });
    await expect(topbar.locator('.save-info-text')).toHaveText('Saved');
  });

  msTest('Go back with unsaved status', async ({ documents }, testInfo: TestInfo) => {
    await importDefaultFiles(documents, testInfo, ImportDocuments.Docx, false);
    const entry = documents.locator('.folder-container').locator('.file-list-item').nth(0);

    await entry.click({ button: 'right' });
    const menu = documents.locator('#file-context-menu');
    await expect(menu).toBeVisible();
    await expect(menu.getByRole('listitem').nth(2)).toHaveText('Edit');
    await menu.getByRole('listitem').nth(2).click();

    await documents.waitForTimeout(5_000);
    const frame = await getEditorFrame(documents);
    await expect(frame.locator('#editor-container')).toBeVisible();
    const topbar = documents.locator('.file-handler-topbar');
    await expect(topbar.locator('.save-info-text')).toBeHidden();
    await frame.locator('#editor-container').focus();
    await documents.keyboard.insertText('TEST');
    await expect(topbar.locator('.save-info-text')).toBeVisible();
    await expect(topbar.locator('.save-info-text')).toHaveText('Unsaved changes');
    await topbar.locator('.back-button').click();
    // Leaving with unsaved changes asks the editics server to persist the
    // document (the server assigns the persist round, the assigned client
    // persists the document into the workspace file), and only completes
    // once done: the navigation can legitimately take a few seconds.
    await expect(documents).toBeDocumentPage({ timeout: 30_000 });
  });

  msTest('Convert document to PDF', async ({ documents }, testInfo: TestInfo) => {
    msTest.setTimeout(80_000);

    await importDefaultFiles(documents, testInfo, ImportDocuments.Docx, false);
    const entries = documents.locator('.folder-container').locator('.file-list-item');
    await entries.nth(0).click({ button: 'right' });
    await checkEntryContextMenu(documents, 'file-full', 'Preview', { canEdit: true });

    await expect(documents.locator('.file-editor')).toBeVisible({ timeout: 10_000 });
    const topbar = documents.locator('.file-handler-topbar');
    await expect(topbar.locator('.file-handler-topbar__title')).toHaveText('document.docx');
    const topbarButtons = topbar.locator('.file-handler-topbar-buttons').locator('.file-handler-topbar-buttons__item:visible');
    await expect(topbarButtons).toHaveCount(2);
    await expect(topbarButtons).toHaveText(['Options', 'Show menu']);
    await topbarButtons.nth(0).click();
    const viewerActionMenu = documents.locator('#viewer-action-menu');
    await expect(viewerActionMenu).toBeVisible();
    const convertButton = viewerActionMenu.locator('#file-handler-convert-to-pdf');
    await expect(convertButton).toHaveText('Convert to PDF');
    // Only enabled once the document is loaded in the editor
    await expect(convertButton).toBeEnabled({ timeout: 10_000 });

    const spinner = documents.locator('.ms-spinner-modal');
    await convertButton.click();
    await expect(spinner).toBeHidden({ timeout: 10_000 });
    await expect(documents).toShowToast('File was saved as document.pdf.', 'Success');

    // Convert again: the PDF already exists, keep both
    await topbarButtons.nth(0).click();
    await expect(convertButton).toBeEnabled();
    await convertButton.click();
    await expect(spinner).toBeHidden({ timeout: 10_000 });
    const dupModal = documents.locator('.file-operation-conflicts-modal');
    await expect(dupModal).toBeVisible();
    await dupModal.locator('.modal-footer-buttons').locator('ion-button').nth(2).click();
    await expect(dupModal).toBeHidden();
    await expect(documents).toShowToast('File was saved as document (2).pdf.', 'Success');

    await topbar.locator('.back-button').click();
    await expect(documents).toBeDocumentPage();
    await expect(entries).toHaveCount(3);
    const names = await entries.locator('.label-name').allTextContents();
    expect(names.sort()).toEqual(['document (2).pdf', 'document.docx', 'document.pdf']);

    // Make sure the PDF is valid: it opens in the viewer and its first page renders
    await entries.filter({ has: documents.locator('.label-name', { hasText: /^document\.pdf$/ }) }).dblclick();
    await expect(documents).toBeViewerPage();
    await expect(documents.locator('.file-handler-topbar').locator('.file-handler-topbar__title')).toHaveText('document.pdf');
    const wrapper = documents.locator('.file-viewer-wrapper');
    await expect(wrapper.locator('.pdf-error')).toBeHidden();
    const pages = wrapper.locator('.pdf-container').locator('canvas');
    await expect(pages.first()).toHaveAttribute('data-canvas-state', 'rendered');
  });

  // Need to add some monkey patching to make the conversion fail
  msTest.skip('Convert document to PDF fails', async ({ documents }, testInfo: TestInfo) => {
    msTest.setTimeout(60_000);

    // Contains an image, which OnlyOffice fails to export to PDF
    await importDefaultFiles(documents, testInfo, ImportDocuments.Docx, false);
    const entries = documents.locator('.folder-container').locator('.file-list-item');
    await entries.nth(0).click({ button: 'right' });
    await checkEntryContextMenu(documents, 'file-full', 'Preview', { canEdit: true });

    await expect(documents.locator('.file-editor')).toBeVisible();
    const topbar = documents.locator('.file-handler-topbar');
    const topbarButtons = topbar.locator('.file-handler-topbar-buttons').locator('.file-handler-topbar-buttons__item:visible');
    await expect(topbarButtons).toHaveCount(2);
    await expect(topbarButtons).toHaveText(['Options', 'Show menu']);
    await topbarButtons.nth(0).click();
    const viewerActionMenu = documents.locator('#viewer-action-menu');
    await expect(viewerActionMenu).toBeVisible();
    const convertButton = viewerActionMenu.locator('#file-handler-convert-to-pdf');
    await expect(convertButton).toBeEnabled({ timeout: 10_000 });

    await convertButton.click();
    await expect(documents.locator('.ms-spinner-modal')).toBeHidden({ timeout: 10_000 });
    await expect(documents).toShowToast('Unable to convert document.docx to PDF.', 'Error');
    await expect(convertButton).toBeEnabled();

    // Nothing was written
    await topbar.locator('.back-button').click();
    await expect(documents).toBeDocumentPage();
    await expect(entries).toHaveCount(1);
    await expect(entries.nth(0).locator('.label-name')).toHaveText('document.docx');
  });

  msTest('Check files handled', async ({ documents }, testInfo: TestInfo) => {
    // Makes sure that some files cannot be opened, and also checks that the opening + back + opening + ...
    // works properly.

    msTest.setTimeout(90_000);

    const FILES = [
      { fileName: 'file.txt', opener: 'viewer', renameIndex: 3 },
      { fileName: 'file.html', opener: 'viewer', renameIndex: 3 },
      { fileName: 'file.odt', opener: 'editor', renameIndex: 3 },
      { fileName: 'file.docx', opener: 'editor', renameIndex: 3 },
      { fileName: 'file.doc', opener: undefined, renameIndex: 3 },
      { fileName: 'file.xls', opener: 'editor', renameIndex: 2 },
      { fileName: 'file.xlsx', opener: 'editor', renameIndex: 3 },
      { fileName: 'file.ods', opener: 'editor', renameIndex: 3 },
      { fileName: 'file.pptx', opener: 'editor', renameIndex: 3 },
      { fileName: 'file.odp', opener: 'editor', renameIndex: 3 },
      { fileName: 'file.ppt', opener: undefined, renameIndex: 3 },
      { fileName: 'file.rtf', opener: undefined, renameIndex: 2 },
      { fileName: 'file.log', opener: 'viewer', renameIndex: 2 },
      { fileName: 'file.png', opener: 'viewer', renameIndex: 3 },
      { fileName: 'file.pdf', opener: 'viewer', renameIndex: 2 },
      { fileName: 'file.mp3', opener: 'viewer', renameIndex: 2 },
      { fileName: 'file.mp4', opener: 'viewer', renameIndex: 2 },
      { fileName: 'file', opener: undefined, renameIndex: 2 },
    ];

    // Doesn't matter which one we import initially
    await importDefaultFiles(documents, testInfo, ImportDocuments.Txt, false);
    const entry = documents.locator('.folder-container').locator('.file-list-item').nth(0);

    await mockEditicsRequest(documents.context());

    for (const fileData of FILES) {
      const menu = documents.locator('#file-context-menu');

      console.log(`Checking file '${fileData.fileName}'`);

      // Rename the file first, we match the extension
      await entry.click({ button: 'right' });
      await expect(menu).toBeVisible();
      await expect(menu.getByRole('listitem').nth(fileData.renameIndex)).toHaveText('Rename');
      await menu.getByRole('listitem').nth(fileData.renameIndex).click();
      await fillInputModal(documents, fileData.fileName);
      expect(menu).toBeHidden();
      await expect(entry.locator('.label-name')).toHaveText(fileData.fileName);
      await entry.click({ button: 'right' });
      await expect(menu).toBeVisible();
      await expect(menu.getByRole('listitem').nth(1)).toHaveText('Preview');
      await menu.getByRole('listitem').nth(1).click();

      if (!fileData.opener) {
        await expect(documents).toShowInformationModal(
          'Parsec cannot preview this type of document. You can download it ' +
            "by selecting the file or showing options then click 'Download'.",
          'Info',
          'Cannot preview this file',
        );
        await expect(documents).toBeDocumentPage();
      } else if (fileData.opener === 'viewer') {
        await expect(documents).toBeViewerPage();
        const topbar = documents.locator('.file-handler-topbar');
        await expect(topbar.locator('.file-handler-topbar__title')).toHaveText(fileData.fileName);
        await expect(topbar.locator('.back-button')).toBeVisible();
        await topbar.locator('.back-button').click();
        await expect(documents).toBeDocumentPage();
      } else {
        await expect(documents).toBeEditorPage();
        await expect(documents.locator('.file-editor')).toBeHidden();
        const errorContainer = documents.locator('.file-editor-error');
        await expect(errorContainer).toBeVisible();
        await expect(errorContainer.locator('.error-content-text__title')).toHaveText('Cannot open file');
        await expect(errorContainer.locator('.error-content-text__message')).toHaveText(
          'Could not load the editor. Please check your network connection.',
        );
        const topbar = documents.locator('.file-handler-topbar');
        await expect(topbar.locator('.file-handler-topbar__title')).toHaveText(fileData.fileName);
        await expect(topbar.locator('.back-button')).toBeVisible();
        await topbar.locator('.back-button').click();
        await expect(documents).toBeDocumentPage();
      }
    }
  });
});
