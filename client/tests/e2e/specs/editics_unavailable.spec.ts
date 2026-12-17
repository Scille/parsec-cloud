// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import { TestInfo } from '@playwright/test';
import {
  checkEntryContextMenu,
  expect,
  expectParagraphTexts,
  importDefaultFiles,
  ImportDocuments,
  mockEditicsUnavailable,
  msTest,
  typeInDocument,
  waitForDocumentLoaded,
} from '@tests/e2e/helpers';

msTest.describe(() => {
  msTest.use({
    documentsOptions: {
      empty: true,
    },
  });

  msTest('Document edition recovers from the editics server being temporarily unavailable', async ({ documents }, testInfo: TestInfo) => {
    msTest.setTimeout(180_000);
    await importDefaultFiles(documents, testInfo, ImportDocuments.Docx, false);
    // Let it process everything, avoid the refresh
    await documents.waitForTimeout(500);

    // The editics server answers 503 Service Unavailable to the first requests
    // of the `send` and `initial_content` session routes, as an overloaded or
    // restarting server (or the reverse proxy in front of it) would. The client
    // is expected to keep the session up and retry those requests from time to
    // time (see `editicsFetchRetryingTransient` in
    // `client/editics/collaborative.ts`), notably the `auth` handshake and the
    // initial content upload, until the server is available again.
    const getSendUnavailableCount = await mockEditicsUnavailable(documents.context(), '/send', 2);
    const getContentUnavailableCount = await mockEditicsUnavailable(documents.context(), '/initial_content', 2);

    // Open the document in the collaborative editor: without the retry, the
    // `auth` event would be silently lost (the editor would hang forever on
    // its loading screen) and the initial content upload would fail the
    // document opening with a generic error.
    const entry = documents.locator('.folder-container').locator('.file-list-item').nth(0);
    await entry.click({ button: 'right' });
    await checkEntryContextMenu(documents, 'file-full', 'Edit', { canEdit: true });
    await waitForDocumentLoaded(documents);

    // Sanity check: the 503s were actually served (and only the expected number
    // of them: the following requests went to the actual editics server)
    expect(getSendUnavailableCount()).toBe(2);
    expect(getContentUnavailableCount()).toBe(2);

    // The session is fully functional once recovered
    await typeInDocument(documents, 'Recovered edit!');
    await expectParagraphTexts(documents, ['Recovered edit!Title\r\n']);
  });
});
